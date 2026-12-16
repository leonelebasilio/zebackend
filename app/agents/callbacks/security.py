from __future__ import annotations

from typing import Any

from app.agents.domains.financeiro.catalog import hitl_names as fin_hitl
from app.agents.domains.vendas.catalog import hitl_names as vendas_hitl
from app.core.supabase_client import SupabaseUserClient


def hitl_tool_names() -> set[str]:
    return set(vendas_hitl()) | set(fin_hitl())


# compat
HITL_TOOLS = hitl_tool_names()


def filter_tools_for_role(role: str | None, tool_names: list[str]) -> list[str]:
    """RBAC fino fica nas RPCs; o agente expõe o catálogo completo do módulo."""
    _ = role
    return tool_names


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
    batch_id: str | None = None,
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
            "p_batch_id": batch_id,
        },
    )
    if isinstance(result, dict):
        if batch_id and not result.get("batch_id"):
            result["batch_id"] = batch_id
        if "payload_json" not in result:
            result["payload_json"] = payload_json
        return result
    return {
        "pending_action_id": result,
        "id": result,
        "status": "pending",
        "tool_name": tool_name,
        "action_summary": action_summary,
        "batch_id": batch_id,
        "payload_json": payload_json,
        "requires_approval": True,
    }


async def execute_pending_action(
    *,
    action: dict[str, Any],
    approver_token: str,
    approver_user_id: str,
) -> Any:
    """Executa a RPC = tool_name com payload p_* e JWT do aprovador."""
    _ = approver_user_id
    tool = action["tool_name"]
    payload = action.get("payload_json") or {}
    client = SupabaseUserClient(approver_token)

    try:
        result = await client.rpc(tool, payload)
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
