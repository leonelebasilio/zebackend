"""Resolve o código do modelo Live sem hardcode no runtime."""

from __future__ import annotations

import logging
from typing import Any

from app.core.config import get_settings
from app.core.supabase_client import SupabaseUserClient

logger = logging.getLogger(__name__)

# Preferência: Live 3.x (protocolo ADK estável) → 4-live (com patch) → native-audio.
_FALLBACK_LIVE = "gemini-3.1-flash-live-preview"
_PREFER_ORDER = (
    "gemini-3.1-flash-live-preview",
    "gemini-3.8-live",
    "gemini-3.",
    "gemini-4-live",
    "gemini-2.5-flash-native-audio",
)


async def resolve_live_model_code(access_token: str | None = None) -> str:
    settings = get_settings()
    env_code = (settings.gemini_live_model or "").strip()
    if env_code:
        return env_code

    if access_token:
        client = SupabaseUserClient(access_token)
        try:
            rows = await client.rpc("agent_listar_modelos")
            if isinstance(rows, list):
                live_rows = [
                    r
                    for r in rows
                    if isinstance(r, dict)
                    and str(r.get("modality") or r.get("modalidade") or "").lower()
                    in {"live", "audio_live", "realtime"}
                    and r.get("ativo", True) is not False
                    and "transcribe" not in str(r.get("code") or "").lower()
                    and "translate" not in str(r.get("code") or "").lower()
                ]
                locked = [r for r in live_rows if r.get("is_user_selectable") is False]
                pool = locked or live_rows
                for prefer in _PREFER_ORDER:
                    for r in pool:
                        code = str(r.get("code") or "")
                        if prefer in code:
                            return code
                if pool:
                    return str(pool[0].get("code") or _FALLBACK_LIVE)
        except Exception as exc:  # noqa: BLE001
            logger.warning("resolve_live_model via catálogo: %s", exc)

        for code in ("gemini-3.1-flash-live-preview", "gemini-4-live"):
            try:
                raw = await client.rpc("agent_obter_modelo", {"p_code": code})
                if isinstance(raw, dict) and raw.get("code"):
                    return str(raw["code"])
            except Exception:  # noqa: BLE001
                continue

    return _FALLBACK_LIVE


def live_model_display(meta: dict[str, Any] | None = None) -> str:
    if meta and meta.get("display_name"):
        return str(meta["display_name"])
    return "Gemini Live"
