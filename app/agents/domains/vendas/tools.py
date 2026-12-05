from __future__ import annotations

from typing import Any

from app.agents.callbacks.security import HITL_TOOLS, create_pending_action
from app.agents.domains.vendas.schemas import ToolResult
from app.core.supabase_client import SupabaseUserClient


async def run_vendas_tool(
    *,
    tool_name: str,
    args: dict[str, Any],
    access_token: str,
    tenant_id: str,
    user_id: str,
    empresa_ids: list[str],
    session_id: str | None = None,
) -> ToolResult:
    client = SupabaseUserClient(access_token)

    # injeta empresas do contexto quando vazio
    if "empresa_ids" in args and not args.get("empresa_ids"):
        args["empresa_ids"] = empresa_ids
    if tool_name in HITL_TOOLS:
        summary = _summary(tool_name, args)
        pending = await create_pending_action(
            tenant_id=tenant_id,
            user_id=user_id,
            access_token=access_token,
            agent_domain="vendas",
            tool_name=tool_name,
            action_summary=summary,
            payload_json=_to_rpc_payload(tool_name, args),
            session_id=session_id,
        )
        return ToolResult(
            ok=True,
            pending_action=pending,
            message=f"Ação pendente de aprovação: {summary}",
        )

    data = await _execute_read(client, tool_name, args)
    return ToolResult(ok=True, data=data)


def _summary(tool_name: str, args: dict[str, Any]) -> str:
    if tool_name == "cancelar_pedido":
        return f"Cancelar pedido {args.get('pedido_id')} — {args.get('motivo')}"
    if tool_name == "concluir_pedido":
        return f"Concluir pedido {args.get('pedido_id')}"
    if tool_name == "aplicar_desconto":
        return f"Desconto R$ {args.get('valor')} no pedido {args.get('pedido_id')}"
    if tool_name == "abrir_pedido":
        return f"Abrir pedido na empresa {args.get('empresa_id')}"
    if tool_name == "adicionar_item_pedido":
        return f"Adicionar item {args.get('catalogo_item_id')} x{args.get('quantidade')} ao pedido {args.get('pedido_id')}"
    if tool_name == "salvar_item_catalogo":
        return "Salvar item de catálogo"
    if tool_name == "registrar_pagamento":
        return f"Registrar pagamento no pedido {args.get('pedido_id')}"
    if tool_name == "salvar_cliente":
        return f"Salvar cliente {args.get('nome') or args.get('p_nome')}"
    return f"Executar {tool_name}"


def _to_rpc_payload(tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
    """Converte args amigáveis → parâmetros p_* das RPCs do frontend."""
    mapping = {
        "cancelar_pedido": {
            "p_pedido_id": args.get("pedido_id"),
            "p_motivo": args.get("motivo", "Solicitado pelo agente"),
        },
        "concluir_pedido": {"p_pedido_id": args.get("pedido_id")},
        "aplicar_desconto": {
            "p_pedido_id": args.get("pedido_id"),
            "p_valor": args.get("valor"),
            "p_motivo": args.get("motivo"),
        },
        "abrir_pedido": {
            "p_empresa_id": args.get("empresa_id"),
            "p_cliente_id": args.get("cliente_id"),
            "p_origem": args.get("origem", "pdv"),
            "p_mesa_id": args.get("mesa_id"),
            "p_comanda_ids": args.get("comanda_ids"),
            "p_agente_ref": "ze_agente",
            "p_agendamento_id": None,
            "p_chave_idempotencia": None,
            "p_comanda_id": None,
        },
        "adicionar_item_pedido": {
            "p_pedido_id": args.get("pedido_id"),
            "p_item_id": args.get("catalogo_item_id") or args.get("item_id"),
            "p_quantidade": args.get("quantidade", 1),
            "p_observacao": args.get("observacao"),
        },
        "salvar_item_catalogo": args
        if any(k.startswith("p_") for k in args)
        else {
            "p_empresa_id": args.get("empresa_id"),
            **{f"p_{k}" if not k.startswith("p_") else k: v for k, v in args.items()},
        },
        "registrar_pagamento": args,
        "salvar_cliente": args,
    }
    return mapping.get(tool_name, args)


async def _execute_read(client: SupabaseUserClient, tool_name: str, args: dict[str, Any]) -> Any:
    if tool_name == "listar_pedidos":
        return await client.rpc(
            "listar_pedidos",
            {
                "p_conta_id": args.get("conta_id"),
                "p_empresa_ids": args.get("empresa_ids") or [],
                "p_status": args.get("status"),
                "p_limite": args.get("limite", 30),
                "p_atendente": None,
                "p_inicio": None,
                "p_fim": None,
                "p_regras_painel": False,
            },
        )
    if tool_name == "obter_pedido":
        return await client.rpc("obter_pedido", {"p_pedido_id": args.get("pedido_id")})
    if tool_name == "buscar_pedidos":
        return await client.rpc(
            "buscar_pedidos",
            {
                "p_conta_id": args.get("conta_id"),
                "p_empresa_ids": args.get("empresa_ids") or [],
                "p_texto": args.get("texto"),
                "p_status": args.get("status"),
                "p_limite": 100,
                "p_atendente": None,
            },
        )
    if tool_name == "buscar_catalogo":
        return await client.rpc(
            "buscar_catalogo",
            {
                "p_empresa_id": args.get("empresa_id"),
                "p_texto": args.get("texto", ""),
                "p_tipo": args.get("tipo"),
            },
        )
    if tool_name == "listar_catalogo":
        return await client.rpc("listar_catalogo", {"p_empresa_ids": args.get("empresa_ids") or []})
    if tool_name == "listar_clientes":
        return await client.rpc(
            "listar_clientes",
            {"p_empresa_ids": args.get("empresa_ids") or [], "p_texto": args.get("texto")},
        )
    if tool_name == "resumo_vendas":
        return await client.rpc(
            "resumo_vendas",
            {
                "p_conta_id": args.get("conta_id"),
                "p_empresa_ids": args.get("empresa_ids") or [],
                "p_de": args.get("de"),
                "p_ate": args.get("ate"),
            },
        )
    if tool_name == "listar_mesas":
        return await client.rpc("listar_mesas", {"p_empresa_ids": args.get("empresa_ids") or []})
    if tool_name == "listar_comandas":
        return await client.rpc("listar_comandas", {"p_empresa_ids": args.get("empresa_ids") or []})
    if tool_name == "buscar_base_conhecimento":
        # RAG MVP: RPC dedicada (pode retornar vazio se sem docs)
        try:
            return await client.rpc(
                "buscar_base_conhecimento",
                {"p_consulta": args.get("consulta", ""), "p_dominio": args.get("dominio", "vendas")},
            )
        except Exception:  # noqa: BLE001
            return []
    raise ValueError(f"Tool de leitura desconhecida: {tool_name}")


VENDAS_TOOL_DEFS = [
    {
        "name": "listar_pedidos",
        "description": "Lista pedidos das empresas do usuário. Opcional filtrar por status (aberto, concluido, cancelado).",
        "parameters": {
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "limite": {"type": "integer"},
            },
        },
    },
    {
        "name": "obter_pedido",
        "description": "Obtém detalhes de um pedido pelo UUID.",
        "parameters": {
            "type": "object",
            "properties": {"pedido_id": {"type": "string"}},
            "required": ["pedido_id"],
        },
    },
    {
        "name": "buscar_catalogo",
        "description": "Busca itens do catálogo por texto na empresa informada.",
        "parameters": {
            "type": "object",
            "properties": {
                "empresa_id": {"type": "string"},
                "texto": {"type": "string"},
                "tipo": {"type": "string"},
            },
            "required": ["empresa_id"],
        },
    },
    {
        "name": "listar_clientes",
        "description": "Lista ou busca clientes das empresas do escopo.",
        "parameters": {
            "type": "object",
            "properties": {"texto": {"type": "string"}},
        },
    },
    {
        "name": "resumo_vendas",
        "description": "Resumo de vendas do período (requer conta_id).",
        "parameters": {
            "type": "object",
            "properties": {
                "conta_id": {"type": "string"},
                "de": {"type": "string"},
                "ate": {"type": "string"},
            },
            "required": ["conta_id"],
        },
    },
    {
        "name": "cancelar_pedido",
        "description": "Solicita cancelamento de pedido (requer aprovação HITL).",
        "parameters": {
            "type": "object",
            "properties": {
                "pedido_id": {"type": "string"},
                "motivo": {"type": "string"},
            },
            "required": ["pedido_id"],
        },
    },
    {
        "name": "concluir_pedido",
        "description": "Solicita conclusão de pedido (requer aprovação HITL).",
        "parameters": {
            "type": "object",
            "properties": {"pedido_id": {"type": "string"}},
            "required": ["pedido_id"],
        },
    },
    {
        "name": "aplicar_desconto",
        "description": "Solicita desconto em pedido (requer aprovação HITL).",
        "parameters": {
            "type": "object",
            "properties": {
                "pedido_id": {"type": "string"},
                "valor": {"type": "number"},
                "motivo": {"type": "string"},
            },
            "required": ["pedido_id", "valor", "motivo"],
        },
    },
    {
        "name": "abrir_pedido",
        "description": "Solicita abertura de pedido (requer aprovação HITL).",
        "parameters": {
            "type": "object",
            "properties": {
                "empresa_id": {"type": "string"},
                "cliente_id": {"type": "string"},
                "origem": {"type": "string"},
            },
            "required": ["empresa_id"],
        },
    },
    {
        "name": "buscar_base_conhecimento",
        "description": "Busca trechos da base de conhecimento do tenant.",
        "parameters": {
            "type": "object",
            "properties": {
                "consulta": {"type": "string"},
                "dominio": {"type": "string"},
            },
            "required": ["consulta"],
        },
    },
]
