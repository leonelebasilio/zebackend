from __future__ import annotations

import asyncio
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


async def _load_agent_config(access_token: str, domain: str) -> dict[str, Any]:
    client = SupabaseUserClient(access_token)
    try:
        cfg = await client.rpc("agent_obter_config", {"p_domain": domain})
        if isinstance(cfg, dict):
            return cfg
    except Exception as exc:  # noqa: BLE001
        logger.warning("agent_configs: %s", exc)
    return {}


def _parse_tool_calls_from_text(text: str) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    for match in re.finditer(r"```tool_call\s*(\{.*?\})\s*```", text, re.DOTALL):
        try:
            calls.append(json.loads(match.group(1)))
        except json.JSONDecodeError:
            continue
    return calls


def _is_help_or_greeting(message: str) -> bool:
    lower = (message or "").lower().strip()
    if not lower:
        return False
    if re.search(r"\b(ol[aá]|oi|boa\s+(noite|tarde|dia)|eai|hey|hello)\b", lower):
        return True
    if re.search(
        r"(o\s+que\s+(voc[eê]|vc)\s+(faz|consegue)|quais?\s+(fun[cç][oõ]es|coisas)|como\s+(voc[eê]|vc)\s+pode|me\s+ajuda|ajuda|help|capacidades)",
        lower,
    ):
        return True
    return False


def _help_text() -> str:
    return (
        "Olá! Sou o Zé, assistente de vendas desta conta.\n\n"
        "Posso ajudar com:\n"
        "• Listar / buscar pedidos (ex.: “liste pedidos abertos”)\n"
        "• Detalhar um pedido\n"
        "• Listar clientes e catálogo\n"
        "• Pedir cancelamento, desconto ou conclusão (vai para a Central de Aprovações)\n\n"
        "Mutações críticas nunca executam sozinhas: criam uma ação pendente para um humano aprovar.\n"
        "Sem a chave Gemini no backend, eu ainda atendo esses comandos diretos; "
        "com a chave, passo a entender perguntas em linguagem mais livre.\n"
    )


def _heuristic_intent(message: str, empresa_ids: list[str] | None = None) -> dict[str, Any] | None:
    """Fallback determinístico (e preferencial) para intenções comuns sem LLM."""
    lower = (message or "").lower().strip()
    emp = (empresa_ids or [None])[0]

    if re.search(r"\b(list(e|ar)?|mostra|exiba|quais|ver)\b.*\bpedidos?\b", lower) or (
        "pedido" in lower and "aberto" in lower
    ):
        status = "aberto" if "aberto" in lower else None
        if "cancelad" in lower:
            status = "cancelado"
        if "conclu" in lower:
            status = "concluido"
        return {"name": "listar_pedidos", "args": {"status": status, "limite": 30}}

    m = re.search(
        r"cancel[ae]\s+(?:o\s+)?pedido\s+([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})",
        lower,
    )
    if m:
        return {
            "name": "cancelar_pedido",
            "args": {"pedido_id": m.group(1), "motivo": "Solicitado pelo chat do agente"},
        }
    m2 = re.search(
        r"cancel[ae].*?([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})",
        lower,
    )
    if m2 and "pedido" in lower:
        return {
            "name": "cancelar_pedido",
            "args": {"pedido_id": m2.group(1), "motivo": "Solicitado pelo chat do agente"},
        }

    if emp and re.search(r"\b(cat[aá]logo|produtos?|itens?)\b", lower):
        return {"name": "buscar_catalogo", "args": {"empresa_id": emp, "texto": ""}}

    if re.search(r"\b(clientes?)\b", lower):
        return {"name": "listar_clientes", "args": {"texto": None}}

    return None


def _summarize_tool(name: str, data: Any) -> str:
    if name == "listar_pedidos":
        rows = data if isinstance(data, list) else []
        if not rows:
            return "Não encontrei pedidos com esse filtro no escopo atual."
        lines = [f"Encontrei {len(rows)} pedido(s):"]
        for p in rows[:20]:
            if not isinstance(p, dict):
                continue
            num = p.get("numero") or p.get("pedido_numero") or p.get("id")
            st = p.get("status") or "?"
            total = p.get("total") or p.get("valor_total") or p.get("valor")
            cliente = p.get("cliente_nome") or p.get("cliente") or ""
            lines.append(f"• #{num} — {st}" + (f" — R$ {total}" if total is not None else "") + (f" — {cliente}" if cliente else ""))
        if len(rows) > 20:
            lines.append(f"… e mais {len(rows) - 20}.")
        return "\n".join(lines)
    if isinstance(data, list):
        return f"Consultei {name}: {len(data)} registro(s)."
    if isinstance(data, dict):
        return f"Consultei {name} com sucesso."
    return f"Consultei {name}."


async def _call_gemini(
    system: str,
    user_message: str,
    tools: list[dict],
    *,
    model_code: str | None = None,
) -> tuple[str, int, int, list[dict]]:
    settings = get_settings()
    key = (settings.gemini_api_key or "").strip()
    if not key or key.upper() in {"CHANGE_ME", "YOUR_KEY", "NONE", "NULL"}:
        return "", 0, 0, []
    model = (model_code or settings.agente_modelo or "gemini-4-hydrogen").strip()

    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=key)
        decls = [
            types.FunctionDeclaration(
                name=t["name"],
                description=t.get("description", ""),
                parameters=t.get("parameters") or {"type": "object", "properties": {}},
            )
            for t in tools
        ]
        config = types.GenerateContentConfig(
            system_instruction=system,
            tools=[types.Tool(function_declarations=decls)] if decls else None,
            temperature=0.2,
        )

        def _run():
            return client.models.generate_content(
                model=model,
                contents=user_message,
                config=config,
            )

        resp = await asyncio.wait_for(asyncio.to_thread(_run), timeout=25)
        text = getattr(resp, "text", None) or ""
        fn_calls: list[dict] = []
        for cand in getattr(resp, "candidates", None) or []:
            content = getattr(cand, "content", None)
            for part in getattr(content, "parts", None) or []:
                fc = getattr(part, "function_call", None)
                if fc:
                    fn_calls.append({"name": fc.name, "args": dict(fc.args or {})})
        usage = getattr(resp, "usage_metadata", None)
        inp = int(getattr(usage, "prompt_token_count", 0) or 0) if usage else 0
        out = int(getattr(usage, "candidates_token_count", 0) or 0) if usage else 0
        return text, inp, out, fn_calls
    except Exception as exc:  # noqa: BLE001
        logger.exception("Gemini falhou: %s", exc)
        return "", 0, 0, []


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
    yield {"event": "token", "data": {"text": "Pensando…\n"}}

    try:
        await before_model_callback(access_token)
    except Exception as exc:  # noqa: BLE001
        yield {"event": "error", "data": {"message": str(getattr(exc, "detail", exc))}}
        yield {"event": "done", "data": {"session_id": sid, "pending_actions": [], "billing": None}}
        return

    if not empresa_ids:
        yield {
            "event": "token",
            "data": {
                "text": (
                    "Não há empresa no escopo atual. No topo do app, selecione a Padaria "
                    "(CNPJ 87.598.798/7654-34) e tente de novo.\n"
                )
            },
        }

    cfg = await _load_agent_config(access_token, domain)
    rules = cfg.get("business_rules") or None
    model_code = (cfg.get("model_code") or settings.agente_modelo or "gemini-4-hydrogen").strip()
    bundle = build_vendas_agent_bundle(rules)
    allowed_names = filter_tools_for_role(role, [t["name"] for t in VENDAS_TOOL_DEFS])
    tools = [t for t in VENDAS_TOOL_DEFS if t["name"] in allowed_names]

    # 1) Heurística primeiro (rápida e confiável sem Gemini)
    fn_calls: list[dict] = []
    text = ""
    inp = 0
    out = 0
    if _is_help_or_greeting(message) and not _heuristic_intent(message, empresa_ids):
        text = _help_text()
        logger.info("chat help/greeting model=%s", model_code)
    else:
        heuristic = _heuristic_intent(message, empresa_ids)
        if heuristic and heuristic["name"] in allowed_names:
            fn_calls = [heuristic]
            text = "Certo, vou consultar isso para você.\n"
            logger.info("chat heuristic=%s model=%s msg=%r", heuristic["name"], model_code, message[:80])
        else:
            text, inp, out, fn_calls = await _call_gemini(
                bundle["system_prompt"], message, tools, model_code=model_code
            )
            if not fn_calls and text:
                fn_calls = _parse_tool_calls_from_text(text)
            if not fn_calls:
                again = _heuristic_intent(message, empresa_ids)
                if again and again["name"] in allowed_names:
                    fn_calls = [again]
                    if not text:
                        text = "Certo, vou consultar isso para você.\n"
            if not fn_calls and not text:
                text = _help_text()

    if text:
        for i in range(0, len(text), 80):
            yield {"event": "token", "data": {"text": text[i : i + 80]}}

    pending_cards: list[dict[str, Any]] = []
    tool_outputs: list[Any] = []

    for call in fn_calls:
        name = call.get("name")
        args = dict(call.get("args") or {})
        if name not in allowed_names:
            yield {"event": "error", "data": {"message": f"Tool não permitida para o papel: {name}"}}
            continue
        args.setdefault("conta_id", tenant_id)
        if not args.get("empresa_ids"):
            args["empresa_ids"] = empresa_ids
        try:
            result = await run_vendas_tool(
                tool_name=name,
                args=args,
                access_token=access_token,
                tenant_id=tenant_id,
                user_id=user_id,
                empresa_ids=empresa_ids,
                session_id=sid,
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("tool %s falhou", name)
            msg = str(getattr(exc, "detail", exc))
            yield {"event": "error", "data": {"message": f"Falha em {name}: {msg}"}}
            yield {"event": "token", "data": {"text": f"\nNão consegui executar {name}: {msg}\n"}}
            continue

        if result.pending_action:
            pending_cards.append(result.pending_action)
            yield {"event": "pending_action", "data": result.pending_action}
            yield {"event": "token", "data": {"text": f"\n{result.message or 'Ação enviada para aprovação.'}\n"}}
        else:
            tool_outputs.append({"tool": name, "data": result.data})
            summary = _summarize_tool(name, result.data)
            yield {
                "event": "tool_result",
                "data": {"tool": name, "ok": result.ok, "data": result.data, "message": summary},
            }
            yield {"event": "token", "data": {"text": f"\n{summary}\n"}}

    if not text and not tool_outputs and not pending_cards:
        yield {"event": "token", "data": {"text": "Não consegui produzir uma resposta útil neste turno."}}

    billing = None
    try:
        billing = await after_model_callback(
            access_token=access_token,
            session_id=sid,
            model_code=model_code,
            input_tokens=inp or 40,
            output_tokens=out or max(len(text) // 4, 20),
            agent_domain=domain,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("billing after: %s", exc)
        yield {"event": "error", "data": {"message": str(getattr(exc, "detail", exc))}}

    yield {
        "event": "done",
        "data": {
            "session_id": sid,
            "pending_actions": pending_cards,
            "billing": billing,
            "tools_run": [t["tool"] for t in tool_outputs],
        },
    }
