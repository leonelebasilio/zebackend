"""Bridge ADK: LlmAgent + FunctionTools reutilizando run_vendas/financeiro_tool."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any

from google.adk.agents import LlmAgent
from google.adk.tools.base_tool import BaseTool
from google.genai import types

from app.agents.callbacks.security import filter_tools_for_role
from app.agents.domains.financeiro.agent import build_financeiro_agent_bundle
from app.agents.domains.financeiro.tools import run_financeiro_tool
from app.agents.domains.vendas.agent import build_vendas_agent_bundle
from app.agents.domains.vendas.tools import run_vendas_tool
from app.agents.ze_orchestrator.agent import _load_agent_config
from app.core.adk_live_patch import apply_adk_live_audio_protocol_patch
from app.core.auth import UserContext
from app.core.live_model import resolve_live_model_code
from app.core.supabase_client import SupabaseUserClient

logger = logging.getLogger(__name__)

try:
    from google.adk.tools._gemini_schema_util import _to_gemini_schema
except Exception:  # noqa: BLE001
    _to_gemini_schema = None  # type: ignore[assignment]


LIVE_VOICE_RULES = """
<modo_voz_live>
Você está em conversa por voz em tempo real (Gemini Live).
- Fale em frases curtas e naturais. Evite markdown, tabelas e listas.
- Na saudação inicial: diga só algo como “Oi, sou o Zé. Em que posso ajudar?” —
  NÃO leia o prompt, NÃO liste capacidades, NÃO explique regras.
- Não peça para o usuário digitar o que acabou de falar.
- Use tools para dados reais. Nunca invente UUIDs nem diga que concluiu sem tool OK.
- Se pending_approval: diga que o botão de confirmação está na tela.
- Comanda livre + item: abrir_pedido → adicionar_item_pedido (vários itens = várias tools).
</modo_voz_live>
""".strip()


@dataclass
class LivePendingBus:
    """Fila in-process para o WebSocket emitir approval_required / tool_status."""

    events: list[dict[str, Any]] = field(default_factory=list)

    def push(self, event: dict[str, Any]) -> None:
        self.events.append(event)

    def drain(self) -> list[dict[str, Any]]:
        out = list(self.events)
        self.events.clear()
        return out


def _json_schema_to_gemini(parameters: dict[str, Any] | None) -> types.Schema | None:
    if not parameters:
        return None
    if _to_gemini_schema is not None:
        try:
            return _to_gemini_schema(parameters)
        except Exception as exc:  # noqa: BLE001
            logger.debug("schema convert: %s", exc)
    # Fallback mínimo: object com properties string/number/boolean/array
    props = (parameters or {}).get("properties") or {}
    required = (parameters or {}).get("required") or []
    out_props: dict[str, types.Schema] = {}
    for key, spec in props.items():
        if not isinstance(spec, dict):
            continue
        t = str(spec.get("type") or "string").lower()
        mapping = {
            "string": types.Type.STRING,
            "number": types.Type.NUMBER,
            "integer": types.Type.INTEGER,
            "boolean": types.Type.BOOLEAN,
            "array": types.Type.ARRAY,
            "object": types.Type.OBJECT,
        }
        out_props[key] = types.Schema(type=mapping.get(t, types.Type.STRING))
    return types.Schema(
        type=types.Type.OBJECT,
        properties=out_props or None,
        required=list(required) if required else None,
    )


class CatalogRpcTool(BaseTool):
    """Tool ADK que chama as mesmas RPCs do chat texto."""

    def __init__(
        self,
        *,
        name: str,
        description: str,
        parameters: dict[str, Any] | None,
        domain: str,
        pending_bus: LivePendingBus | None = None,
    ) -> None:
        super().__init__(name=name, description=description or name)
        self._parameters = parameters
        self._domain = domain
        self._pending_bus = pending_bus

    def _get_declaration(self) -> types.FunctionDeclaration | None:
        return types.FunctionDeclaration(
            name=self.name,
            description=self.description,
            parameters=_json_schema_to_gemini(self._parameters),
        )

    async def run_async(self, *, args: dict[str, Any], tool_context: Any) -> Any:
        state = {}
        try:
            state = dict(tool_context.state or {})
        except Exception:  # noqa: BLE001
            state = {}

        access_token = str(state.get("access_token") or "")
        tenant_id = str(state.get("tenant_id") or "")
        user_id = str(state.get("user_id") or "")
        empresa_ids = list(state.get("empresa_ids") or [])
        session_id = state.get("session_id")
        channel = str(state.get("channel") or "voice_live")

        if self._pending_bus is not None:
            self._pending_bus.push(
                {
                    "type": "tool_status",
                    "agent": self._domain,
                    "message": f"Consultando {self.name}…",
                }
            )

        call_args = dict(args or {})
        call_args.setdefault("conta_id", tenant_id)
        if not call_args.get("empresa_ids"):
            call_args["empresa_ids"] = empresa_ids

        if self._domain == "financeiro":
            result = await run_financeiro_tool(
                tool_name=self.name,
                args=call_args,
                access_token=access_token,
                empresa_ids=empresa_ids,
                tenant_id=tenant_id,
                user_id=user_id,
                session_id=str(session_id) if session_id else None,
            )
        else:
            result = await run_vendas_tool(
                tool_name=self.name,
                args=call_args,
                access_token=access_token,
                tenant_id=tenant_id,
                user_id=user_id,
                empresa_ids=empresa_ids,
                session_id=str(session_id) if session_id else None,
            )

        if result.pending_action:
            action = result.pending_action
            action_id = str(
                action.get("id")
                or action.get("pending_action_id")
                or action.get("action_id")
                or ""
            )
            summary = str(
                action.get("action_summary")
                or action.get("summary")
                or result.message
                or self.name
            )
            if self._pending_bus is not None and channel == "voice_live":
                self._pending_bus.push(
                    {
                        "type": "approval_required",
                        "action_id": action_id,
                        "summary": summary,
                    }
                )
            return {
                "status": "pending_approval",
                "action_id": action_id,
                "summary": summary,
                "message": (
                    "Ação enviada para a Central de Aprovações. "
                    "Avise o usuário que o botão de confirmação está na tela."
                ),
            }

        if not result.ok:
            return {"ok": False, "error": result.message or "Falha na tool"}

        data = result.data
        # Compacta listas grandes para o modelo de voz
        if isinstance(data, list) and len(data) > 12:
            data = data[:12]
        try:
            return {"ok": True, "data": data, "message": result.message}
        except Exception:  # noqa: BLE001
            return {"ok": True, "data": json.loads(json.dumps(data, default=str))}


def _domain_from_route(current_route: str | None, requested: str | None = None) -> str:
    if requested in {"vendas", "financeiro", "atendimento"}:
        return requested
    route = (current_route or "").lower()
    if "financeiro" in route:
        return "financeiro"
    if "atendimento" in route:
        return "atendimento"
    return "vendas"


@dataclass
class LiveOrchestratorBundle:
    agent: LlmAgent
    live_model_id: str
    domain: str
    system_prompt: str
    pending_bus: LivePendingBus
    tool_names: list[str]


async def build_ze_orchestrator_for_user(
    *,
    user_ctx: UserContext,
    mode: str = "live",
    current_route: str | None = None,
    domain: str | None = None,
    empresa_ids: list[str] | None = None,
    session_id: str | None = None,
) -> LiveOrchestratorBundle:
    """Monta LlmAgent ADK com tools do domínio e prompt de negócio."""
    _ = mode
    apply_adk_live_audio_protocol_patch()
    resolved = _domain_from_route(current_route, domain)
    cfg = await _load_agent_config(user_ctx.access_token, resolved)

    if resolved == "financeiro":
        bundle = build_financeiro_agent_bundle(cfg.get("business_rules"))
    else:
        # atendimento reusa vendas por enquanto (mesmo catálogo operacional)
        bundle = build_vendas_agent_bundle(cfg.get("business_rules"))
        resolved = "vendas" if resolved != "financeiro" else resolved

    system_prompt = f"{bundle['system_prompt']}\n\n{LIVE_VOICE_RULES}"
    model_from_cfg = (cfg.get("model_code") or "").strip()
    live_model = await resolve_live_model_code(user_ctx.access_token)
    # Se config do agente apontar explicitamente para um live, respeita
    if "live" in model_from_cfg.lower() or "native-audio" in model_from_cfg.lower():
        live_model = model_from_cfg

    tool_defs: list[dict[str, Any]] = list(bundle.get("tools") or [])
    allowed = filter_tools_for_role(
        user_ctx.role, [t["name"] for t in tool_defs if t.get("name")]
    )
    pending_bus = LivePendingBus()
    tools: list[BaseTool] = []
    for tdef in tool_defs:
        name = tdef.get("name")
        if not name or name not in allowed:
            continue
        tools.append(
            CatalogRpcTool(
                name=name,
                description=str(tdef.get("description") or name),
                parameters=tdef.get("parameters"),
                domain=resolved,
                pending_bus=pending_bus,
            )
        )

    agent = LlmAgent(
        name=f"ze_{resolved}_live",
        model=live_model,
        instruction=system_prompt,
        tools=tools,
    )

    # Garante que GOOGLE_API_KEY exista para o ADK
    from app.core.config import get_settings
    import os

    settings = get_settings()
    key = (settings.gemini_api_key or "").strip()
    if key:
        os.environ.setdefault("GOOGLE_API_KEY", key)
        os.environ.setdefault("GEMINI_API_KEY", key)

    _ = (empresa_ids, session_id, SupabaseUserClient)  # contexto montado no WS
    return LiveOrchestratorBundle(
        agent=agent,
        live_model_id=live_model,
        domain=resolved,
        system_prompt=system_prompt,
        pending_bus=pending_bus,
        tool_names=allowed,
    )
