from __future__ import annotations

import asyncio
import base64
import json
import logging
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.agents.ze_orchestrator import stream_chat_turn
from app.core.auth import UserContext, require_tenant
from app.core.supabase_client import SupabaseUserClient

router = APIRouter()
logger = logging.getLogger(__name__)

MAX_AUDIO_B64 = 12_000_000


class ChatStreamIn(BaseModel):
    message: str = Field(default="", max_length=8000)
    session_id: str | None = None
    domain: str = "vendas"
    empresa_ids: list[str] | None = None
    audio_base64: str | None = None
    audio_mime: str | None = None


class SessionCreateIn(BaseModel):
    domain: str = "vendas"
    title: str | None = None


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
    # fallback local se RPC falhar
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

    message = (body.message or "").strip()
    if not message and not audio_bytes:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Informe message ou áudio")
    if not message and audio_bytes:
        message = "(mensagem de voz)"

    async def event_gen():
        sess = await _ensure_session(client, body.session_id, body.domain)
        sid = str(sess["id"])
        yield f"event: session\ndata: {json.dumps({'session_id': sid}, ensure_ascii=False)}\n\n"
        await _salvar_msg(
            client,
            sid,
            "user",
            message,
            {"has_audio": bool(audio_bytes), "audio_mime": audio_mime} if audio_bytes else None,
        )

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
        ):
            name = evt.get("event", "message")
            data: Any = evt.get("data", {})
            if name == "session":
                # já emitimos session estável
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
