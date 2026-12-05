"""Etapa 6 — Voz: transcrição (STT), TTS e modo conversa natural."""

from __future__ import annotations

import asyncio
import base64
import logging
from typing import Any
from uuid import uuid4

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel, Field

from app.core.auth import UserContext, require_tenant
from app.core.config import get_settings

router = APIRouter()
logger = logging.getLogger(__name__)

BUCKET = "ze-chat-attachments"
MAX_AUDIO = 8_000_000


class TtsIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    voice: str = "Kore"


class LiveSessionIn(BaseModel):
    session_id: str | None = None
    domain: str = "vendas"


async def _transcribe_gemini(content: bytes, mime: str, filename: str) -> str:
    settings = get_settings()
    if not settings.gemini_configured:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "GEMINI_API_KEY ausente")

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=settings.gemini_api_key.strip())
    # Modelos com áudio: flash lite / hydrogen costumam aceitar inline audio
    model = (settings.agente_modelo or "gemini-4-hydrogen").strip()

    def _run() -> str:
        part = types.Part.from_bytes(data=content, mime_type=mime or "audio/webm")
        resp = client.models.generate_content(
            model=model,
            contents=[
                types.Content(
                    role="user",
                    parts=[
                        part,
                        types.Part.from_text(
                            text=(
                                "Transcreva o áudio em português do Brasil. "
                                "Devolva somente o texto falado, sem aspas nem comentários. "
                                f"Arquivo: {filename}"
                            )
                        ),
                    ],
                )
            ],
            config=types.GenerateContentConfig(temperature=0.1),
        )
        return (getattr(resp, "text", None) or "").strip()

    try:
        text = await asyncio.wait_for(asyncio.to_thread(_run), timeout=45)
    except Exception as exc:  # noqa: BLE001
        logger.exception("transcribe falhou: %s", exc)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Falha na transcrição: {exc}") from exc
    if not text:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Não foi possível entender o áudio")
    return text


async def _tts_gemini(text: str, voice: str) -> bytes | None:
    """Tenta Gemini TTS; retorna bytes de áudio ou None se indisponível."""
    settings = get_settings()
    if not settings.gemini_configured:
        return None
    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=settings.gemini_api_key.strip())

        def _run() -> bytes | None:
            # API TTS (quando o modelo existir no projeto)
            try:
                resp = client.models.generate_content(
                    model="gemini-2.5-flash-preview-tts",
                    contents=text,
                    config=types.GenerateContentConfig(
                        response_modalities=["AUDIO"],
                        speech_config=types.SpeechConfig(
                            voice_config=types.VoiceConfig(
                                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice or "Kore")
                            )
                        ),
                    ),
                )
                for cand in getattr(resp, "candidates", None) or []:
                    content = getattr(cand, "content", None)
                    for part in getattr(content, "parts", None) or []:
                        inline = getattr(part, "inline_data", None)
                        if inline and getattr(inline, "data", None):
                            data = inline.data
                            if isinstance(data, str):
                                return base64.b64decode(data)
                            return bytes(data)
            except Exception as exc:  # noqa: BLE001
                logger.info("TTS Gemini indisponível: %s", exc)
                return None
            return None

        return await asyncio.wait_for(asyncio.to_thread(_run), timeout=40)
    except Exception as exc:  # noqa: BLE001
        logger.info("TTS skip: %s", exc)
        return None


@router.post("/transcribe")
async def transcribe_audio(
    file: UploadFile = File(...),
    session_id: str | None = Form(None),
    ctx: UserContext = Depends(require_tenant),
) -> dict[str, Any]:
    content = await file.read()
    if len(content) > MAX_AUDIO:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Áudio > 8MB")
    mime = file.content_type or "audio/webm"
    filename = file.filename or "voz.webm"

    # Guarda no Storage (opcional, melhor rastreio)
    path = None
    settings = get_settings()
    if (settings.supabase_service_role_key or "").strip():
        path = f"{ctx.tenant_id}/{session_id or 'voz'}/{uuid4()}/{filename}"
        url = f"{settings.supabase_url.rstrip('/')}/storage/v1/object/{BUCKET}/{path}"
        try:
            async with httpx.AsyncClient(timeout=60) as http:
                await http.post(
                    url,
                    headers={
                        "Authorization": f"Bearer {settings.supabase_service_role_key}",
                        "apikey": settings.supabase_service_role_key,
                        "Content-Type": mime,
                        "x-upsert": "true",
                    },
                    content=content,
                )
        except Exception:  # noqa: BLE001
            path = None

    text = await _transcribe_gemini(content, mime, filename)
    return {"ok": True, "text": text, "path": path, "mime": mime}


@router.post("/tts")
async def synthesize_tts(body: TtsIn, ctx: UserContext = Depends(require_tenant)) -> dict[str, Any]:
    _ = ctx
    settings = get_settings()
    if not settings.gemini_configured:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "TTS requer GEMINI_API_KEY")

    audio = await _tts_gemini(body.text, body.voice)
    if audio:
        # Salva temporário no storage se possível; senão data URL
        b64 = base64.b64encode(audio).decode("ascii")
        return {
            "ok": True,
            "status": "ready",
            "mime": "audio/wav",
            "audio_base64": b64,
            "audio_url": None,
            "text": body.text,
            "voice": body.voice,
            "fallback_browser_tts": False,
        }

    return {
        "ok": True,
        "status": "browser_fallback",
        "message": "Use a síntese de voz do navegador (SpeechSynthesis) para ler a resposta.",
        "text": body.text,
        "voice": body.voice,
        "audio_url": None,
        "audio_base64": None,
        "fallback_browser_tts": True,
    }


@router.post("/live/session")
async def open_live_session(
    body: LiveSessionIn, ctx: UserContext = Depends(require_tenant)
) -> dict[str, Any]:
    """Modo conversa por voz: push-to-talk no FE + STT/TTS neste backend."""
    _ = body
    settings = get_settings()
    return {
        "ok": True,
        "status": "push_to_talk",
        "message": (
            "Push-to-talk: grave o áudio e envie direto ao modelo no chat "
            "(sem STT prévio); a resposta pode ser lida em voz alta."
        ),
        "gemini_configured": settings.gemini_configured,
        "ws_url": None,
        "mode": "audio_to_model",
    }


@router.get("/status")
async def voice_status(ctx: UserContext = Depends(require_tenant)) -> dict[str, Any]:
    _ = ctx
    settings = get_settings()
    return {
        "tts": "ready_or_browser_fallback",
        "stt": "optional_legacy_transcribe",
        "live": "audio_to_model",
        "gemini_configured": settings.gemini_configured,
    }
