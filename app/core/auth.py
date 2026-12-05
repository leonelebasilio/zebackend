from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt

from app.core.config import Settings, get_settings
from app.core.supabase_client import SupabaseUserClient

logger = logging.getLogger(__name__)
bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class UserContext:
    user_id: str
    access_token: str
    email: str | None
    tenant_id: str | None
    role: str | None
    empresa_ids: list[str]
    perfil: dict[str, Any] | None


def _decode_token(token: str, settings: Settings) -> dict[str, Any]:
    secret = (settings.supabase_jwt_secret or "").strip()
    if not secret or secret == "CHANGE_ME":
        if settings.is_production:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "JWT secret não configurado")
        logger.warning("SUPABASE_JWT_SECRET ausente — decodificando JWT sem verificar assinatura (somente local)")
        return jwt.get_unverified_claims(token)

    try:
        return jwt.decode(
            token,
            secret,
            algorithms=["HS256"],
            audience="authenticated",
            options={"verify_aud": True},
        )
    except JWTError as exc:
        logger.debug("HS256 falhou (%s); tentando validar via Auth API", exc)
        return {}


async def _fetch_user(token: str, settings: Settings) -> dict[str, Any]:
    url = f"{settings.supabase_url.rstrip('/')}/auth/v1/user"
    headers = {
        "Authorization": f"Bearer {token}",
        "apikey": settings.supabase_anon_key,
    }
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.get(url, headers=headers)
    if resp.status_code != 200:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token inválido ou expirado")
    return resp.json()


async def user_context_from_token(token: str, settings: Settings | None = None) -> UserContext:
    """Resolve UserContext a partir de um JWT (HTTP Bearer ou 1º frame WebSocket)."""
    settings = settings or get_settings()
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token obrigatório")

    claims = _decode_token(token, settings)
    user_id = claims.get("sub")
    email = claims.get("email")

    if not user_id:
        user = await _fetch_user(token, settings)
        user_id = user.get("id")
        email = user.get("email")
    if not user_id:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Não foi possível identificar o usuário")

    client = SupabaseUserClient(token)
    perfil = None
    tenant_id = None
    role = None
    empresa_ids: list[str] = []

    try:
        perfil = await client.rpc("get_meu_perfil")
        if isinstance(perfil, dict):
            contas = perfil.get("contas") or []
            if isinstance(contas, list) and contas:
                conta0 = contas[0] if isinstance(contas[0], dict) else {}
                tenant_id = conta0.get("id")
                role = conta0.get("papel_conta")
                if tenant_id:
                    empresas = await client.rpc("listar_empresas", {"p_conta_id": tenant_id})
                    if isinstance(empresas, list):
                        empresa_ids = [str(e.get("id")) for e in empresas if isinstance(e, dict) and e.get("id")]
    except Exception as exc:  # noqa: BLE001
        logger.warning("get_meu_perfil falhou: %s", exc)

    return UserContext(
        user_id=str(user_id),
        access_token=token,
        email=email,
        tenant_id=str(tenant_id) if tenant_id else None,
        role=str(role) if role else None,
        empresa_ids=empresa_ids,
        perfil=perfil if isinstance(perfil, dict) else None,
    )


async def get_user_context(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    settings: Settings = Depends(get_settings),
) -> UserContext:
    if creds is None or not creds.credentials:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Authorization Bearer obrigatório")
    return await user_context_from_token(creds.credentials, settings)


async def verify_supabase_jwt(token: str) -> UserContext:
    """Alias usado pelo WebSocket Live (auth no primeiro frame)."""
    return await user_context_from_token(token)


def require_tenant(ctx: UserContext = Depends(get_user_context)) -> UserContext:
    if not ctx.tenant_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Usuário sem conta/tenant")
    return ctx


async def require_super_admin(ctx: UserContext = Depends(get_user_context)) -> UserContext:
    """Perfil de plataforma (funcionários Zé). Independente de papel_conta."""
    client = SupabaseUserClient(ctx.access_token)
    try:
        ok = await client.rpc("sou_super_admin")
    except Exception as exc:  # noqa: BLE001
        logger.warning("sou_super_admin falhou: %s", exc)
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Sem permissão de Super Admin") from exc
    if not ok:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Sem permissão de Super Admin")
    return ctx
