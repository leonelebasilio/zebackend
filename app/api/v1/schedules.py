"""Stubs Etapa 4 — contratos prontos, implementação pós E2E vendas."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.core.auth import UserContext, require_tenant

router = APIRouter()


class ScheduleIn(BaseModel):
    title: str
    domain: str = "vendas"
    cron: str | None = None
    run_at: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    require_approval: bool = True


@router.get("")
async def list_schedules(ctx: UserContext = Depends(require_tenant)) -> list[dict[str, Any]]:
    _ = ctx
    return []


@router.post("")
async def create_schedule(body: ScheduleIn, ctx: UserContext = Depends(require_tenant)) -> dict[str, Any]:
    return {
        "id": str(uuid4()),
        "tenant_id": ctx.tenant_id,
        "status": "stub",
        "message": "Agendamentos entram na Etapa 4",
        **body.model_dump(),
    }


@router.delete("/{schedule_id}")
async def delete_schedule(schedule_id: str, ctx: UserContext = Depends(require_tenant)) -> dict[str, Any]:
    _ = (schedule_id, ctx)
    raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED, "Etapa 4")


@router.get("/{schedule_id}/runs")
async def list_runs(schedule_id: str, ctx: UserContext = Depends(require_tenant)) -> list[dict[str, Any]]:
    _ = (schedule_id, ctx)
    return []
