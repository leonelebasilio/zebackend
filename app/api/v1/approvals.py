from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.agents.callbacks.security import execute_pending_action
from app.core.auth import UserContext, require_tenant
from app.core.supabase_client import SupabaseUserClient

router = APIRouter()

StatusFilter = Literal["pending", "approved", "rejected", "executed", "expired", "all"]


class ApprovalDecision(BaseModel):
    note: str | None = Field(default=None, max_length=500)


@router.get("")
async def list_approvals(
    status_filter: StatusFilter = Query("pending", alias="status"),
    domain: str | None = None,
    ctx: UserContext = Depends(require_tenant),
) -> list[dict[str, Any]]:
    client = SupabaseUserClient(ctx.access_token)
    rows = await client.rpc(
        "listar_pending_actions",
        {"p_status": status_filter, "p_domain": domain},
    )
    return rows if isinstance(rows, list) else []


@router.get("/{action_id}")
async def get_approval(action_id: str, ctx: UserContext = Depends(require_tenant)) -> dict[str, Any]:
    client = SupabaseUserClient(ctx.access_token)
    row = await client.rpc("agent_obter_pending_action", {"p_id": action_id})
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ação não encontrada")
    return row if isinstance(row, dict) else {"id": action_id, "raw": row}


@router.post("/{action_id}/approve")
async def approve_action(
    action_id: str,
    body: ApprovalDecision | None = None,
    ctx: UserContext = Depends(require_tenant),
) -> dict[str, Any]:
    client = SupabaseUserClient(ctx.access_token)
    action = await client.rpc("agent_obter_pending_action", {"p_id": action_id})
    if not isinstance(action, dict):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ação não encontrada")
    if action.get("status") != "pending":
        raise HTTPException(status.HTTP_409_CONFLICT, f"Status atual: {action.get('status')}")

    await client.rpc(
        "agent_decidir_pending_action",
        {
            "p_id": action_id,
            "p_status": "approved",
            "p_note": (body.note if body else None),
            "p_result": None,
        },
    )
    action["status"] = "approved"
    result = await execute_pending_action(
        action=action,
        approver_token=ctx.access_token,
        approver_user_id=ctx.user_id,
    )
    return {"ok": True, "action_id": action_id, "status": "executed", "result": result}


@router.post("/{action_id}/reject")
async def reject_action(
    action_id: str,
    body: ApprovalDecision | None = None,
    ctx: UserContext = Depends(require_tenant),
) -> dict[str, Any]:
    client = SupabaseUserClient(ctx.access_token)
    action = await client.rpc("agent_obter_pending_action", {"p_id": action_id})
    if not isinstance(action, dict):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ação não encontrada")
    if action.get("status") != "pending":
        raise HTTPException(status.HTTP_409_CONFLICT, f"Status atual: {action.get('status')}")

    await client.rpc(
        "agent_decidir_pending_action",
        {
            "p_id": action_id,
            "p_status": "rejected",
            "p_note": (body.note if body else None),
            "p_result": None,
        },
    )
    return {"ok": True, "action_id": action_id, "status": "rejected"}
