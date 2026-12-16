from __future__ import annotations

import logging
from pathlib import PurePosixPath
from typing import Any
from uuid import uuid4

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel, Field

from app.api.v1.attachments import (
    download_attachment_for_tenant,
    extract_indexable_text_from_bytes,
    validate_tenant_attachment_path,
)
from app.core.auth import UserContext, require_tenant
from app.core.config import get_settings
from app.core.supabase_client import SupabaseUserClient

router = APIRouter()
logger = logging.getLogger(__name__)

BUCKET = "ze-knowledge-base"
MAX_DOC_BYTES = 5_000_000


class SearchIn(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    domain: str = "vendas"
    limit: int = Field(default=5, ge=1, le=20)


class ConfigIn(BaseModel):
    domain: str = "vendas"
    business_rules: str = ""
    model_code: str | None = None


class LiveConfigIn(BaseModel):
    empresa_id: str
    voice_name: str = "Aoede"
    character_name: str = "Zé"
    persona_text: str = ""
    greeting_text: str = ""
    language_code: str = "pt-BR"


class FromAttachmentIn(BaseModel):
    path: str = Field(min_length=3, max_length=500)
    title: str | None = Field(default=None, max_length=160)
    domain: str = "vendas"
    filename: str | None = None
    mime: str | None = None


def chunk_text_for_rag(text: str, max_chars: int = 1200, overlap: int = 120) -> list[str]:
    cleaned = (text or "").strip()
    if not cleaned:
        return []
    paragraphs = [p.strip() for p in cleaned.split("\n\n") if p.strip()]
    chunks: list[str] = []
    buf = ""
    for para in paragraphs:
        if len(buf) + len(para) + 2 <= max_chars:
            buf = f"{buf}\n\n{para}".strip() if buf else para
            continue
        if buf:
            chunks.append(buf)
            buf = ""
        if len(para) <= max_chars:
            buf = para
        else:
            start = 0
            while start < len(para):
                end = min(len(para), start + max_chars)
                chunks.append(para[start:end].strip())
                if end >= len(para):
                    break
                start = max(end - overlap, start + 1)
    if buf:
        chunks.append(buf)
    return [c for c in chunks if c][:40]


async def index_attachment_into_rag(
    *,
    access_token: str,
    tenant_id: str,
    path: str,
    title: str | None = None,
    domain: str = "vendas",
    filename: str | None = None,
    mime: str | None = None,
) -> dict[str, Any]:
    safe_path = validate_tenant_attachment_path(tenant_id, path)
    content, detected_mime = await download_attachment_for_tenant(tenant_id, safe_path)
    final_mime = mime or detected_mime
    final_name = filename or PurePosixPath(safe_path).name
    final_title = (title or "").strip() or final_name

    extracted = await extract_indexable_text_from_bytes(content, final_mime, final_name)
    chunks = chunk_text_for_rag(extracted)

    client = SupabaseUserClient(access_token)
    doc_id = await client.rpc(
        "agent_registrar_doc",
        {
            "p_title": final_title,
            "p_domain": domain or "vendas",
            "p_path": safe_path,
            "p_status": "indexed" if chunks else "uploaded_meta",
            "p_mime": final_mime,
            "p_bytes": len(content),
            "p_meta": {"source": "chat_attachment", "bucket": "ze-chat-attachments", "chunks": len(chunks)},
        },
    )
    saved = 0
    if doc_id and chunks:
        try:
            saved = int(
                await client.rpc(
                    "agent_salvar_chunks_doc",
                    {"p_doc_id": str(doc_id), "p_chunks": chunks},
                )
                or 0
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("falha ao salvar chunks RAG doc=%s: %s", doc_id, exc)
    return {
        "ok": True,
        "id": doc_id,
        "title": final_title,
        "path": safe_path,
        "chunks": saved,
        "status": "indexed" if saved > 0 else "uploaded_meta",
    }


@router.get("/docs")
async def list_docs(ctx: UserContext = Depends(require_tenant), domain: str | None = None) -> list[dict[str, Any]]:
    client = SupabaseUserClient(ctx.access_token)
    rows = await client.rpc("agent_listar_docs", {"p_domain": domain})
    return rows if isinstance(rows, list) else []


@router.post("/upload")
async def upload_doc(
    title: str = Form(...),
    domain: str = Form("vendas"),
    file: UploadFile = File(...),
    ctx: UserContext = Depends(require_tenant),
) -> dict[str, Any]:
    content = await file.read()
    if len(content) > MAX_DOC_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Arquivo > 5MB")

    filename = PurePosixPath((file.filename or "doc.bin").replace("\\", "/")).name
    mime = (file.content_type or "application/octet-stream").split(";")[0].strip().lower()
    path = f"{ctx.tenant_id}/{domain}/{uuid4()}/{filename}"

    settings = get_settings()
    stored = False
    if (settings.supabase_service_role_key or "").strip():
        try:
            url = f"{settings.supabase_url.rstrip('/')}/storage/v1/object/{BUCKET}/{path}"
            async with httpx.AsyncClient(timeout=90) as http:
                resp = await http.post(
                    url,
                    headers={
                        "Authorization": f"Bearer {settings.supabase_service_role_key}",
                        "apikey": settings.supabase_service_role_key,
                        "Content-Type": mime,
                        "x-upsert": "true",
                    },
                    content=content,
                )
            stored = resp.status_code < 400
        except Exception as exc:  # noqa: BLE001
            logger.warning("upload ze-knowledge-base falhou: %s", exc)

    extracted = await extract_indexable_text_from_bytes(content, mime, filename)
    chunks = chunk_text_for_rag(extracted)

    client = SupabaseUserClient(ctx.access_token)
    doc_id = await client.rpc(
        "agent_registrar_doc",
        {
            "p_title": title,
            "p_domain": domain,
            "p_path": path,
            "p_status": "indexed" if chunks else "uploaded_meta",
            "p_mime": mime,
            "p_bytes": len(content),
            "p_meta": {"stored": stored, "chunks": len(chunks)},
        },
    )
    saved = 0
    if doc_id and chunks:
        try:
            saved = int(
                await client.rpc(
                    "agent_salvar_chunks_doc",
                    {"p_doc_id": str(doc_id), "p_chunks": chunks},
                )
                or 0
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("salvar chunks knowledge upload: %s", exc)

    return {
        "ok": True,
        "id": doc_id,
        "path": path,
        "chunks": saved,
        "status": "indexed" if saved > 0 else "uploaded_meta",
    }


@router.post("/from-attachment")
async def ingest_from_attachment(
    body: FromAttachmentIn,
    ctx: UserContext = Depends(require_tenant),
) -> dict[str, Any]:
    return await index_attachment_into_rag(
        access_token=ctx.access_token,
        tenant_id=str(ctx.tenant_id or ""),
        path=body.path,
        title=body.title,
        domain=body.domain,
        filename=body.filename,
        mime=body.mime,
    )


@router.post("/search")
async def search(body: SearchIn, ctx: UserContext = Depends(require_tenant)) -> list[dict[str, Any]]:
    client = SupabaseUserClient(ctx.access_token)
    rows = await client.rpc(
        "buscar_base_conhecimento",
        {"p_consulta": body.query, "p_dominio": body.domain},
    )
    return rows if isinstance(rows, list) else []


@router.get("/config")
async def get_config(ctx: UserContext = Depends(require_tenant), domain: str = "vendas") -> dict[str, Any]:
    client = SupabaseUserClient(ctx.access_token)
    cfg = await client.rpc("agent_obter_config", {"p_domain": domain})
    return cfg if isinstance(cfg, dict) else {"domain": domain, "business_rules": ""}


@router.put("/config")
async def upsert_config(body: ConfigIn, ctx: UserContext = Depends(require_tenant)) -> dict[str, Any]:
    client = SupabaseUserClient(ctx.access_token)
    return await client.rpc(
        "agent_salvar_config",
        {
            "p_domain": body.domain,
            "p_business_rules": body.business_rules,
            "p_model_code": body.model_code,
        },
    )


LIVE_VOICES = [
    {"code": "Aoede", "label": "Aoede (feminina, clara)"},
    {"code": "Kore", "label": "Kore (feminina, firme)"},
    {"code": "Leda", "label": "Leda (feminina, suave)"},
    {"code": "Zephyr", "label": "Zephyr (feminina, leve)"},
    {"code": "Puck", "label": "Puck (masculina, animada)"},
    {"code": "Charon", "label": "Charon (masculina, grave)"},
    {"code": "Fenrir", "label": "Fenrir (masculina, forte)"},
    {"code": "Orus", "label": "Orus (masculina, neutra)"},
    {"code": "Achernar", "label": "Achernar"},
    {"code": "Enceladus", "label": "Enceladus"},
    {"code": "Iapetus", "label": "Iapetus"},
    {"code": "Umbriel", "label": "Umbriel"},
]


@router.get("/live-voices")
async def list_live_voices(ctx: UserContext = Depends(require_tenant)) -> list[dict[str, str]]:
    _ = ctx
    return LIVE_VOICES


@router.get("/live-config")
async def get_live_config(
    empresa_id: str,
    ctx: UserContext = Depends(require_tenant),
) -> dict[str, Any]:
    client = SupabaseUserClient(ctx.access_token)
    cfg = await client.rpc("agent_obter_live_config", {"p_empresa_id": empresa_id})
    return cfg if isinstance(cfg, dict) else {
        "empresa_id": empresa_id,
        "voice_name": "Aoede",
        "character_name": "Zé",
        "persona_text": "",
        "greeting_text": "",
        "language_code": "pt-BR",
    }


@router.put("/live-config")
async def upsert_live_config(
    body: LiveConfigIn,
    ctx: UserContext = Depends(require_tenant),
) -> dict[str, Any]:
    client = SupabaseUserClient(ctx.access_token)
    return await client.rpc(
        "agent_salvar_live_config",
        {
            "p_empresa_id": body.empresa_id,
            "p_voice_name": body.voice_name,
            "p_character_name": body.character_name,
            "p_persona_text": body.persona_text,
            "p_greeting_text": body.greeting_text,
            "p_language_code": body.language_code,
        },
    )
