"""Bilhetagem incremental de sessões Live (channel=voice_live)."""

from __future__ import annotations

import logging
from typing import Any

from app.agents.callbacks.billing import registrar_uso_modelo, saldo_creditos_ativos
from app.core.config import get_settings

logger = logging.getLogger(__name__)


def _usage_tokens(usage: Any) -> tuple[int, int]:
    if usage is None:
        return 0, 0
    if isinstance(usage, dict):
        inp = int(
            usage.get("prompt_token_count")
            or usage.get("input_tokens")
            or usage.get("promptTokenCount")
            or 0
        )
        out = int(
            usage.get("candidates_token_count")
            or usage.get("output_tokens")
            or usage.get("candidatesTokenCount")
            or usage.get("response_token_count")
            or 0
        )
        return inp, out
    inp = int(
        getattr(usage, "prompt_token_count", None)
        or getattr(usage, "input_token_count", None)
        or getattr(usage, "promptTokenCount", None)
        or 0
    )
    out = int(
        getattr(usage, "candidates_token_count", None)
        or getattr(usage, "response_token_count", None)
        or getattr(usage, "output_token_count", None)
        or getattr(usage, "candidatesTokenCount", None)
        or 0
    )
    return inp, out


async def check_tenant_credits(access_token: str, min_credits: int | None = None) -> bool:
    settings = get_settings()
    need = min_credits if min_credits is not None else settings.live_min_credits
    try:
        saldo = await saldo_creditos_ativos(access_token)
    except Exception as exc:  # noqa: BLE001
        logger.warning("saldo live: %s", exc)
        return False
    return saldo >= need


async def record_live_usage(
    *,
    access_token: str,
    session_id: str | None,
    model_id: str,
    usage: Any,
    empresa_ids: list[str] | None = None,
    agent_domain: str = "vendas",
) -> bool:
    """Debita pelo usage_metadata do ADK. Retorna False se saldo acabou / débito falhou."""
    inp, out = _usage_tokens(usage)
    if inp <= 0 and out <= 0:
        # Alguns eventos Live reportam só áudio; cobra turno mínimo
        settings = get_settings()
        out = max(settings.default_turn_credits, 1)
        inp = 0
    try:
        await registrar_uso_modelo(
            access_token=access_token,
            session_id=session_id,
            model_code=model_id,
            input_tokens=inp,
            output_tokens=out,
            agent_domain=agent_domain,
            origem="voice_live",
            empresa_ids=empresa_ids,
            extra_meta={"channel": "voice_live"},
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("record_live_usage falhou: %s", exc)
        return False
    return await check_tenant_credits(access_token, min_credits=1)
