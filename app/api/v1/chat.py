from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.agents.ze_orchestrator import stream_chat_turn
from app.api.v1.knowledge import index_attachment_into_rag
from app.core.auth import UserContext, require_tenant
from app.core.config import get_settings
from app.core.supabase_client import SupabaseUserClient

router = APIRouter()
logger = logging.getLogger(__name__)

MAX_AUDIO_B64 = 12_000_000

_SAVE_RAG_RE = re.compile(
    r"\b(base\s+de\s+conhecimento|rag|guard[ae]\w*\s+na\s+base|salv[ae]\w*\s+na\s+base|index[ae]\w*)\b",
    re.I,
)


class AttachmentRefIn(BaseModel):
    path: str = Field(min_length=3, max_length=500)
    filename: str | None = None
    mime: str | None = None
    excerpt: str | None = None
    save_to_rag: bool = False


class ChatStreamIn(BaseModel):
    message: str = Field(default="", max_length=8000)
    session_id: str | None = None
    domain: str = "vendas"
    empresa_ids: list[str] | None = None
    audio_base64: str | None = None
    audio_mime: str | None = None
    attachments: list[AttachmentRefIn] | None = None


class SessionCreateIn(BaseModel):
    domain: str = "vendas"
    title: str | None = None


class SessionRenameIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)


class SessionOut(BaseModel):
    session_id: str
    title: str | None = None
    domain: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


async def _ensure_session(client: SupabaseUserClient, session_id: str | None, domain: str) -> dict[str, Any]:
    if session_id:
        try:
            row = await client.rpc("agent_obter_sessao", {"p_id": session_id})
            if isinstance(row, dict) and row.get("id"):
                return row
        except Exception:  # noqa: BLE001
            logger.info("sessão %s inválida — criando nova", session_id)
    row = await client.rpc(
        "agent_criar_sessao",
        {"p_domain": domain or "vendas", "p_title": None},
    )
    if isinstance(row, dict) and row.get("id"):
        return row
    return {"id": str(uuid4()), "domain": domain}


async def _salvar_msg(
    client: SupabaseUserClient,
    session_id: str,
    role: str,
    content: str,
    meta: dict[str, Any] | None = None,
) -> None:
    try:
        await client.rpc(
            "agent_salvar_mensagem",
            {
                "p_session_id": session_id,
                "p_role": role,
                "p_content": content,
                "p_meta": meta or {},
            },
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("falha ao salvar mensagem: %s", exc)


def _heuristic_title(messages: list[dict[str, Any]]) -> str:
    for m in messages:
        if m.get("role") == "user":
            raw = str(m.get("content") or "").strip()
            if not raw or raw.startswith("("):
                continue
            clean = re.sub(r"\s+", " ", raw)
            clean = re.sub(r"[?!.:;]+$", "", clean).strip()
            words = clean.split(" ")
            short = " ".join(words[:7]).strip()
            if len(short) > 56:
                short = short[:56].rstrip()
            if short:
                return short[0].upper() + short[1:]
    return "Nova conversa"


async def _suggest_title_text(messages: list[dict[str, Any]]) -> str:
    fallback = _heuristic_title(messages)
    settings = get_settings()
    if not settings.gemini_configured or not messages:
        return fallback
    snippet = "\n".join(
        f"{m.get('role')}: {str(m.get('content') or '')[:240]}"
        for m in messages[:6]
        if m.get("role") in {"user", "assistant"} and str(m.get("content") or "").strip()
    )
    if not snippet:
        return fallback
    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=settings.gemini_api_key.strip())

        def _run():
            return client.models.generate_content(
                model=settings.agente_modelo or "gemini-4-hydrogen",
                contents=(
                    "Crie um título curto e claro em português do Brasil (3 a 6 palavras, sem aspas, "
                    "sem ponto final, sem emoji) que resuma o assunto principal desta conversa de vendas:\n\n"
                    f"{snippet}"
                ),
                config=types.GenerateContentConfig(temperature=0.2, max_output_tokens=40),
            )

        resp = await asyncio.wait_for(asyncio.to_thread(_run), timeout=12)
        raw = (getattr(resp, "text", None) or "").strip()
        raw = raw.splitlines()[0].strip().strip('"\'“”`*.# ')
        if 3 <= len(raw) <= 72:
            return raw
    except Exception as exc:  # noqa: BLE001
        logger.debug("suggest-title fallback: %s", exc)
    return fallback


@router.post("/sessions", response_model=SessionOut)
async def create_session(
    body: SessionCreateIn | None = None,
    ctx: UserContext = Depends(require_tenant),
) -> SessionOut:
    client = SupabaseUserClient(ctx.access_token)
    domain = (body.domain if body else "vendas") or "vendas"
    title = body.title if body else None
    row = await client.rpc("agent_criar_sessao", {"p_domain": domain, "p_title": title})
    if not isinstance(row, dict) or not row.get("id"):
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Não foi possível criar a sessão")
    return SessionOut(
        session_id=str(row["id"]),
        title=row.get("title"),
        domain=row.get("domain"),
        created_at=str(row.get("created_at") or "") or None,
        updated_at=str(row.get("updated_at") or "") or None,
    )


@router.get("/sessions")
async def list_sessions(
    limit: int = Query(40, ge=1, le=100),
    ctx: UserContext = Depends(require_tenant),
) -> list[dict[str, Any]]:
    client = SupabaseUserClient(ctx.access_token)
    rows = await client.rpc("agent_listar_sessoes", {"p_limite": limit})
    return rows if isinstance(rows, list) else []


@router.patch("/sessions/{session_id}", response_model=SessionOut)
async def rename_session(
    session_id: str,
    body: SessionRenameIn,
    ctx: UserContext = Depends(require_tenant),
) -> SessionOut:
    title = body.title.strip()
    if not title:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Informe o título da conversa.")
    client = SupabaseUserClient(ctx.access_token)
    row = await client.rpc("agent_renomear_sessao", {"p_id": session_id, "p_title": title})
    if not isinstance(row, dict) or not row.get("id"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Sessão não encontrada.")
    return SessionOut(
        session_id=str(row["id"]),
        title=row.get("title"),
        domain=row.get("domain"),
        created_at=str(row.get("created_at") or "") or None,
        updated_at=str(row.get("updated_at") or "") or None,
    )


@router.post("/sessions/{session_id}/suggest-title", response_model=SessionOut)
async def suggest_session_title(
    session_id: str,
    ctx: UserContext = Depends(require_tenant),
) -> SessionOut:
    client = SupabaseUserClient(ctx.access_token)
    rows = await client.rpc("agent_listar_mensagens", {"p_session_id": session_id, "p_limite": 12})
    messages = rows if isinstance(rows, list) else []
    suggested = await _suggest_title_text(messages)
    row = await client.rpc("agent_renomear_sessao", {"p_id": session_id, "p_title": suggested})
    if not isinstance(row, dict) or not row.get("id"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Sessão não encontrada.")
    return SessionOut(
        session_id=str(row["id"]),
        title=row.get("title"),
        domain=row.get("domain"),
        created_at=str(row.get("created_at") or "") or None,
        updated_at=str(row.get("updated_at") or "") or None,
    )


@router.get("/sessions/{session_id}/messages")
async def list_messages(
    session_id: str,
    limit: int = Query(200, ge=1, le=500),
    ctx: UserContext = Depends(require_tenant),
) -> list[dict[str, Any]]:
    client = SupabaseUserClient(ctx.access_token)
    rows = await client.rpc(
        "agent_listar_mensagens",
        {"p_session_id": session_id, "p_limite": limit},
    )
    return rows if isinstance(rows, list) else []


@router.delete("/sessions/{session_id}")
async def delete_session(session_id: str, ctx: UserContext = Depends(require_tenant)) -> dict[str, Any]:
    client = SupabaseUserClient(ctx.access_token)
    row = await client.rpc("agent_excluir_sessao", {"p_id": session_id})
    return row if isinstance(row, dict) else {"ok": True, "id": session_id}


@router.post("/stream")
async def chat_stream(body: ChatStreamIn, ctx: UserContext = Depends(require_tenant)) -> StreamingResponse:
    empresas = body.empresa_ids or ctx.empresa_ids
    client = SupabaseUserClient(ctx.access_token)

    audio_bytes: bytes | None = None
    audio_mime = (body.audio_mime or "audio/webm").strip() or "audio/webm"
    if body.audio_base64:
        raw_b64 = body.audio_base64.strip()
        if len(raw_b64) > MAX_AUDIO_B64:
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Áudio muito grande")
        try:
            audio_bytes = base64.b64decode(raw_b64, validate=False)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "audio_base64 inválido") from exc
        if len(audio_bytes) < 200:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Áudio muito curto")

    attachments = [a.model_dump() for a in (body.attachments or [])[:4]]
    message = (body.message or "").strip()
    if not message and not audio_bytes and not attachments:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Informe message, áudio ou anexo")
    if not message and audio_bytes:
        message = "(mensagem de voz)"
    if not message and attachments:
        nomes = ", ".join(str(a.get("filename") or "anexo") for a in attachments)
        message = f"Analise o(s) anexo(s): {nomes}"

    async def event_gen():
        sess = await _ensure_session(client, body.session_id, body.domain)
        sid = str(sess["id"])
        yield f"event: session\ndata: {json.dumps({'session_id': sid}, ensure_ascii=False)}\n\n"

        user_meta: dict[str, Any] = {}
        if audio_bytes:
            user_meta["has_audio"] = True
            user_meta["audio_mime"] = audio_mime
        if attachments:
            user_meta["attachments"] = [
                {
                    "path": a.get("path"),
                    "filename": a.get("filename"),
                    "mime": a.get("mime"),
                    "save_to_rag": bool(a.get("save_to_rag")),
                }
                for a in attachments
            ]
        await _salvar_msg(client, sid, "user", message, user_meta or None)

        # Indexa anexo no RAG somente se o usuário marcou a opção ou pediu explicitamente na mensagem.
        wants_rag = bool(_SAVE_RAG_RE.search(message))
        for att in attachments:
            if att.get("save_to_rag") or wants_rag:
                yield f"event: status\ndata: {json.dumps({'text': 'Indexando anexo na base de conhecimento…'}, ensure_ascii=False)}\n\n"
                try:
                    rag_res = await index_attachment_into_rag(
                        access_token=ctx.access_token,
                        tenant_id=str(ctx.tenant_id or ""),
                        path=str(att.get("path") or ""),
                        title=str(att.get("filename") or "Anexo do chat"),
                        domain=body.domain or "vendas",
                        filename=att.get("filename"),
                        mime=att.get("mime"),
                    )
                    att["rag_indexed"] = rag_res
                except Exception as exc:  # noqa: BLE001
                    logger.warning("index_attachment_into_rag falhou: %s", exc)

        assistant_parts: list[str] = []
        pending_meta: list[dict[str, Any]] = []

        async for evt in stream_chat_turn(
            message=message,
            tenant_id=ctx.tenant_id or "",
            user_id=ctx.user_id,
            access_token=ctx.access_token,
            role=ctx.role,
            empresa_ids=empresas,
            session_id=sid,
            domain=body.domain,
            audio_bytes=audio_bytes,
            audio_mime=audio_mime,
            attachments=attachments or None,
        ):
            name = evt.get("event", "message")
            data: Any = evt.get("data", {})
            if name == "session":
                continue
            if name == "token" and isinstance(data, dict) and isinstance(data.get("text"), str):
                assistant_parts.append(data["text"])
            if name == "pending_action" and isinstance(data, dict):
                pending_meta.append(data)
                await _salvar_msg(
                    client,
                    sid,
                    "system",
                    str(data.get("action_summary") or "Ação pendente"),
                    {"pending_action": data},
                )
            if name == "artifact" and isinstance(data, dict):
                await _salvar_msg(
                    client,
                    sid,
                    "system",
                    str(data.get("title") or data.get("filename") or "Documento gerado"),
                    {"artifact": data},
                )
            yield f"event: {name}\ndata: {json.dumps(data, default=str, ensure_ascii=False)}\n\n"
            await asyncio.sleep(0)

        full = "".join(assistant_parts).strip()
        if full:
            await _salvar_msg(
                client,
                sid,
                "assistant",
                full,
                {"pending_count": len(pending_meta)} if pending_meta else {},
            )

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
