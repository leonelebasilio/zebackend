from __future__ import annotations

from typing import Any

from app.agents.callbacks.security import create_pending_action, hitl_tool_names
from app.agents.domains.financeiro.catalog import build_payload, by_name, tool_defs
from app.agents.domains.vendas.schemas import ToolResult
from app.core.supabase_client import SupabaseUserClient

FINANCEIRO_TOOL_DEFS = tool_defs()


async def run_financeiro_tool(
    *,
    tool_name: str,
    args: dict[str, Any],
    access_token: str,
    empresa_ids: list[str],
    tenant_id: str | None = None,
    user_id: str | None = None,
    session_id: str | None = None,
) -> ToolResult:
    client = SupabaseUserClient(access_token)
    meta = by_name(tool_name)
    if not meta:
        return ToolResult(ok=False, message=f"Tool financeira desconhecida: {tool_name}")

    if not args.get("empresa_ids"):
        args["empresa_ids"] = empresa_ids
    if not args.get("empresa_id") and len(empresa_ids) == 1:
        args["empresa_id"] = empresa_ids[0]

    payload = build_payload(tool_name, args)

    if meta["kind"] == "hitl" or tool_name in hitl_tool_names():
        summary = f"Financeiro: {tool_name}"
        pending = await create_pending_action(
            tenant_id=tenant_id or "",
            user_id=user_id or "",
            access_token=access_token,
            agent_domain="financeiro",
            tool_name=tool_name,
            action_summary=summary,
            payload_json=payload,
            session_id=session_id,
        )
        return ToolResult(ok=True, pending_action=pending, message=f"Ação pendente de aprovação: {summary}")

    try:
        data = await client.rpc(tool_name, payload)
        return ToolResult(ok=True, data=data)
    except Exception as exc:  # noqa: BLE001
        return ToolResult(ok=False, message=str(getattr(exc, "detail", exc)))
