from __future__ import annotations

import math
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


def _num(value: Any, default: float = 0.0) -> float:
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _calc_credits(
    *,
    input_tokens: int,
    output_tokens: int,
    input_per_1k: float,
    output_per_1k: float,
    default_turn_credits: int,
) -> int:
    raw = math.ceil(
        (max(input_tokens, 0) / 1000.0) * max(input_per_1k, 0)
        + (max(output_tokens, 0) / 1000.0) * max(output_per_1k, 0)
    )
    return max(int(default_turn_credits), int(raw) or int(default_turn_credits))


async def registrar_uso_modelo(
    *,
    access_token: str,
    session_id: str | None,
    model_code: str,
    input_tokens: int,
    output_tokens: int,
    agent_domain: str = "chat",
    origem: str | None = None,
    empresa_ids: list[str] | None = None,
    empresa_nomes: str | None = None,
    extra_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Debita créditos pela fórmula do catálogo e grava snapshot no ledger.meta."""
    settings = get_settings()
    client = SupabaseUserClient(access_token)

    cfg: dict[str, Any] = {}
    model: dict[str, Any] = {}
    try:
        raw_cfg = await client.rpc("agent_obter_billing_config_ativa")
        if isinstance(raw_cfg, dict):
            cfg = raw_cfg
    except Exception:  # noqa: BLE001
        cfg = {}
    try:
        raw_model = await client.rpc("agent_obter_modelo", {"p_code": model_code})
        if isinstance(raw_model, dict):
            model = raw_model
    except Exception:  # noqa: BLE001
        model = {}

    cotacao = _num(cfg.get("cotacao_usd_brl"), 5.70)
    margem = _num(cfg.get("margem_multiplicador"), settings.credit_margin)
    valor_credito = _num(cfg.get("valor_credito_brl"), 0.01)
    default_turn = int(_num(cfg.get("default_turn_credits"), settings.default_turn_credits) or 1)

    input_per_1k = _num(model.get("input_per_1k"), 0.0)
    output_per_1k = _num(model.get("output_per_1k"), 0.0)
    usd_in = _num(model.get("custo_input_usd_1m"), 0.0)
    usd_out = _num(model.get("custo_output_usd_1m"), 0.0)

    # Fallback se catálogo ainda não tiver créditos/1k: deriva de USD + config
    if input_per_1k <= 0 and usd_in > 0 and valor_credito > 0:
        input_per_1k = math.ceil(((usd_in / 1000.0) * cotacao * margem) / valor_credito)
    if output_per_1k <= 0 and usd_out > 0 and valor_credito > 0:
        output_per_1k = math.ceil(((usd_out / 1000.0) * cotacao * margem) / valor_credito)

    # Último recurso: margem genérica sobre tokens totais
    if input_per_1k <= 0 and output_per_1k <= 0:
        credits = max(
            default_turn,
            int((input_tokens + output_tokens) / 1000 * margem) or default_turn,
        )
    else:
        credits = _calc_credits(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            input_per_1k=input_per_1k,
            output_per_1k=output_per_1k,
            default_turn_credits=default_turn,
        )

    preco_real_brl = (
        (max(input_tokens, 0) / 1_000_000.0) * usd_in
        + (max(output_tokens, 0) / 1_000_000.0) * usd_out
    ) * cotacao
    preco_consumidor_brl = credits * valor_credito

    origem_final = origem or agent_domain
    meta: dict[str, Any] = {
        "origem": origem_final,
        "cotacao_usd_brl": cotacao,
        "margem_multiplicador": margem,
        "valor_credito_brl": valor_credito,
        "custo_input_usd_1m": usd_in,
        "custo_output_usd_1m": usd_out,
        "input_per_1k": input_per_1k,
        "output_per_1k": output_per_1k,
        "preco_real_brl": round(preco_real_brl, 6),
        "preco_consumidor_brl": round(preco_consumidor_brl, 6),
        "empresa_ids": empresa_ids or [],
        "empresa_nomes": empresa_nomes or "",
    }
    if extra_meta:
        meta.update(extra_meta)

    try:
        result = await client.rpc(
            "agent_debitar_creditos",
            {
                "p_credits": credits,
                "p_session_id": session_id,
                "p_agent_domain": agent_domain,
                "p_model_code": model_code,
                "p_input_tokens": input_tokens,
                "p_output_tokens": output_tokens,
                "p_margin": margem,
                "p_meta": meta,
            },
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED, str(getattr(exc, "detail", exc))) from exc

    charged = result.get("credits_charged", credits) if isinstance(result, dict) else credits
    return {
        "credits_charged": charged,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "model_code": model_code,
        "origem": origem_final,
        "preco_real_brl": meta["preco_real_brl"],
        "meta": meta,
        "ledger": result if isinstance(result, dict) else None,
    }


async def after_model_callback(
    *,
    access_token: str,
    session_id: str | None,
    model_code: str,
    input_tokens: int,
    output_tokens: int,
    agent_domain: str = "chat",
    origem: str | None = None,
    empresa_ids: list[str] | None = None,
    empresa_nomes: str | None = None,
    extra_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return await registrar_uso_modelo(
        access_token=access_token,
        session_id=session_id,
        model_code=model_code,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        agent_domain=agent_domain,
        origem=origem,
        empresa_ids=empresa_ids,
        empresa_nomes=empresa_nomes,
        extra_meta=extra_meta,
    )
