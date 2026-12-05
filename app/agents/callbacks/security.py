from __future__ import annotations

from typing import Any

from app.core.supabase_client import SupabaseUserClient

# Tools de mutação crítica → HITL
HITL_TOOLS = {
    "abrir_pedido",
    "adicionar_item_pedido",
    "aplicar_desconto",
    "concluir_pedido",
    "cancelar_pedido",
    "salvar_item_catalogo",
    "registrar_pagamento",
    "salvar_cliente",
}

READ_TOOLS_BY_ROLE = {
    "owner": None,  # todas
    "admin": None,
    "membro": {
        "listar_pedidos",
        "obter_pedido",
        "buscar_pedidos",
        "buscar_catalogo",
        "listar_catalogo",
        "listar_clientes",
        "resumo_vendas",
        "listar_mesas",
        "listar_comandas",
        "buscar_base_conhecimento",
        "abrir_pedido",
        "adicionar_item_pedido",
        "aplicar_desconto",
        "concluir_pedido",
        "cancelar_pedido",
        "salvar_item_catalogo",
        "registrar_pagamento",
        "salvar_cliente",
    },
}


def filter_tools_for_role(role: str | None, tool_names: list[str]) -> list[str]:
    allowed = READ_TOOLS_BY_ROLE.get(role or "membro")
    if allowed is None:
        return tool_names
    return [t for t in tool_names if t in allowed]


async def create_pending_action(
    *,
    tenant_id: str,
    user_id: str,
    access_token: str,
    agent_domain: str,
    tool_name: str,
    action_summary: str,
    payload_json: dict[str, Any],
    session_id: str | None = None,
) -> dict[str, Any]:
    """Registra mutação crítica para a Central de Aprovações (não executa a RPC)."""
    _ = (tenant_id, user_id)
    client = SupabaseUserClient(access_token)
    result = await client.rpc(
        "agent_criar_pending_action",
        {
            "p_domain": agent_domain,
            "p_tool_name": tool_name,
            "p_summary": action_summary,
            "p_payload": payload_json,
            "p_session_id": session_id,
        },
    )
    if isinstance(result, dict):
        return result
    return {
        "pending_action_id": result,
        "status": "pending",
        "tool_name": tool_name,
        "action_summary": action_summary,
        "requires_approval": True,
    }


async def execute_pending_action(
    *,
    action: dict[str, Any],
    approver_token: str,
    approver_user_id: str,
) -> Any:
    """Executa a RPC correspondente com o JWT do aprovador."""
    _ = approver_user_id
    tool = action["tool_name"]
    payload = action.get("payload_json") or {}
    client = SupabaseUserClient(approver_token)

    rpc_map = {
        "abrir_pedido": ("abrir_pedido", payload),
        "adicionar_item_pedido": ("adicionar_item_pedido", payload),
        "aplicar_desconto": ("aplicar_desconto", payload),
        "concluir_pedido": ("concluir_pedido", payload),
        "cancelar_pedido": ("cancelar_pedido", payload),
        "salvar_item_catalogo": ("salvar_item_catalogo", payload),
        "registrar_pagamento": ("registrar_pagamento", payload),
        "salvar_cliente": ("salvar_cliente", payload),
    }
    if tool not in rpc_map:
        raise ValueError(f"Tool sem mapeamento RPC: {tool}")

    fn, args = rpc_map[tool]
    try:
        result = await client.rpc(fn, args)
        await client.rpc(
            "agent_decidir_pending_action",
            {
                "p_id": action["id"],
                "p_status": "executed",
                "p_note": None,
                "p_result": result if isinstance(result, (dict, list)) else {"result": result},
            },
        )
        return result
    except Exception:
        await client.rpc(
            "agent_decidir_pending_action",
            {
                "p_id": action["id"],
                "p_status": "failed",
                "p_note": "falha na execução RPC",
                "p_result": None,
            },
        )
        raise
