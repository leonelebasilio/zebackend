from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
from jinja2 import Environment, FileSystemLoader, select_autoescape

from app.core.config import get_settings
from app.core.supabase_client import SupabaseServiceClient

BUCKET = "ze-generated-exports"
TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"


def _tz_sp():
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo("America/Sao_Paulo")
    except Exception:  # noqa: BLE001
        return timezone(timedelta(hours=-3))


_TZ = _tz_sp()

_env = Environment(
    loader=FileSystemLoader(str(TEMPLATES_DIR)),
    autoescape=select_autoescape(["html", "xml"]),
)


def render_template(template_name: str, context: dict[str, Any]) -> str:
    return _env.get_template(template_name).render(**context)


def _safe_filename(name: str, *, ext: str = ".html") -> str:
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", (name or "documento").strip())[:80].strip("._") or "documento"
    if not base.lower().endswith(ext):
        base = f"{base}{ext}"
    return base


def _absolute_signed_url(signed: dict[str, Any] | None) -> str | None:
    if not signed:
        return None
    raw = signed.get("signedURL") or signed.get("signedUrl") or signed.get("url")
    if not raw or not isinstance(raw, str):
        return None
    if raw.startswith("http"):
        return raw
    settings = get_settings()
    return f"{settings.supabase_url.rstrip('/')}/storage/v1{raw if raw.startswith('/') else '/' + raw}"


async def save_html_export(
    *,
    tenant_id: str,
    session_id: str | None,
    filename: str,
    html: str,
    title: str | None = None,
) -> dict[str, Any]:
    """Grava HTML em ze-generated-exports e devolve metadados + signed URL."""
    settings = get_settings()
    if not (settings.supabase_service_role_key or "").strip():
        raise RuntimeError("Storage indisponível (service_role).")

    safe_session = re.sub(r"[^A-Za-z0-9_-]+", "", session_id or "") or "avulso"
    fname = _safe_filename(filename)
    path = f"{tenant_id}/{safe_session}/{uuid4().hex[:12]}_{fname}"
    content = html.encode("utf-8")

    url = f"{settings.supabase_url.rstrip('/')}/storage/v1/object/{BUCKET}/{path}"
    async with httpx.AsyncClient(timeout=120) as client:
        resp = await client.post(
            url,
            headers={
                "Authorization": f"Bearer {settings.supabase_service_role_key}",
                "apikey": settings.supabase_service_role_key,
                "Content-Type": "text/html; charset=utf-8",
                "x-upsert": "true",
            },
            content=content,
        )
    if resp.status_code >= 400:
        raise RuntimeError(f"Upload do artifact falhou: {resp.text}")

    signed_url = None
    try:
        svc = SupabaseServiceClient()
        signed = await svc.create_signed_download(BUCKET, path, expires_in=3600)
        signed_url = _absolute_signed_url(signed if isinstance(signed, dict) else None)
    except Exception:  # noqa: BLE001
        signed_url = None

    return {
        "filename": fname,
        "path": path,
        "bucket": BUCKET,
        "mime": "text/html",
        "bytes": len(content),
        "signed_url": signed_url,
        "title": title or fname,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }


def periodo_iso(periodo: str, inicio: str | None = None, fim: str | None = None) -> tuple[str, str, str]:
    """Retorna (inicio ISO date, fim ISO date, rótulo) em America/Sao_Paulo."""
    hoje = datetime.now(_TZ).date()
    p = (periodo or "hoje").strip().lower()
    if p == "custom" and inicio and fim:
        return inicio[:10], fim[:10], f"{inicio[:10]} a {fim[:10]}"
    if p in {"semana", "7d", "7dias", "7_dias"}:
        from datetime import timedelta

        ini = hoje - timedelta(days=6)
        return ini.isoformat(), hoje.isoformat(), "últimos 7 dias"
    if p in {"mes", "mês", "mes_atual"}:
        ini = hoje.replace(day=1)
        return ini.isoformat(), hoje.isoformat(), f"mês {hoje.month:02d}/{hoje.year}"
    return hoje.isoformat(), hoje.isoformat(), "hoje"


def money_br(value: Any) -> str:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return "—"
    return f"R$ {n:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def now_sp_label() -> str:
    return datetime.now(_TZ).strftime("%d/%m/%Y %H:%M")
