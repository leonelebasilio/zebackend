"""Etapa 6 — Voz (TTS / Live stubs ativos com contrato)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.core.auth import UserContext, require_tenant
from app.core.config import get_settings

router = APIRouter()


class TtsIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    voice: str = "pt-BR-Standard"


class LiveSessionIn(BaseModel):
    session_id: str | None = None
    domain: str = "vendas"


@router.post("/tts")
async def synthesize_tts(body: TtsIn, ctx: UserContext = Depends(require_tenant)) -> dict[str, Any]:
    """TTS: contrato pronto. Com Gemini Live/TTS configurado no futuro, gera áudio."""
    _ = ctx
    settings = get_settings()
    if not settings.gemini_configured:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "TTS requer GEMINI_API_KEY. Contrato ativo; síntese completa na evolução Live.",
        )
    return {
        "ok": True,
        "status": "accepted_stub",
        "message": (
            "Pedido de TTS registrado. A geração de áudio (Gemini TTS/Live) entra "
            "na próxima iteração de voz; o texto abaixo pode ser lido pelo player do FE."
        ),
        "text": body.text,
        "voice": body.voice,
        "audio_url": None,
    }


@router.post("/live/session")
async def open_live_session(
    body: LiveSessionIn, ctx: UserContext = Depends(require_tenant)
) -> dict[str, Any]:
    _ = (body, ctx)
    return {
        "ok": True,
        "status": "stub",
        "message": "Gemini Live: sessão de voz em tempo real — contrato Etapa 6.",
        "ws_url": None,
    }


@router.get("/status")
async def voice_status(ctx: UserContext = Depends(require_tenant)) -> dict[str, Any]:
    _ = ctx
    settings = get_settings()
    return {
        "tts": "contract_ready",
        "live": "stub",
        "gemini_configured": settings.gemini_configured,
    }
