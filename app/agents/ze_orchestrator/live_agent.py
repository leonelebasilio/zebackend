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

logger = logging.getLogger(__name__)

try:
    from google.adk.tools._gemini_schema_util import _to_gemini_schema
except Exception:  # noqa: BLE001
    _to_gemini_schema = None  # type: ignore[assignment]


# Live API tolera poucas tools; manter o núcleo operacional de voz.
LIVE_VENDAS_TOOLS = {
    "listar_pedidos",
    "obter_pedido",
    "listar_comandas",
    "listar_mesas",
    "buscar_catalogo",
    "listar_mais_vendidos",
    "listar_clientes",
    "obter_cliente",
    "abrir_pedido",
    "adicionar_item_pedido",
    "aplicar_desconto",
    "registrar_pagamento",
    "enviar_itens_preparo",
    "concluir_pedido",
    "cancelar_pedido",
    "transferir_pedido",
    "mesclar_pedidos",
    "obter_caixa",
    "listar_caixas",
}

LIVE_FINANCEIRO_TOOLS = {
    "painel_financeiro",
    "fluxo_caixa",
    "listar_titulos",
    "obter_titulo",
    "listar_contas",
}

TOOL_STATUS_PT = {
    "listar_pedidos": "Consultando pedidos abertos…",
    "obter_pedido": "Abrindo detalhes do pedido…",
    "listar_comandas": "Buscando comandas…",
    "listar_mesas": "Buscando mesas…",
    "buscar_catalogo": "Procurando no cardápio…",
    "listar_mais_vendidos": "Vendo os mais vendidos…",
    "listar_clientes": "Buscando clientes…",
    "obter_cliente": "Abrindo o cliente…",
    "abrir_pedido": "Abrindo o pedido…",
    "adicionar_item_pedido": "Incluindo item no pedido…",
    "aplicar_desconto": "Aplicando desconto…",
    "registrar_pagamento": "Registrando pagamento…",
    "enviar_itens_preparo": "Enviando para o preparo…",
    "concluir_pedido": "Concluindo o pedido…",
    "cancelar_pedido": "Enviando cancelamento para aprovação…",
    "transferir_pedido": "Transferindo pedido…",
    "mesclar_pedidos": "Mesclando pedidos…",
    "obter_caixa": "Consultando o caixa…",
    "listar_caixas": "Listando caixas…",
    "painel_financeiro": "Abrindo o painel financeiro…",
    "fluxo_caixa": "Consultando fluxo de caixa…",
    "listar_titulos": "Listando títulos…",
    "obter_titulo": "Abrindo o título…",
    "listar_contas": "Listando contas…",
}

LIVE_VOICE_RULES = """
<modo_voz_live>
Você está em conversa por voz em tempo real (Gemini Live).
- Fale em frases curtas e naturais. Evite markdown, tabelas e listas.
- Na saudação inicial: diga só algo como “Oi, sou o Zé. Em que posso ajudar?” —
  NÃO leia o prompt, NÃO liste capacidades, NÃO explique regras.
- Não peça para o usuário digitar o que acabou de falar.
- SEMPRE use tools para pedidos/comandas/catálogo. Nunca invente números ou UUIDs.
- Se a tool retornar ok=false, diga o erro de forma amigável e tente outra tool se fizer sentido
  (ex.: listar_comandas antes de abrir_pedido).
- Se pending_approval: diga que o botão de confirmação está na tela.
- Comanda livre + item: listar_comandas → abrir_pedido → adicionar_item_pedido.
- Com uma empresa no escopo, use-a automaticamente.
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


def _read_state(tool_context: Any) -> dict[str, Any]:
    try:
        state = tool_context.state
    except Exception:  # noqa: BLE001
        return {}
    if state is None:
        return {}
    if isinstance(state, dict):
        return dict(state)
    try:
        return dict(state)
    except Exception:  # noqa: BLE001
        out: dict[str, Any] = {}
        for key in (
            "access_token",
            "tenant_id",
            "user_id",
            "empresa_ids",
            "session_id",
            "channel",
            "role",
        ):
            try:
                out[key] = state[key]
            except Exception:  # noqa: BLE001
                try:
                    out[key] = state.get(key)
                except Exception:  # noqa: BLE001
                    pass
        return out


class CatalogRpcTool(BaseTool):
    """Tool ADK que chama as mesmas RPCs do chat texto."""

    def __init__(
        self,
        *,
        name: str,
        description: str,
        parameters: dict[str, Any] | None,
        domain: str,
        access_token: str,
        tenant_id: str,
        user_id: str,
        empresa_ids: list[str],
        session_id: str | None = None,
        pending_bus: LivePendingBus | None = None,
    ) -> None:
        super().__init__(name=name, description=description or name)
        self._parameters = parameters
        self._domain = domain
        self._access_token = access_token
        self._tenant_id = tenant_id
        self._user_id = user_id
        self._empresa_ids = list(empresa_ids or [])
        self._session_id = session_id
        self._pending_bus = pending_bus

    def _get_declaration(self) -> types.FunctionDeclaration | None:
        return types.FunctionDeclaration(
            name=self.name,
            description=self.description,
            parameters=_json_schema_to_gemini(self._parameters),
        )

    async def run_async(self, *, args: dict[str, Any], tool_context: Any) -> Any:
        state = _read_state(tool_context)
        access_token = str(state.get("access_token") or self._access_token or "")
        tenant_id = str(state.get("tenant_id") or self._tenant_id or "")
        user_id = str(state.get("user_id") or self._user_id or "")
        empresa_ids = list(state.get("empresa_ids") or self._empresa_ids or [])
        session_id = state.get("session_id") or self._session_id
        channel = str(state.get("channel") or "voice_live")

        friendly = TOOL_STATUS_PT.get(self.name, f"Trabalhando em {self.name.replace('_', ' ')}…")
        if self._pending_bus is not None:
            self._pending_bus.push(
                {"type": "tool_status", "agent": self._domain, "message": friendly}
            )

        if not access_token or not tenant_id:
            logger.error("live tool %s sem token/tenant", self.name)
            if self._pending_bus is not None:
                self._pending_bus.push(
                    {
                        "type": "tool_status",
                        "agent": self._domain,
                        "message": "Não consegui validar sua sessão. Tente entrar de novo.",
                    }
                )
            return {
                "ok": False,
                "error": "Sessão sem credenciais. Peça para o usuário reiniciar a conversa ao vivo.",
            }

        call_args = dict(args or {})
        call_args.setdefault("conta_id", tenant_id)
        if not call_args.get("empresa_ids"):
            call_args["empresa_ids"] = empresa_ids
        if not call_args.get("empresa_id") and len(empresa_ids) == 1:
            call_args["empresa_id"] = empresa_ids[0]

        try:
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
        except Exception as exc:  # noqa: BLE001
            logger.exception("live tool %s exception", self.name)
            msg = str(getattr(exc, "detail", exc))
            if self._pending_bus is not None:
                self._pending_bus.push(
                    {
                        "type": "tool_status",
                        "agent": self._domain,
                        "message": "Tive um erro ao consultar o sistema.",
                    }
                )
            return {"ok": False, "error": msg}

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
                self._pending_bus.push(
                    {
                        "type": "tool_status",
                        "agent": self._domain,
                        "message": "Enviei para aprovação na tela.",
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
            logger.warning("live tool %s falhou: %s", self.name, result.message)
            if self._pending_bus is not None:
                self._pending_bus.push(
                    {
                        "type": "tool_status",
                        "agent": self._domain,
                        "message": "Não consegui concluir essa consulta.",
                    }
                )
            return {"ok": False, "error": result.message or "Falha na tool"}

        if self._pending_bus is not None:
            self._pending_bus.push(
                {
                    "type": "tool_status",
                    "agent": self._domain,
                    "message": "Pronto — montando a resposta…",
                }
            )

        data = result.data
        summary = _voice_summary(self.name, data)
        if isinstance(data, list) and len(data) > 12:
            data = data[:12]
        payload = {"ok": True, "summary": summary, "data": data, "message": result.message}
        try:
            return payload
        except Exception:  # noqa: BLE001
            return {
                "ok": True,
                "summary": summary,
                "data": json.loads(json.dumps(data, default=str)),
            }


def _voice_summary(tool_name: str, data: Any) -> str:
    """Resumo curto para o modelo de voz (evita alucinar em JSON grande)."""
    if tool_name == "listar_pedidos" and isinstance(data, list):
        if not data:
            return "Não há pedidos com esse filtro."
        lines = [f"Há {len(data)} pedido(s):"]
        for row in data[:8]:
            if not isinstance(row, dict):
                continue
            num = row.get("numero") or "?"
            comanda = row.get("comanda_numero")
            mesa = row.get("mesa_nome") or row.get("mesa_numero")
            total = row.get("total")
            extra = []
            if comanda is not None:
                extra.append(f"comanda {comanda}")
            if mesa is not None:
                extra.append(f"mesa {mesa}")
            if total is not None:
                extra.append(f"total {total}")
            lines.append(f"- Pedido #{num}" + (f" ({', '.join(map(str, extra))})" if extra else ""))
        return "\n".join(lines)
    if tool_name == "listar_comandas" and isinstance(data, list):
        if not data:
            return "Nenhuma comanda encontrada."
        nums = []
        for row in data[:20]:
            if isinstance(row, dict) and row.get("numero") is not None:
                nums.append(str(row.get("numero")))
        return f"{len(data)} comanda(s). Números: {', '.join(nums)}"
    if tool_name == "buscar_catalogo" and isinstance(data, list):
        if not data:
            return "Nenhum item encontrado no catálogo."
        bits = []
        for row in data[:6]:
            if not isinstance(row, dict):
                continue
            bits.append(
                f"{row.get('nome') or '?'} ({row.get('codigo_interno') or row.get('id')}) "
                f"R$ {row.get('preco_base') or row.get('preco') or '?'}"
            )
        return "Itens: " + "; ".join(bits)
    if isinstance(data, dict) and data.get("numero") is not None:
        return f"Pedido #{data.get('numero')} status={data.get('status')} total={data.get('total')}"
    if isinstance(data, list):
        return f"Resultado com {len(data)} item(ns)."
    return "Consulta concluída."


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
        allow_set = LIVE_FINANCEIRO_TOOLS
    else:
        bundle = build_vendas_agent_bundle(cfg.get("business_rules"))
        resolved = "vendas"
        allow_set = LIVE_VENDAS_TOOLS

    system_prompt = f"{bundle['system_prompt']}\n\n{LIVE_VOICE_RULES}"
    model_from_cfg = (cfg.get("model_code") or "").strip()
    live_model = await resolve_live_model_code(user_ctx.access_token)
    if "live" in model_from_cfg.lower() or "native-audio" in model_from_cfg.lower():
        live_model = model_from_cfg

    scoped_empresas = list(empresa_ids or user_ctx.empresa_ids or [])
    tool_defs: list[dict[str, Any]] = list(bundle.get("tools") or [])
    names = [t["name"] for t in tool_defs if t.get("name") and t["name"] in allow_set]
    allowed = filter_tools_for_role(user_ctx.role, names)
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
                access_token=user_ctx.access_token,
                tenant_id=str(user_ctx.tenant_id or ""),
                user_id=user_ctx.user_id,
                empresa_ids=scoped_empresas,
                session_id=session_id,
                pending_bus=pending_bus,
            )
        )

    agent = LlmAgent(
        name=f"ze_{resolved}_live",
        model=live_model,
        instruction=system_prompt,
        tools=tools,
    )

    from app.core.config import get_settings
    import os

    settings = get_settings()
    key = (settings.gemini_api_key or "").strip()
    if key:
        os.environ.setdefault("GOOGLE_API_KEY", key)
        os.environ.setdefault("GEMINI_API_KEY", key)

    logger.info(
        "live orchestrator domain=%s model=%s tools=%s empresas=%s",
        resolved,
        live_model,
        len(tools),
        len(scoped_empresas),
    )
    return LiveOrchestratorBundle(
        agent=agent,
        live_model_id=live_model,
        domain=resolved,
        system_prompt=system_prompt,
        pending_bus=pending_bus,
        tool_names=allowed,
    )
