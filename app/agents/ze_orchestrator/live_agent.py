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
from app.agents.domains.vendas.catalog import (
    VENDAS_CATALOG,
    by_name as vendas_tool_by_name,
)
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


# Padrão de domínio: Live de Vendas espelha 100% do catálogo (HITL continua HITL).
# Juntar pedido usa mesclar_pedidos (igual ao botão Juntar / F10 da tela Vender).
LIVE_VENDAS_TOOLS: set[str] = {str(t["name"]) for t in VENDAS_CATALOG if t.get("name")}

LIVE_FINANCEIRO_TOOLS = {
    "painel_financeiro",
    "fluxo_caixa",
    "listar_titulos",
    "obter_titulo",
    "listar_contas",
}

TOOL_STATUS_PT = {
    # Vendas — leituras
    "obter_config_vendas": "Lendo configuração de vendas…",
    "listar_catalogo": "Carregando o catálogo…",
    "buscar_catalogo": "Procurando no catálogo…",
    "listar_mais_vendidos": "Vendo os mais vendidos…",
    "listar_clientes": "Buscando clientes…",
    "obter_cliente": "Abrindo a ficha do cliente…",
    "listar_comentarios_cliente": "Lendo comentários do cliente…",
    "listar_mesas": "Consultando o mapa de mesas…",
    "listar_comandas": "Consultando as comandas…",
    "listar_pedidos": "Consultando pedidos…",
    "buscar_pedidos": "Buscando pedidos…",
    "obter_pedido": "Abrindo detalhes do pedido…",
    "listar_operadores_vendas": "Listando atendentes…",
    "obter_caixa": "Consultando o caixa atual…",
    "listar_caixas": "Listando histórico de caixas…",
    "obter_caixa_detalhe": "Abrindo detalhes do caixa…",
    "resumo_vendas": "Calculando resumo de vendas…",
    "buscar_base_conhecimento": "Consultando a base de conhecimento…",
    # Vendas — escritas diretas de pedido
    "abrir_pedido": "Abrindo o pedido…",
    "definir_cliente_pedido": "Vinculando cliente ao pedido…",
    "transferir_pedido_mesa": "Transferindo pedido de mesa…",
    "definir_comandas_pedido": "Atualizando comandas do pedido…",
    "transferir_pedido_comanda": "Atualizando comanda do pedido…",
    "mesclar_pedidos": "Juntando os pedidos…",
    "adicionar_item_pedido": "Incluindo item no pedido…",
    "alterar_item_pedido": "Alterando item do pedido…",
    "remover_item_pedido": "Removendo item do pedido…",
    "aplicar_desconto": "Aplicando desconto…",
    "registrar_pagamento": "Registrando pagamento…",
    "estornar_pagamento": "Estornando pagamento…",
    "enviar_itens_preparo": "Enviando para o preparo…",
    "concluir_pedido": "Concluindo o pedido…",
    # Vendas — HITL (aprovação humana)
    "cancelar_pedido": "Enviando cancelamento para aprovação…",
    "salvar_config_vendas": "Enviando alteração de configuração para aprovação…",
    "salvar_categoria_catalogo": "Enviando categoria para aprovação…",
    "excluir_categoria_catalogo": "Enviando exclusão de categoria para aprovação…",
    "salvar_item_catalogo": "Enviando item do catálogo para aprovação…",
    "excluir_item_catalogo": "Enviando exclusão de item para aprovação…",
    "salvar_cliente": "Enviando cadastro de cliente para aprovação…",
    "excluir_cliente": "Enviando exclusão de cliente para aprovação…",
    "salvar_comentario_cliente": "Enviando comentário para aprovação…",
    "excluir_comentario_cliente": "Enviando exclusão de comentário para aprovação…",
    "criar_comandas_faixa": "Enviando criação de comandas para aprovação…",
    "criar_mesas_faixa": "Enviando criação de mesas para aprovação…",
    "excluir_comanda": "Enviando exclusão de comanda para aprovação…",
    "salvar_ambiente": "Enviando ambiente para aprovação…",
    "excluir_ambiente": "Enviando exclusão de ambiente para aprovação…",
    "salvar_mesa": "Enviando mesa para aprovação…",
    "excluir_mesa": "Enviando exclusão de mesa para aprovação…",
    "vincular_mesa_comanda": "Enviando vínculo mesa-comanda para aprovação…",
    "desvincular_mesa_comanda": "Enviando desvínculo mesa-comanda para aprovação…",
    "abrir_caixa": "Enviando abertura de caixa para aprovação…",
    "lancar_movimento_caixa": "Enviando movimento de caixa para aprovação…",
    "conferir_caixa_pagamento": "Enviando conferência de caixa para aprovação…",
    "fechar_caixa": "Enviando fechamento de caixa para aprovação…",
    # Financeiro
    "painel_financeiro": "Abrindo o painel financeiro…",
    "fluxo_caixa": "Consultando fluxo de caixa…",
    "listar_titulos": "Listando títulos…",
    "obter_titulo": "Abrindo o título…",
    "listar_contas": "Listando contas…",
}

LIVE_VOICE_RULES = """
<modo_voz_live>
Você está em conversa por voz em tempo real (Gemini Live), como uma ligação de telefone com o operador.
- Fale em frases curtas, naturais e acolhedoras. Evite markdown, tabelas, blocos de código e listas longas.
- Na saudação inicial: cumprimente com o nome do personagem configurado em uma frase curta —
  NÃO leia o prompt, NÃO liste capacidades, NÃO explique regras.
- Sempre oriente o usuário: se faltar um dado (comanda, item, cliente ambíguo), faça UMA pergunta direta e sugira o próximo passo.
- Cliente pelo nome: use ou busque cliente apenas no início (se citado) ou quando a fala pedir/mencionar um cliente (“pedido da Maria”, “vincule o João”). NÃO busque cliente nem repita o nome em todo turno sem necessidade.
- Juntar pedido: use sempre `mesclar_pedidos` (igual ao botão Juntar do PDV).
- Não peça para o usuário digitar o que acabou de falar; use todas as tools de Vendas disponíveis na hora.
- SEMPRE use tools para dados reais. Nunca invente números, valores ou UUIDs.
- Se a tool retornar ok=false, diga o erro de forma amigável e tente outra tool se fizer sentido (ex.: listar_comandas antes de abrir_pedido).
- Se pending_approval: diga em voz natural que o cartão de aprovação apareceu na tela e que ele pode confirmar ou rejeitar ali mesmo.
- Se receber um anexo (foto de cardápio, PDF, lista): confirme que recebeu, leia o conteúdo e proponha as ações (ex.: cadastrar itens via `salvar_item_catalogo` com aprovação na tela) ou consulte o conteúdo conforme pedido.
- Comanda livre + item: listar_comandas → abrir_pedido → adicionar_item_pedido.
- Com uma empresa no escopo, use-a automaticamente.
</modo_voz_live>
""".strip()

DEFAULT_LIVE_CONFIG: dict[str, Any] = {
    "voice_name": "Aoede",
    "character_name": "Zé",
    "persona_text": "",
    "greeting_text": "",
    "language_code": "pt-BR",
}


def normalize_live_config(raw: dict[str, Any] | None) -> dict[str, Any]:
    base = dict(DEFAULT_LIVE_CONFIG)
    if not isinstance(raw, dict):
        return base
    voice = str(raw.get("voice_name") or base["voice_name"]).strip() or "Aoede"
    character = str(raw.get("character_name") or base["character_name"]).strip() or "Zé"
    persona = str(raw.get("persona_text") or "")
    greeting = str(raw.get("greeting_text") or "")
    language = str(raw.get("language_code") or base["language_code"]).strip() or "pt-BR"
    out = {
        "voice_name": voice,
        "character_name": character[:40],
        "persona_text": persona[:2000],
        "greeting_text": greeting[:500],
        "language_code": language[:16],
    }
    if raw.get("empresa_id"):
        out["empresa_id"] = str(raw["empresa_id"])
    return out


def compose_live_persona_block(cfg: dict[str, Any]) -> str:
    name = (cfg.get("character_name") or "Zé").strip() or "Zé"
    persona = (cfg.get("persona_text") or "").strip()
    language = (cfg.get("language_code") or "pt-BR").strip() or "pt-BR"
    lines = [
        "<personagem_live>",
        f"Seu nome de apresentação é «{name}».",
        f"Idioma falado: {language}.",
    ]
    if persona:
        lines.append(f"Personalidade e estilo de fala: {persona}")
    lines.append("Isso não sobrescreve regras técnicas nem de segurança.")
    lines.append("</personagem_live>")
    return "\n".join(lines)


def build_live_kickoff_text(cfg: dict[str, Any]) -> str:
    name = (cfg.get("character_name") or "Zé").strip() or "Zé"
    custom = (cfg.get("greeting_text") or "").strip()
    if custom:
        return (
            "Responda só com uma saudação curta, no máximo uma frase, "
            f"seguindo esta orientação: {custom}. Não liste funções."
        )
    return (
        "Responda só com uma saudação curta, no máximo uma frase: "
        f"diga que é o {name} e pergunte em que pode ajudar. Não liste funções."
    )


async def load_live_config_for_empresa(
    access_token: str,
    empresa_id: str | None,
) -> dict[str, Any]:
    if not empresa_id:
        return normalize_live_config(None)
    try:
        from app.core.supabase_client import SupabaseUserClient

        client = SupabaseUserClient(access_token)
        row = await client.rpc("agent_obter_live_config", {"p_empresa_id": empresa_id})
        if isinstance(row, dict):
            return normalize_live_config(row)
    except Exception as exc:  # noqa: BLE001
        logger.warning("load live config empresa=%s: %s", empresa_id, exc)
    return normalize_live_config(None)


@dataclass
class LivePendingBus:
    """Fila in-process para o WebSocket emitir approval_required / tool_status."""

    events: list[dict[str, Any]] = field(default_factory=list)
    hitl_batches: dict[str, str] = field(default_factory=dict)
    hitl_batch_at: dict[str, float] = field(default_factory=dict)
    hitl_counts: dict[str, int] = field(default_factory=dict)

    def push(self, event: dict[str, Any]) -> None:
        self.events.append(event)

    def drain(self) -> list[dict[str, Any]]:
        out = list(self.events)
        self.events.clear()
        return out

    def batch_id_for(self, tool_name: str, *, window_sec: float = 45.0) -> str:
        """Reutiliza batch_id da mesma tool dentro de uma janela (mesmo turno Live)."""
        import time
        from uuid import uuid4

        now = time.monotonic()
        prev = self.hitl_batch_at.get(tool_name)
        if tool_name not in self.hitl_batches or prev is None or (now - prev) > window_sec:
            self.hitl_batches[tool_name] = str(uuid4())
            self.hitl_counts[tool_name] = 0
        self.hitl_batch_at[tool_name] = now
        self.hitl_counts[tool_name] = self.hitl_counts.get(tool_name, 0) + 1
        return self.hitl_batches[tool_name]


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
        # Escopo confiável do JWT/sessão — nunca aceite empresa inventada pelo modelo
        # (ex.: slug "Padaria_CNPJ_…"), senão a RPC quebra com uuid inválido.
        if empresa_ids:
            call_args["empresa_ids"] = list(empresa_ids)
            if call_args.get("empresa_id") not in empresa_ids:
                call_args["empresa_id"] = empresa_ids[0]
        else:
            call_args["empresa_ids"] = []
            call_args.pop("empresa_id", None)

        batch_id: str | None = None
        from app.agents.callbacks.security import hitl_tool_names

        if self.name in hitl_tool_names() and self._pending_bus is not None:
            batch_id = self._pending_bus.batch_id_for(self.name)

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
                    batch_id=batch_id,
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
                    batch_id=batch_id,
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
            action_batch = action.get("batch_id") or batch_id
            if self._pending_bus is not None and channel == "voice_live":
                self._pending_bus.push(
                    {
                        "type": "approval_required",
                        "action_id": action_id,
                        "summary": summary,
                        "batch_id": action_batch,
                        "tool_name": self.name,
                        "pending_action": action,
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
            if self._domain == "vendas":
                meta = vendas_tool_by_name(self.name)
                if meta and meta.get("kind") == "write":
                    self._pending_bus.push({"type": "mutation", "entity": "vendas"})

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
    if tool_name == "listar_clientes" and isinstance(data, list):
        if not data:
            return "Nenhum cliente encontrado com esse filtro."
        nomes = [str(r.get("nome") or "?") for r in data[:8] if isinstance(r, dict)]
        return f"{len(data)} cliente(s): " + ", ".join(nomes)
    if tool_name == "buscar_base_conhecimento" and isinstance(data, list):
        if not data:
            return "Nenhum trecho encontrado na base de conhecimento."
        trechos = [str(r.get("content") or "")[:180] for r in data[:3] if isinstance(r, dict)]
        return f"{len(data)} trecho(s) na base: " + " | ".join(trechos)
    if tool_name == "resumo_vendas" and isinstance(data, dict):
        return (
            f"Resumo de vendas: {data.get('quantidade_pedidos') or data.get('qtd_pedidos') or '?'} pedido(s), "
            f"total R$ {data.get('total_vendas') or data.get('faturamento') or data.get('total') or '?'}."
        )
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
    live_config: dict[str, Any] = field(default_factory=lambda: dict(DEFAULT_LIVE_CONFIG))
    kickoff_text: str = ""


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

    scoped_empresas = list(empresa_ids or user_ctx.empresa_ids or [])
    live_cfg = await load_live_config_for_empresa(
        user_ctx.access_token,
        scoped_empresas[0] if scoped_empresas else None,
    )
    persona_block = compose_live_persona_block(live_cfg)
    system_prompt = (
        f"{bundle['system_prompt']}\n\n{LIVE_VOICE_RULES}\n\n{persona_block}"
    )
    model_from_cfg = (cfg.get("model_code") or "").strip()
    live_model = await resolve_live_model_code(user_ctx.access_token)
    if "live" in model_from_cfg.lower() or "native-audio" in model_from_cfg.lower():
        live_model = model_from_cfg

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

    kickoff = build_live_kickoff_text(live_cfg)
    logger.info(
        "live orchestrator domain=%s model=%s voice=%s character=%s tools=%s empresas=%s",
        resolved,
        live_model,
        live_cfg.get("voice_name"),
        live_cfg.get("character_name"),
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
        live_config=live_cfg,
        kickoff_text=kickoff,
    )
