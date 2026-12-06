from __future__ import annotations

from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel, Field

from app.core.auth import UserContext, require_tenant
from app.core.supabase_client import SupabaseUserClient

router = APIRouter()

BUCKET = "ze-knowledge-base"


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
    if len(content) > 5_000_000:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Arquivo > 5MB")

    path = f"{ctx.tenant_id}/{domain}/{uuid4()}/{file.filename or 'doc.bin'}"
    client = SupabaseUserClient(ctx.access_token)
    doc_id = await client.rpc(
        "agent_registrar_doc",
        {
            "p_title": title,
            "p_domain": domain,
            "p_path": path,
            "p_status": "uploaded_meta",
            "p_mime": file.content_type,
            "p_bytes": len(content),
            "p_meta": {"note": "bytes no storage opcional; meta registrada"},
        },
    )

    if file.content_type and "text" in file.content_type:
        # MVP: busca via buscar_base_conhecimento / chunks ainda exigem service insert —
        # registra ao menos o doc; chunking completo na evolução.
        _ = content

    return {"ok": True, "id": doc_id, "path": path, "status": "uploaded_meta"}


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
