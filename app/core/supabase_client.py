from __future__ import annotations

from typing import Any

import httpx
from fastapi import HTTPException, status
from tenacity import retry, stop_after_attempt, wait_exponential

from app.core.config import get_settings


class SupabaseUserClient:
    """Cliente PostgREST/RPC/Storage usando o JWT do usuário (RLS)."""

    def __init__(self, access_token: str):
        self.settings = get_settings()
        self.access_token = access_token
        self.base = self.settings.supabase_url.rstrip("/")

    def _headers(self, *, json: bool = True) -> dict[str, str]:
        h = {
            "Authorization": f"Bearer {self.access_token}",
            "apikey": self.settings.supabase_anon_key,
            "Prefer": "return=representation",
        }
        if json:
            h["Content-Type"] = "application/json"
        return h

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=0.4, min=0.4, max=4), reraise=True)
    async def rpc(self, fn: str, args: dict[str, Any] | None = None) -> Any:
        url = f"{self.base}/rest/v1/rpc/{fn}"
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(url, headers=self._headers(), json=args or {})
        if resp.status_code >= 400:
            detail = resp.text
            try:
                detail = resp.json()
            except Exception:  # noqa: BLE001
                pass
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"RPC {fn} falhou: {detail}")
        if resp.status_code == 204 or not resp.content:
            return None
        return resp.json()

    async def table_select(self, table: str, *, params: dict[str, str] | None = None) -> Any:
        url = f"{self.base}/rest/v1/{table}"
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.get(url, headers=self._headers(), params=params or {})
        if resp.status_code >= 400:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, resp.text)
        return resp.json()

    async def table_insert(self, table: str, rows: dict[str, Any] | list[dict[str, Any]]) -> Any:
        url = f"{self.base}/rest/v1/{table}"
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(url, headers=self._headers(), json=rows)
        if resp.status_code >= 400:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, resp.text)
        return resp.json()

    async def table_update(self, table: str, patch: dict[str, Any], *, params: dict[str, str]) -> Any:
        url = f"{self.base}/rest/v1/{table}"
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.patch(url, headers=self._headers(), params=params, json=patch)
        if resp.status_code >= 400:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, resp.text)
        return resp.json() if resp.content else None


class SupabaseServiceClient:
    """service_role — só ledger, créditos admin, storage signed URLs privilegiadas."""

    def __init__(self):
        self.settings = get_settings()
        self.base = self.settings.supabase_url.rstrip("/")

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.settings.supabase_service_role_key}",
            "apikey": self.settings.supabase_service_role_key,
            "Content-Type": "application/json",
            "Prefer": "return=representation",
        }

    async def rpc(self, fn: str, args: dict[str, Any] | None = None) -> Any:
        url = f"{self.base}/rest/v1/rpc/{fn}"
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(url, headers=self._headers(), json=args or {})
        if resp.status_code >= 400:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"service RPC {fn}: {resp.text}")
        return resp.json() if resp.content else None

    async def table_insert(self, table: str, rows: dict[str, Any] | list[dict[str, Any]]) -> Any:
        url = f"{self.base}/rest/v1/{table}"
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(url, headers=self._headers(), json=rows)
        if resp.status_code >= 400:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, resp.text)
        return resp.json()

    async def table_select(self, table: str, *, params: dict[str, str] | None = None) -> Any:
        url = f"{self.base}/rest/v1/{table}"
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.get(url, headers=self._headers(), params=params or {})
        if resp.status_code >= 400:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, resp.text)
        return resp.json()

    async def table_update(self, table: str, patch: dict[str, Any], *, params: dict[str, str]) -> Any:
        url = f"{self.base}/rest/v1/{table}"
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.patch(url, headers=self._headers(), params=params, json=patch)
        if resp.status_code >= 400:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, resp.text)
        return resp.json() if resp.content else None

    async def create_signed_upload(self, bucket: str, path: str, expires_in: int = 3600) -> dict[str, Any]:
        url = f"{self.base}/storage/v1/object/upload/sign/{bucket}/{path}"
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(url, headers=self._headers(), json={"expiresIn": expires_in})
        if resp.status_code >= 400:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, resp.text)
        return resp.json()

    async def create_signed_download(self, bucket: str, path: str, expires_in: int = 3600) -> dict[str, Any]:
        url = f"{self.base}/storage/v1/object/sign/{bucket}/{path}"
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(url, headers=self._headers(), json={"expiresIn": expires_in})
        if resp.status_code >= 400:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, resp.text)
        return resp.json()
