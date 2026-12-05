from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.agents.callbacks.billing import saldo_creditos_ativos
from app.core.auth import UserContext, require_super_admin, require_tenant
from app.core.supabase_client import SupabaseUserClient

router = APIRouter()


class GrantCreditsIn(BaseModel):
    conta_id: str
    credits: int = Field(gt=0, le=1_000_000)
    expires_days: int = Field(default=30, ge=1, le=365)
    note: str | None = None


class RevokeCreditsIn(BaseModel):
    conta_id: str
    credits: int = Field(gt=0, le=1_000_000)
    note: str | None = None


class BillingConfigIn(BaseModel):
    cotacao_usd_brl: float = Field(gt=0)
    margem_multiplicador: float = Field(gt=0)
    valor_credito_brl: float = Field(gt=0)
    default_turn_credits: int = Field(default=1, ge=1)


class SuperAdminUserIn(BaseModel):
    user_id: str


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


@router.get("/admin/resumo")
async def admin_resumo(
    ctx: UserContext = Depends(require_super_admin),
    de: str | None = None,
    ate: str | None = None,
) -> dict[str, Any]:
    client = SupabaseUserClient(ctx.access_token)
    data = await client.rpc("super_resumo_uso", {"p_de": de, "p_ate": ate})
    return data if isinstance(data, dict) else {}


@router.get("/admin/config")
async def admin_get_config(ctx: UserContext = Depends(require_super_admin)) -> dict[str, Any]:
    client = SupabaseUserClient(ctx.access_token)
    data = await client.rpc("super_obter_billing_config")
    return data if isinstance(data, dict) else {}


@router.put("/admin/config")
async def admin_save_config(
    body: BillingConfigIn, ctx: UserContext = Depends(require_super_admin)
) -> dict[str, Any]:
    client = SupabaseUserClient(ctx.access_token)
    data = await client.rpc(
        "super_salvar_billing_config",
        {
            "p_cotacao_usd_brl": body.cotacao_usd_brl,
            "p_margem_multiplicador": body.margem_multiplicador,
            "p_valor_credito_brl": body.valor_credito_brl,
            "p_default_turn_credits": body.default_turn_credits,
        },
    )
    return data if isinstance(data, dict) else {}


@router.get("/admin/contas")
async def admin_list_contas(
    ctx: UserContext = Depends(require_super_admin),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> list[dict[str, Any]]:
    client = SupabaseUserClient(ctx.access_token)
    rows = await client.rpc(
        "super_listar_contas_creditos",
        {"p_limite": limit, "p_offset": offset},
    )
    return rows if isinstance(rows, list) else []


@router.get("/admin/modelos")
async def admin_list_modelos(
    ctx: UserContext = Depends(require_super_admin),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> list[dict[str, Any]]:
    client = SupabaseUserClient(ctx.access_token)
    rows = await client.rpc(
        "super_listar_modelos",
        {"p_limite": limit, "p_offset": offset},
    )
    return rows if isinstance(rows, list) else []


@router.get("/admin/historico-creditos")
async def admin_historico_creditos(
    ctx: UserContext = Depends(require_super_admin),
    limit: int = Query(20, ge=1, le=200),
    offset: int = Query(0, ge=0),
    de: str | None = None,
    ate: str | None = None,
) -> list[dict[str, Any]]:
    client = SupabaseUserClient(ctx.access_token)
    rows = await client.rpc(
        "super_listar_historico_creditos",
        {"p_limite": limit, "p_offset": offset, "p_de": de, "p_ate": ate},
    )
    return rows if isinstance(rows, list) else []


@router.get("/admin/uso")
async def admin_list_uso(
    ctx: UserContext = Depends(require_super_admin),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    conta_id: str | None = None,
    model_code: str | None = None,
    origem: str | None = None,
    de: str | None = None,
    ate: str | None = None,
) -> list[dict[str, Any]]:
    client = SupabaseUserClient(ctx.access_token)
    args: dict[str, Any] = {
        "p_limite": limit,
        "p_offset": offset,
        "p_de": de,
        "p_ate": ate,
    }
    if conta_id:
        args["p_conta_id"] = conta_id
    if model_code:
        args["p_model_code"] = model_code
    if origem:
        args["p_origem"] = origem
    rows = await client.rpc("super_listar_uso", args)
    return rows if isinstance(rows, list) else []


@router.post("/admin/grant")
async def admin_grant(body: GrantCreditsIn, ctx: UserContext = Depends(require_super_admin)) -> dict[str, Any]:
    client = SupabaseUserClient(ctx.access_token)
    data = await client.rpc(
        "super_adicionar_creditos",
        {
            "p_conta_id": body.conta_id,
            "p_credits": body.credits,
            "p_expires_days": body.expires_days,
            "p_note": body.note,
        },
    )
    return data if isinstance(data, dict) else {"ok": True}


@router.post("/admin/revoke")
async def admin_revoke(body: RevokeCreditsIn, ctx: UserContext = Depends(require_super_admin)) -> dict[str, Any]:
    client = SupabaseUserClient(ctx.access_token)
    data = await client.rpc(
        "super_retirar_creditos",
        {
            "p_conta_id": body.conta_id,
            "p_credits": body.credits,
            "p_note": body.note,
        },
    )
    return data if isinstance(data, dict) else {"ok": True}


@router.get("/admin/equipe")
async def admin_list_equipe(
    ctx: UserContext = Depends(require_super_admin),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> list[dict[str, Any]]:
    client = SupabaseUserClient(ctx.access_token)
    rows = await client.rpc(
        "super_listar_admins",
        {"p_limite": limit, "p_offset": offset},
    )
    return rows if isinstance(rows, list) else []


@router.post("/admin/equipe")
async def admin_add_equipe(
    body: SuperAdminUserIn, ctx: UserContext = Depends(require_super_admin)
) -> dict[str, Any]:
    client = SupabaseUserClient(ctx.access_token)
    data = await client.rpc("super_adicionar_admin", {"p_user_id": body.user_id})
    return data if isinstance(data, dict) else {"ok": True}


@router.delete("/admin/equipe/{user_id}")
async def admin_remove_equipe(
    user_id: str, ctx: UserContext = Depends(require_super_admin)
) -> dict[str, Any]:
    client = SupabaseUserClient(ctx.access_token)
    data = await client.rpc("super_remover_admin", {"p_user_id": user_id})
    return data if isinstance(data, dict) else {"ok": True}


@router.post("/grant")
async def grant_credits(body: GrantCreditsIn, ctx: UserContext = Depends(require_super_admin)) -> dict[str, Any]:
    """Compat: grant real via Super Admin."""
    return await admin_grant(body, ctx)
