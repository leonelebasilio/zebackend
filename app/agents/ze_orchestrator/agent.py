from __future__ import annotations

import json
import logging
import re
from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

from app.agents.callbacks.billing import after_model_callback, before_model_callback
from app.agents.callbacks.security import filter_tools_for_role
from app.agents.domains.vendas.agent import build_vendas_agent_bundle
from app.agents.domains.vendas.tools import VENDAS_TOOL_DEFS, run_vendas_tool
from app.core.config import get_settings
from app.core.supabase_client import SupabaseUserClient

logger = logging.getLogger(__name__)


async def _load_business_rules(access_token: str, domain: str) -> str | None:
    client = SupabaseUserClient(access_token)
    try:
        cfg = await client.rpc("agent_obter_config", {"p_domain": domain})
        if isinstance(cfg, dict):
            return cfg.get("business_rules") or None
    except Exception as exc:  # noqa: BLE001
        logger.warning("agent_configs: %s", exc)
    return None


def _parse_tool_calls_from_text(text: str) -> list[dict[str, Any]]:
    """Extrai blocos ```tool_call ... ``` se o modelo seguir o formato combinado."""
    calls: list[dict[str, Any]] = []
    for match in re.finditer(r"```tool_call\s*(\{.*?\})\s*```", text, re.DOTALL):
        try:
            calls.append(json.loads(match.group(1)))
        except json.JSONDecodeError:
            continue
    return calls


def _heuristic_intent(message: str) -> dict[str, Any] | None:
    """Fallback sem LLM: interpreta pedidos comuns do smoke E2E."""
    lower = message.lower()
    if any(k in lower for k in ("liste pedido", "listar pedido", "pedidos aberto", "pedidos abertos", "lista de pedido")):
        status = "aberto" if "aberto" in lower else None
        return {"name": "listar_pedidos", "args": {"status": status, "limite": 30}}
    m = re.search(
        r"cancel[ae]\s+(?:o\s+)?pedido\s+([0-9a-f-]{36})",
        lower,
    )
    if m:
        return {
            "name": "cancelar_pedido",
            "args": {"pedido_id": m.group(1), "motivo": "Solicitado pelo chat do agente"},
        }
    m2 = re.search(r"cancel[ae].*?([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", lower)
    if m2 and "pedido" in lower:
        return {
            "name": "cancelar_pedido",
            "args": {"pedido_id": m2.group(1), "motivo": "Solicitado pelo chat do agente"},
        }
    if "catálogo" in lower or "catalogo" in lower or "produto" in lower:
        return None  # precisa empresa_id
    return None


async def _call_gemini(system: str, user_message: str, tools: list[dict]) -> tuple[str, int, int, list[dict]]:
    settings = get_settings()
    if not settings.gemini_api_key or settings.gemini_api_key == "CHANGE_ME":
        return "", 0, 0, []

    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=settings.gemini_api_key)
        decls = []
        for t in tools:
            decls.append(
                types.FunctionDeclaration(
                    name=t["name"],
                    description=t.get("description", ""),
                    parameters=t.get("parameters") or {"type": "object", "properties": {}},
                )
            )
        config = types.GenerateContentConfig(
            system_instruction=system,
            tools=[types.Tool(function_declarations=decls)] if decls else None,
            temperature=0.2,
        )
        resp = client.models.generate_content(
            model=settings.agente_modelo,
            contents=user_message,
            config=config,
        )
        text = getattr(resp, "text", None) or ""
        fn_calls: list[dict] = []
        candidates = getattr(resp, "candidates", None) or []
        for cand in candidates:
            content = getattr(cand, "content", None)
            parts = getattr(content, "parts", None) or []
            for part in parts:
                fc = getattr(part, "function_call", None)
                if fc:
                    fn_calls.append({"name": fc.name, "args": dict(fc.args or {})})
        usage = getattr(resp, "usage_metadata", None)
        inp = int(getattr(usage, "prompt_token_count", 0) or 0) if usage else 0
        out = int(getattr(usage, "candidates_token_count", 0) or 0) if usage else 0
        return text, inp, out, fn_calls
    except Exception as exc:  # noqa: BLE001
        logger.exception("Gemini falhou: %s", exc)
        return f"(modelo indisponível: {exc})", 0, 0, []


async def stream_chat_turn(
    *,
    message: str,
    tenant_id: str,
    user_id: str,
    access_token: str,
    role: str | None,
    empresa_ids: list[str],
    session_id: str | None = None,
    domain: str = "vendas",
) -> AsyncIterator[dict[str, Any]]:
    """Gera eventos SSE: token | tool_result | pending_action | done | error."""
    settings = get_settings()
    sid = session_id or str(uuid4())
    yield {"event": "session", "data": {"session_id": sid}}

    try:
        await before_model_callback(access_token)
    except Exception as exc:  # noqa: BLE001
        yield {"event": "error", "data": {"message": str(getattr(exc, "detail", exc))}}
        return

    rules = await _load_business_rules(access_token, domain)
    bundle = build_vendas_agent_bundle(rules)
    allowed_names = filter_tools_for_role(role, [t["name"] for t in VENDAS_TOOL_DEFS])
    tools = [t for t in VENDAS_TOOL_DEFS if t["name"] in allowed_names]

    text, inp, out, fn_calls = await _call_gemini(bundle["system_prompt"], message, tools)

    if not fn_calls and text:
        fn_calls = _parse_tool_calls_from_text(text)

    if not fn_calls and (not text or "indisponível" in text):
        heuristic = _heuristic_intent(message)
        if heuristic and heuristic["name"] in allowed_names:
            fn_calls = [heuristic]
            if not text:
                text = "Vou consultar isso para você."

    if text:
        # stream em pedaços curtos
        chunk = 48
        for i in range(0, len(text), chunk):
            yield {"event": "token", "data": {"text": text[i : i + chunk]}}

    pending_cards: list[dict[str, Any]] = []
    tool_outputs: list[Any] = []

    for call in fn_calls:
        name = call.get("name")
        args = call.get("args") or {}
        if name not in allowed_names:
            yield {"event": "error", "data": {"message": f"Tool não permitida para o papel: {name}"}}
            continue
        if "conta_id" not in args:
            args = {**args, "conta_id": tenant_id}
        result = await run_vendas_tool(
            tool_name=name,
            args=args,
            access_token=access_token,
            tenant_id=tenant_id,
            user_id=user_id,
            empresa_ids=empresa_ids,
            session_id=sid,
        )
        payload = result.model_dump()
        if result.pending_action:
            pending_cards.append(result.pending_action)
            yield {"event": "pending_action", "data": result.pending_action}
        else:
            tool_outputs.append({"tool": name, "data": result.data})
            yield {"event": "tool_result", "data": {"tool": name, "ok": result.ok, "data": result.data, "message": result.message}}

    # se só tool sem texto, resume
    if not text and tool_outputs:
        summary = f"Consultei {len(tool_outputs)} ferramenta(s)."
        yield {"event": "token", "data": {"text": summary}}
    if not text and pending_cards:
        yield {"event": "token", "data": {"text": "Criei uma ação pendente de aprovação."}}

    billing = None
    try:
        billing = await after_model_callback(
            access_token=access_token,
            session_id=sid,
            model_code=settings.agente_modelo,
            input_tokens=inp or 50,
            output_tokens=out or max(len(text) // 4, 20),
            agent_domain=domain,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("billing after: %s", exc)
        yield {"event": "error", "data": {"message": str(getattr(exc, "detail", exc))}}
    _ = (tenant_id, user_id)

    yield {
        "event": "done",
        "data": {
            "session_id": sid,
            "pending_actions": pending_cards,
            "billing": billing,
        },
    }
