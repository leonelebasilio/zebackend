"""Etapa 5 — Anexos multimodais (upload + prévia → pending HITL)."""

from __future__ import annotations

import base64
import re
from typing import Any
from uuid import uuid4

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status

from app.agents.callbacks.security import create_pending_action
from app.core.auth import UserContext, require_tenant
from app.core.config import get_settings
from app.core.supabase_client import SupabaseServiceClient

router = APIRouter()

BUCKET = "ze-chat-attachments"
MAX_BYTES = 10_000_000


def _extract_text(content: bytes, mime: str | None, filename: str) -> str:
    name = (filename or "").lower()
    mime = (mime or "").lower()
    if "text" in mime or name.endswith((".txt", ".csv", ".md", ".json")):
        try:
            return content.decode("utf-8")[:20_000]
        except UnicodeDecodeError:
            return content.decode("latin-1", errors="ignore")[:20_000]
    if name.endswith(".pdf") or mime == "application/pdf":
        # Extração leve sem dependência pesada: marca para revisão humana.
        return (
            f"[PDF {filename} — {len(content)} bytes] "
            "Conteúdo binário recebido. Revise na Central antes de importar."
        )
    if mime.startswith("image/") or name.endswith((".png", ".jpg", ".jpeg", ".webp")):
        return (
            f"[Imagem {filename} — {len(content)} bytes] "
            "Anexo de imagem recebido. Use a prévia para confirmar a importação."
        )
    return f"[Arquivo {filename} — {len(content)} bytes, tipo {mime or 'desconhecido'}]"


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
    if len(content) > MAX_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Arquivo > 10MB")

    settings = get_settings()
    if not (settings.supabase_service_role_key or "").strip():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Storage indisponível (service_role)")

    filename = file.filename or "anexo.bin"
    path = f"{ctx.tenant_id}/{session_id or 'avulso'}/{uuid4()}/{filename}"
    mime = file.content_type or "application/octet-stream"

    # Upload via Storage API (service_role)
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
        "preview_kind": "text" if text and not text.startswith("[") else "meta",
    }

    pending = None
    if create_pending:
        tool, args, summary = _guess_import_tool(text)
        # Payload no formato amigável — approvals mapeiam via execute; para import
        # genérico guardamos o texto bruto para revisão humana.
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
                "note": "Revisar antes de executar — importação multimodal Etapa 5",
            },
            session_id=session_id,
        )

    # Signed download para prévia no FE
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
            f"data:{mime};base64,{base64.b64encode(content[:120_000]).decode('ascii')}"
            if mime.startswith("image/") and len(content) < 400_000
            else None
        ),
    }
