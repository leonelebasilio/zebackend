from __future__ import annotations

import asyncio
import json
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.agents.ze_orchestrator import stream_chat_turn
from app.core.auth import UserContext, require_tenant

router = APIRouter()


class ChatStreamIn(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    session_id: str | None = None
    domain: str = "vendas"
    empresa_ids: list[str] | None = None


class SessionOut(BaseModel):
    session_id: str


@router.post("/sessions", response_model=SessionOut)
async def create_session(ctx: UserContext = Depends(require_tenant)) -> SessionOut:
    _ = ctx
    return SessionOut(session_id=str(uuid4()))


@router.post("/stream")
async def chat_stream(body: ChatStreamIn, ctx: UserContext = Depends(require_tenant)) -> StreamingResponse:
    empresas = body.empresa_ids or ctx.empresa_ids

    async def event_gen():
        async for evt in stream_chat_turn(
            message=body.message,
            tenant_id=ctx.tenant_id or "",
            user_id=ctx.user_id,
            access_token=ctx.access_token,
            role=ctx.role,
            empresa_ids=empresas,
            session_id=body.session_id,
            domain=body.domain,
        ):
            name = evt.get("event", "message")
            data: Any = evt.get("data", {})
            # SSE: um evento por bloco; flush implícito a cada yield
            yield f"event: {name}\ndata: {json.dumps(data, default=str, ensure_ascii=False)}\n\n"
            await asyncio.sleep(0)

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
