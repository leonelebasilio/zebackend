"""Workaround ADK #8494: modelos Live (ex.: gemini-4-live) caem no path `media=` e ignoram o mic.

O ADK só trata `gemini-3.*-live` como protocolo novo (`audio=` em send_realtime_input).
Sem o patch, o cumprimento por texto funciona, mas o PCM do microfone é descartado.
"""

from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

_PATCHED = False


def _is_modern_live(model_string: str | None) -> bool:
    if not model_string:
        return False
    try:
        from google.adk.utils.model_name_utils import (
            extract_model_name,
            is_gemini_3_5_live_translate,
        )
    except Exception:  # noqa: BLE001
        name = (model_string or "").rsplit("/", 1)[-1].lower()
        return bool(
            re.search(r"gemini-([3-9]|\d{2,})\..*-live", name)
            or re.search(r"gemini-([4-9]|\d{2,})-live", name)
            or "native-audio" in name
        )

    if is_gemini_3_5_live_translate(model_string):
        return False
    name = extract_model_name(model_string).lower()
    if "native-audio" in name:
        return True
    if "-live" not in name:
        return False
    m = re.match(r"gemini-(\d+)(?:\.|$|-)", name)
    if not m:
        return False
    try:
        major = int(m.group(1))
    except ValueError:
        return False
    return major >= 3


def apply_adk_live_audio_protocol_patch() -> None:
    """Garante protocolo `audio=` para Live major≥3 e força send_realtime a usar audio=."""
    global _PATCHED
    if _PATCHED:
        return
    try:
        from google.adk.utils import model_name_utils
        from google.adk.models.gemini_llm_connection import GeminiLlmConnection
        from google.genai import types
    except Exception as exc:  # noqa: BLE001
        logger.warning("ADK live patch: import falhou (%s)", exc)
        return

    model_name_utils._is_gemini_3_x_live = _is_modern_live  # type: ignore[attr-defined]

    original = GeminiLlmConnection.send_realtime

    async def send_realtime_audio_first(self, input):  # type: ignore[no-untyped-def]
        """Sempre envia blobs de áudio via `audio=` (não `media=`)."""
        if isinstance(input, types.Blob):
            mime = (input.mime_type or "").lower()
            if mime.startswith("audio/"):
                logger.debug("live patch: send_realtime_input(audio=…) mime=%s", mime)
                await self._gemini_session.send_realtime_input(audio=input)
                return
            if mime.startswith("image/"):
                await self._gemini_session.send_realtime_input(video=input)
                return
            logger.warning("live patch: mime desconhecido %s", mime)
            return
        return await original(self, input)

    GeminiLlmConnection.send_realtime = send_realtime_audio_first  # type: ignore[method-assign]
    _PATCHED = True
    logger.info(
        "ADK live patch aplicado: _is_gemini_3_x_live + send_realtime(audio=) forçado"
    )
