from __future__ import annotations

from typing import Any

from fastapi import HTTPException, status

from app.core.config import get_settings
from app.core.supabase_client import SupabaseUserClient


async def saldo_creditos_ativos(access_token: str) -> int:
    client = SupabaseUserClient(access_token)
    saldo = await client.rpc("agent_saldo_creditos")
    return int(saldo or 0)


async def before_model_callback(access_token: str, estimated_credits: int | None = None) -> None:
    settings = get_settings()
    need = estimated_credits or settings.default_turn_credits
    saldo = await saldo_creditos_ativos(access_token)
    if saldo < need:
        raise HTTPException(
            status.HTTP_402_PAYMENT_REQUIRED,
            detail=f"Créditos insuficientes (saldo={saldo}, necessário={need})",
        )


async def after_model_callback(
    *,
    access_token: str,
    session_id: str | None,
    model_code: str,
    input_tokens: int,
    output_tokens: int,
    agent_domain: str = "vendas",
) -> dict[str, Any]:
    """Debita FIFO via RPC e grava ai_usage_ledger."""
    settings = get_settings()
    raw = max(
        settings.default_turn_credits,
        int((input_tokens + output_tokens) / 1000 * settings.credit_margin) or 1,
    )
    client = SupabaseUserClient(access_token)
    try:
        result = await client.rpc(
            "agent_debitar_creditos",
            {
                "p_credits": raw,
                "p_session_id": session_id,
                "p_agent_domain": agent_domain,
                "p_model_code": model_code,
                "p_input_tokens": input_tokens,
                "p_output_tokens": output_tokens,
                "p_margin": settings.credit_margin,
            },
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED, str(getattr(exc, "detail", exc))) from exc
    charged = result.get("credits_charged", raw) if isinstance(result, dict) else raw
    return {"credits_charged": charged, "input_tokens": input_tokens, "output_tokens": output_tokens}
