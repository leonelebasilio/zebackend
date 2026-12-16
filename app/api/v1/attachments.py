"""Anexos multimodais no chat e Live (upload no Storage + leitura segura + prévia)."""

from __future__ import annotations

import asyncio
import base64
import logging
import re
from pathlib import PurePosixPath
from typing import Any
from uuid import uuid4

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status

from app.agents.callbacks.security import create_pending_action
from app.core.auth import UserContext, require_tenant
from app.core.config import get_settings
from app.core.supabase_client import SupabaseServiceClient

router = APIRouter()
logger = logging.getLogger(__name__)

BUCKET = "ze-chat-attachments"
MAX_BYTES = 10_000_000

ALLOWED_MIMES = {
    "image/png",
    "image/jpeg",
    "image/jpg",
    "image/webp",
    "image/gif",
    "application/pdf",
    "text/plain",
    "text/csv",
    "text/markdown",
    "application/json",
}

ALLOWED_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".pdf", ".txt", ".csv", ".md", ".json"}


def _sanitize_filename(raw: str | None) -> str:
    base = PurePosixPath((raw or "anexo.bin").replace("\\", "/")).name
    clean = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    return (clean or "anexo.bin")[:120]


def _validate_mime_and_ext(mime: str, filename: str) -> str:
    norm_mime = (mime or "").split(";")[0].strip().lower()
    ext = PurePosixPath(filename.lower()).suffix
    if norm_mime in ALLOWED_MIMES:
        return "image/jpeg" if norm_mime == "image/jpg" else norm_mime
    if ext in ALLOWED_EXTS:
        ext_map = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
            ".gif": "image/gif",
            ".pdf": "application/pdf",
            ".txt": "text/plain",
            ".csv": "text/csv",
            ".md": "text/markdown",
            ".json": "application/json",
        }
        return ext_map[ext]
    raise HTTPException(
        status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
        "Tipo de arquivo não permitido. Envie imagem (PNG, JPG, WebP, GIF), PDF, TXT, CSV, MD ou JSON.",
    )


def _extract_text(content: bytes, mime: str | None, filename: str) -> str:
    name = (filename or "").lower()
    mime = (mime or "").lower()
    if "text" in mime or mime == "application/json" or name.endswith((".txt", ".csv", ".md", ".json")):
        try:
            return content.decode("utf-8")[:20_000]
        except UnicodeDecodeError:
            return content.decode("latin-1", errors="ignore")[:20_000]
    if name.endswith(".pdf") or mime == "application/pdf":
        return (
            f"[PDF {filename} — {len(content)} bytes] "
            "Pronto para leitura pelo Zé neste turno ou indexação na base de conhecimento."
        )
    if mime.startswith("image/") or name.endswith((".png", ".jpg", ".jpeg", ".webp", ".gif")):
        return (
            f"[Imagem {filename} — {len(content)} bytes] "
            "Imagem pronta para análise multimodal (ex.: leitura de cardápio para cadastro de itens)."
        )
    return f"[Arquivo {filename} — {len(content)} bytes, tipo {mime or 'desconhecido'}]"


def validate_tenant_attachment_path(tenant_id: str, path: str) -> str:
    """Garante que o path pertence estritamente ao tenant autenticado e sem path traversal."""
    clean = (path or "").strip().lstrip("/")
    if not tenant_id or not clean or ".." in clean.split("/") or "\\" in clean:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Caminho de anexo inválido.")
    if not clean.startswith(f"{tenant_id}/"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Acesso negado a anexo de outra conta.")
    return clean


async def download_attachment_for_tenant(tenant_id: str, path: str) -> tuple[bytes, str]:
    """Baixa bytes de um anexo em ze-chat-attachments usando service_role só no backend."""
    safe_path = validate_tenant_attachment_path(tenant_id, path)
    settings = get_settings()
    if not (settings.supabase_service_role_key or "").strip():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Storage indisponível (service_role).")
    url = f"{settings.supabase_url.rstrip('/')}/storage/v1/object/{BUCKET}/{safe_path}"
    async with httpx.AsyncClient(timeout=60) as client:
        resp = await client.get(
            url,
            headers={
                "Authorization": f"Bearer {settings.supabase_service_role_key}",
                "apikey": settings.supabase_service_role_key,
            },
        )
    if resp.status_code >= 400:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Anexo não encontrado no Storage.")
    mime = (resp.headers.get("content-type") or "application/octet-stream").split(";")[0].strip().lower()
    return resp.content, mime


async def extract_indexable_text_from_bytes(content: bytes, mime: str, filename: str) -> str:
    """Extrai texto para RAG: direto para texto/CSV/JSON, ou via Gemini multimodal para imagem/PDF."""
    norm = (mime or "").lower()
    if "text" in norm or norm == "application/json" or filename.lower().endswith((".txt", ".csv", ".md", ".json")):
        try:
            return content.decode("utf-8")[:40_000]
        except UnicodeDecodeError:
            return content.decode("latin-1", errors="ignore")[:40_000]

    settings = get_settings()
    if settings.gemini_configured and (norm.startswith("image/") or norm == "application/pdf"):
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=settings.gemini_api_key.strip())
            prompt = (
                "Extraia de forma fiel, estruturada e em português do Brasil todo o texto, "
                "itens, preços, códigos, políticas e informações úteis deste documento/imagem "
                "para consulta futura em base de conhecimento. Não invente dados."
            )

            def _run():
                return client.models.generate_content(
                    model=settings.agente_modelo or "gemini-4-hydrogen",
                    contents=[
                        types.Content(
                            role="user",
                            parts=[
                                types.Part.from_bytes(data=content, mime_type=norm),
                                types.Part.from_text(text=prompt),
                            ],
                        )
                    ],
                )

            resp = await asyncio.wait_for(asyncio.to_thread(_run), timeout=45)
            txt = (getattr(resp, "text", None) or "").strip()
            if txt:
                return txt[:40_000]
        except Exception as exc:  # noqa: BLE001
            logger.warning("extração multimodal para RAG falhou (%s): %s", filename, exc)

    return _extract_text(content, mime, filename)


def _guess_import_tool(text: str) -> tuple[str, dict[str, Any], str]:
    """Heurística mínima: se parecer lista de produtos → salvar_item_catalogo (HITL)."""
    linhas = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if len(linhas) >= 2 and re.search(r"pre[cç]o|produto|item", text, re.I):
        return (
            "salvar_item_catalogo",
            {"raw_import": text[:4000], "fonte": "anexo_chat"},
            "Importar itens de catálogo a partir do anexo (revisar payload)",
        )
    return (
        "salvar_item_catalogo",
        {"raw_import": text[:4000], "fonte": "anexo_chat", "modo": "revisao"},
        "Revisar anexo e decidir importação no ERP",
    )


@router.post("/upload")
async def upload_attachment(
    file: UploadFile = File(...),
    session_id: str | None = Form(None),
    create_pending: bool = Form(False),
    ctx: UserContext = Depends(require_tenant),
) -> dict[str, Any]:
    content = await file.read()
    if not content:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Arquivo vazio.")
    if len(content) > MAX_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Arquivo maior que 10 MB.")

    filename = _sanitize_filename(file.filename)
    mime = _validate_mime_and_ext(file.content_type or "", filename)

    settings = get_settings()
    if not (settings.supabase_service_role_key or "").strip():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Storage indisponível (service_role).")

    safe_session = re.sub(r"[^A-Za-z0-9_-]+", "", session_id or "") or "avulso"
    path = f"{ctx.tenant_id}/{safe_session}/{uuid4()}/{filename}"

    url = f"{settings.supabase_url.rstrip('/')}/storage/v1/object/{BUCKET}/{path}"
    async with httpx.AsyncClient(timeout=120) as client:
        resp = await client.post(
            url,
            headers={
                "Authorization": f"Bearer {settings.supabase_service_role_key}",
                "apikey": settings.supabase_service_role_key,
                "Content-Type": mime,
                "x-upsert": "true",
            },
            content=content,
        )
    if resp.status_code >= 400:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Upload falhou: {resp.text}")

    text = _extract_text(content, mime, filename)
    preview = {
        "filename": filename,
        "mime": mime,
        "bytes": len(content),
        "path": path,
        "bucket": BUCKET,
        "excerpt": text[:1500],
        "preview_kind": "image" if mime.startswith("image/") else ("text" if text and not text.startswith("[") else "meta"),
    }

    pending = None
    if create_pending:
        tool, args, summary = _guess_import_tool(text)
        pending = await create_pending_action(
            tenant_id=ctx.tenant_id,
            user_id=ctx.user_id,
            access_token=ctx.access_token,
            agent_domain="vendas",
            tool_name=tool,
            action_summary=f"{summary}: {filename}",
            payload_json={
                **args,
                "attachment_path": path,
                "attachment_mime": mime,
                "note": "Revisar antes de executar — importação multimodal",
            },
            session_id=session_id,
        )

    signed = None
    try:
        svc = SupabaseServiceClient()
        signed = await svc.create_signed_download(BUCKET, path, expires_in=3600)
    except Exception:  # noqa: BLE001
        signed = None

    return {
        "ok": True,
        "path": path,
        "preview": preview,
        "pending_action": pending,
        "signed": signed,
        "data_url_thumb": (
            f"data:{mime};base64,{base64.b64encode(content[:200_000]).decode('ascii')}"
            if mime.startswith("image/") and len(content) < 400_000
            else None
        ),
    }
