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

from app.agents.callbacks.billing import before_model_callback, registrar_uso_modelo
from app.core.auth import UserContext, require_tenant
from app.core.config import get_settings

router = APIRouter()
logger = logging.getLogger(__name__)

BUCKET = "ze-chat-attachments"
MAX_AUDIO = 8_000_000
PROMPT_STT = (
    "Transcreva o áudio em português do Brasil. "
    "Devolva somente o texto falado, sem aspas nem comentários."
)


class TtsIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    voice: str = "Kore"


class LiveSessionIn(BaseModel):
    session_id: str | None = None
    domain: str = "vendas"


def _usage_tokens(resp: Any) -> tuple[int, int]:
    usage = getattr(resp, "usage_metadata", None)
    inp = int(getattr(usage, "prompt_token_count", None) or getattr(usage, "input_tokens", None) or 0)
    out = int(getattr(usage, "candidates_token_count", None) or getattr(usage, "output_tokens", None) or 0)
    return inp, out


async def _transcribe_gemini(content: bytes, mime: str, filename: str) -> tuple[str, str, int, int]:
    settings = get_settings()
    if not settings.gemini_configured:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "GEMINI_API_KEY ausente")

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=settings.gemini_api_key.strip())
    preferred = "gemini-3.5-transcribe"
    fallback = (settings.agente_modelo or "gemini-4-hydrogen").strip()

    def _run_one(model_code: str) -> tuple[str, int, int]:
        part = types.Part.from_bytes(data=content, mime_type=mime or "audio/webm")
        resp = client.models.generate_content(
            model=model_code,
            contents=[
                types.Content(
                    role="user",
                    parts=[
                        part,
                        types.Part.from_text(text=f"{PROMPT_STT} Arquivo: {filename}"),
                    ],
                )
            ],
            config=types.GenerateContentConfig(temperature=0.1),
        )
        text = (getattr(resp, "text", None) or "").strip()
        inp, out = _usage_tokens(resp)
        return text, inp, out

    def _run() -> tuple[str, str, int, int]:
        try:
            text, inp, out = _run_one(preferred)
            return text, preferred, inp, out
        except Exception as exc:  # noqa: BLE001
            logger.info("STT %s falhou (%s); tentando %s", preferred, exc, fallback)
            text, inp, out = _run_one(fallback)
            return text, fallback, inp, out

    try:
        text, used_model, inp, out = await asyncio.wait_for(asyncio.to_thread(_run), timeout=45)
    except Exception as exc:  # noqa: BLE001
        logger.exception("transcribe falhou: %s", exc)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Falha na transcrição: {exc}") from exc
    if not text:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Não foi possível entender o áudio")
    if inp <= 0:
        inp = max(len(content) // 320, 40)
    if out <= 0:
        out = max(len(text) // 4, 10)
    return text, used_model, inp, out


async def _tts_gemini(text: str, voice: str) -> tuple[bytes | None, str, int, int]:
    settings = get_settings()
    model = "gemini-2.5-flash-preview-tts"
    if not settings.gemini_configured:
        return None, model, 0, 0
    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=settings.gemini_api_key.strip())

        def _run() -> tuple[bytes | None, int, int]:
            try:
                resp = client.models.generate_content(
                    model=model,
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
                inp, out = _usage_tokens(resp)
                for cand in getattr(resp, "candidates", None) or []:
                    content = getattr(cand, "content", None)
                    for part in getattr(content, "parts", None) or []:
                        inline = getattr(part, "inline_data", None)
                        if inline and getattr(inline, "data", None):
                            data = inline.data
                            if isinstance(data, str):
                                return base64.b64decode(data), inp, out
                            return bytes(data), inp, out
            except Exception as exc:  # noqa: BLE001
                logger.info("TTS Gemini indisponível: %s", exc)
                return None, 0, 0
            return None, 0, 0

        audio, inp, out = await asyncio.wait_for(asyncio.to_thread(_run), timeout=40)
        if audio and inp <= 0:
            inp = max(len(text) // 4, 20)
        if audio and out <= 0:
            out = max(len(audio) // 320, 40)
        return audio, model, inp, out
    except Exception as exc:  # noqa: BLE001
        logger.info("TTS skip: %s", exc)
        return None, model, 0, 0


@router.post("/transcribe")
async def transcribe_audio(
    file: UploadFile = File(...),
    session_id: str | None = Form(None),
    ctx: UserContext = Depends(require_tenant),
) -> dict[str, Any]:
    await before_model_callback(ctx.access_token)
    content = await file.read()
    if len(content) > MAX_AUDIO:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Áudio > 8MB")
    mime = file.content_type or "audio/webm"
    filename = file.filename or "voz.webm"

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

    text, model_code, inp, out = await _transcribe_gemini(content, mime, filename)
    billing = None
    try:
        billing = await registrar_uso_modelo(
            access_token=ctx.access_token,
            session_id=session_id,
            model_code=model_code,
            input_tokens=inp,
            output_tokens=out,
            agent_domain="voice_stt",
            origem="voice_stt",
            empresa_ids=ctx.empresa_ids,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("billing voice_stt: %s", exc)

    return {
        "ok": True,
        "text": text,
        "path": path,
        "mime": mime,
        "model_code": model_code,
        "billing": billing,
    }


@router.post("/tts")
async def synthesize_tts(body: TtsIn, ctx: UserContext = Depends(require_tenant)) -> dict[str, Any]:
    settings = get_settings()
    if not settings.gemini_configured:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "TTS requer GEMINI_API_KEY")

    await before_model_callback(ctx.access_token)
    audio, model_code, inp, out = await _tts_gemini(body.text, body.voice)
    billing = None
    if audio:
        try:
            billing = await registrar_uso_modelo(
                access_token=ctx.access_token,
                session_id=None,
                model_code=model_code,
                input_tokens=inp,
                output_tokens=out,
                agent_domain="voice_tts",
                origem="voice_tts",
                empresa_ids=ctx.empresa_ids,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("billing voice_tts: %s", exc)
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
            "model_code": model_code,
            "billing": billing,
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
        "billing": None,
    }


@router.post("/live/session")
async def open_live_session(
    body: LiveSessionIn, ctx: UserContext = Depends(require_tenant)
) -> dict[str, Any]:
    """Metadados da sessão Live (o áudio sobe pelo WebSocket `/voice/live`)."""
    _ = (body, ctx)
    settings = get_settings()
    live_ready = settings.gemini_configured
    return {
        "ok": True,
        "status": "ready" if live_ready else "unavailable",
        "message": (
            "Conversa ao vivo via WebSocket (Gemini Live + ADK). "
            "PTT/texto continuam como fallback."
            if live_ready
            else "Configure GEMINI_API_KEY para habilitar a conversa ao vivo."
        ),
        "gemini_configured": settings.gemini_configured,
        "ws_path": "/api/v1/voice/live",
        "ws_url": None,
        "mode": "gemini_live_bidi" if live_ready else "push_to_talk",
        "audio": {
            "upstream_pcm_hz": 16000,
            "downstream_pcm_hz": 24000,
            "encoding": "pcm_s16le_mono",
        },
    }


@router.get("/status")
async def voice_status(ctx: UserContext = Depends(require_tenant)) -> dict[str, Any]:
    _ = ctx
    settings = get_settings()
    live_ready = settings.gemini_configured
    return {
        "tts": "ready_or_browser_fallback",
        "stt": "optional_legacy_transcribe",
        "live": "ready" if live_ready else "unavailable",
        "ws_path": "/api/v1/voice/live",
        "gemini_configured": settings.gemini_configured,
        "mode": "gemini_live_bidi" if live_ready else "push_to_talk",
    }
