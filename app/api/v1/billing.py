from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.agents.callbacks.billing import saldo_creditos_ativos
from app.core.auth import UserContext, require_tenant
from app.core.supabase_client import SupabaseUserClient

router = APIRouter()


class GrantCreditsIn(BaseModel):
    credits: int = Field(gt=0, le=1_000_000)
    expires_days: int = Field(default=30, ge=1, le=365)
    note: str | None = None


@router.get("/balance")
async def balance(ctx: UserContext = Depends(require_tenant)) -> dict[str, Any]:
    saldo = await saldo_creditos_ativos(ctx.access_token)
    return {"tenant_id": ctx.tenant_id, "credits": saldo}


@router.get("/models")
async def list_models(ctx: UserContext = Depends(require_tenant)) -> list[dict[str, Any]]:
    client = SupabaseUserClient(ctx.access_token)
    rows = await client.rpc("agent_listar_modelos")
    return rows if isinstance(rows, list) else []


@router.get("/usage")
async def usage(ctx: UserContext = Depends(require_tenant), limit: int = 50) -> list[dict[str, Any]]:
    client = SupabaseUserClient(ctx.access_token)
    rows = await client.rpc("agent_listar_uso", {"p_limite": min(limit, 200)})
    return rows if isinstance(rows, list) else []


@router.post("/grant")
async def grant_credits(body: GrantCreditsIn, ctx: UserContext = Depends(require_tenant)) -> dict[str, Any]:
    """Placeholder: grants reais vêm do checkout / service_role admin."""
    _ = body
    saldo = await saldo_creditos_ativos(ctx.access_token)
    return {
        "ok": False,
        "message": "Grant manual exige service_role; use seed SQL ou painel admin.",
        "credits": saldo,
    }
