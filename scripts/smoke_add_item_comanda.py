"""Smoke: abrir pedido na comanda 11 e adicionar PAD-0002 via tools (sem Gemini)."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.agents.domains.vendas.tools import run_vendas_tool  # noqa: E402
from app.agents.ze_orchestrator.agent import (  # noqa: E402
    _pick_catalog_item_id,
    _sku_and_qty_from_text,
    _truthful_fallback,
)

EMPRESA = "aa0e8ddc-84f1-4e62-80f1-fcbe570990b0"
SUPABASE = os.environ["SUPABASE_URL"].rstrip("/")
ANON = os.environ["SUPABASE_ANON_KEY"]
EMAIL = os.getenv("SMOKE_EMAIL", "leonel.basilio@gmail.com")
PASSWORD = os.getenv("SMOKE_PASSWORD", "")


def login() -> str:
    if not PASSWORD:
        raise SystemExit("Defina SMOKE_PASSWORD")
    resp = httpx.post(
        f"{SUPABASE}/auth/v1/token?grant_type=password",
        headers={"apikey": ANON, "Content-Type": "application/json"},
        json={"email": EMAIL, "password": PASSWORD},
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()["access_token"]


async def main() -> None:
    assert _sku_and_qty_from_text("1xPAD-0002") == ("PAD-0002", 1.0)
    print("parser ok")

    token = login()
    # listar comandas
    cmd = await run_vendas_tool(
        tool_name="listar_comandas",
        args={"empresa_ids": [EMPRESA]},
        access_token=token,
        tenant_id="x",
        user_id="x",
        empresa_ids=[EMPRESA],
    )
    assert cmd.ok, cmd.message
    rows = cmd.data if isinstance(cmd.data, list) else []
    comanda = next((c for c in rows if isinstance(c, dict) and c.get("numero") == 11), None)
    assert comanda, "comanda 11 não encontrada"
    comanda_id = comanda["id"]
    print("comanda", comanda_id)

    cat = await run_vendas_tool(
        tool_name="buscar_catalogo",
        args={"empresa_id": EMPRESA, "texto": "PAD-0002"},
        access_token=token,
        tenant_id="x",
        user_id="x",
        empresa_ids=[EMPRESA],
    )
    assert cat.ok, cat.message
    item_id = _pick_catalog_item_id(cat.data if isinstance(cat.data, list) else [], "PAD-0002")
    assert item_id, f"item PAD-0002 não achado: {cat.data}"
    print("item", item_id)

    ped = await run_vendas_tool(
        tool_name="abrir_pedido",
        args={
            "empresa_id": EMPRESA,
            "comanda_id": comanda_id,
            "origem": "agente",
            "chave": f"smoke-add-{os.getpid()}",
        },
        access_token=token,
        tenant_id="x",
        user_id="x",
        empresa_ids=[EMPRESA],
    )
    assert ped.ok, ped.message
    pedido_id = (ped.data or {}).get("id") if isinstance(ped.data, dict) else None
    assert pedido_id, ped.data
    print("pedido", pedido_id, "numero", (ped.data or {}).get("numero"))

    add = await run_vendas_tool(
        tool_name="adicionar_item_pedido",
        args={"pedido_id": pedido_id, "item_id": item_id, "quantidade": 1},
        access_token=token,
        tenant_id="x",
        user_id="x",
        empresa_ids=[EMPRESA],
    )
    print("add ok=", add.ok, "msg=", add.message)
    assert add.ok, add.message

    # falso positivo check
    fake = _truthful_fallback(
        [
            {"tool": "abrir_pedido", "ok": True, "data": ped.data},
            {"tool": "adicionar_item_pedido", "ok": False, "message": "falhou"},
        ],
        wants_item=True,
    )
    assert "Não consegui adicionar" in fake or "não" in fake.lower()
    print("truthful:", fake)
    print("SMOKE_OK")


if __name__ == "__main__":
    # carrega .env se existir
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    asyncio.run(main())
