"""Gerenciador de sessão Live: RunConfig, idle, teto de duração."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from google.adk.agents.run_config import RunConfig, StreamingMode
from google.genai import types

from app.core.config import get_settings

logger = logging.getLogger(__name__)


def build_live_run_config(*, voice_name: str = "Aoede") -> RunConfig:
    # VAD no cliente (nível do mic no FE): activity_start / end_turn.
    # Isso evita o modelo “engolir” o turno enquanto o alto-falante toca.
    realtime = None
    try:
        realtime = types.RealtimeInputConfig(
            automatic_activity_detection=types.AutomaticActivityDetection(disabled=True),
            activity_handling=types.ActivityHandling.START_OF_ACTIVITY_INTERRUPTS,
        )
    except Exception:  # noqa: BLE001
        realtime = None
    return RunConfig(
        streaming_mode=StreamingMode.BIDI,
        response_modalities=[types.Modality.AUDIO],
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice_name)
            )
        ),
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        realtime_input_config=realtime,
    )


@dataclass
class LiveSessionGuard:
    """Watchdog de inatividade e duração máxima."""

    idle_seconds: int = 90
    max_seconds: int = 15 * 60
    last_activity: float = field(default_factory=time.monotonic)
    started_at: float = field(default_factory=time.monotonic)
    closed: bool = False

    @classmethod
    def from_settings(cls) -> LiveSessionGuard:
        s = get_settings()
        return cls(
            idle_seconds=max(30, int(s.live_idle_seconds or 90)),
            max_seconds=max(60, int(s.live_max_minutes or 15) * 60),
        )

    def touch(self) -> None:
        self.last_activity = time.monotonic()

    def should_close(self) -> str | None:
        now = time.monotonic()
        if now - self.started_at >= self.max_seconds:
            return "max_duration"
        if now - self.last_activity >= self.idle_seconds:
            return "idle_timeout"
        return None


async def watchdog_loop(
    guard: LiveSessionGuard,
    *,
    on_close: Any,
    interval: float = 5.0,
) -> None:
    """Chama on_close(reason) quando idle/máx. estouram."""
    try:
        while not guard.closed:
            reason = guard.should_close()
            if reason:
                logger.info("live session closing: %s", reason)
                await on_close(reason)
                return
            await asyncio.sleep(interval)
    except asyncio.CancelledError:
        return
