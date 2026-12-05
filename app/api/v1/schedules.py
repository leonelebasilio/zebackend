"""Etapa 4 — Agendamentos: CRUD JWT + disparo due via service_role."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.agents.domains.vendas.tools import _to_rpc_payload
from app.core.auth import UserContext, require_tenant
from app.core.scheduler import process_due_schedules
from app.core.supabase_client import SupabaseUserClient

router = APIRouter()

ALLOWED_TOOLS = {
    "abrir_pedido",
    "adicionar_item_pedido",
    "aplicar_desconto",
    "concluir_pedido",
    "cancelar_pedido",
    "salvar_item_catalogo",
    "registrar_pagamento",
    "salvar_cliente",
}


class ScheduleIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    domain: str = "vendas"
    cron: str | None = None
    run_at: str | None = None
    tool_name: str
    args: dict[str, Any] = Field(default_factory=dict)
    summary: str | None = None
    require_approval: bool = True


@router.get("")
async def list_schedules(ctx: UserContext = Depends(require_tenant)) -> list[dict[str, Any]]:
    client = SupabaseUserClient(ctx.access_token)
    rows = await client.rpc("agent_listar_schedules", {})
    return rows if isinstance(rows, list) else []


@router.post("")
async def create_schedule(body: ScheduleIn, ctx: UserContext = Depends(require_tenant)) -> dict[str, Any]:
    if body.tool_name not in ALLOWED_TOOLS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"tool_name inválida: {body.tool_name}")
    if not body.run_at and not (body.cron or "").strip():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Informe run_at ou cron")

    rpc_args = _to_rpc_payload(body.tool_name, body.args)
    summary = body.summary or f"Agendamento: {body.title} ({body.tool_name})"
    payload = {
        "tool_name": body.tool_name,
        "summary": summary,
        "rpc": rpc_args,
        "args": body.args,
    }
    client = SupabaseUserClient(ctx.access_token)
    row = await client.rpc(
        "agent_criar_schedule",
        {
            "p_title": body.title,
            "p_domain": body.domain,
            "p_cron": body.cron,
            "p_run_at": body.run_at,
            "p_payload": payload,
            "p_require_approval": body.require_approval,
        },
    )
    if isinstance(row, dict):
        return row
    return {"ok": True, "raw": row}


@router.delete("/{schedule_id}")
async def delete_schedule(schedule_id: str, ctx: UserContext = Depends(require_tenant)) -> dict[str, Any]:
    client = SupabaseUserClient(ctx.access_token)
    row = await client.rpc("agent_excluir_schedule", {"p_id": schedule_id})
    return row if isinstance(row, dict) else {"ok": True, "id": schedule_id}


@router.get("/{schedule_id}/runs")
async def list_runs(schedule_id: str, ctx: UserContext = Depends(require_tenant)) -> list[dict[str, Any]]:
    client = SupabaseUserClient(ctx.access_token)
    rows = await client.rpc("agent_listar_schedule_runs", {"p_schedule_id": schedule_id})
    return rows if isinstance(rows, list) else []


@router.post("/process-due")
async def trigger_process_due(ctx: UserContext = Depends(require_tenant)) -> dict[str, Any]:
    """Disparo manual do worker (útil em local). Usa service_role no backend."""
    _ = ctx
    return await process_due_schedules()
