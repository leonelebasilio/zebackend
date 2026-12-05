"""Smoke E2E Etapa 3 — requer SMOKE_EMAIL / SMOKE_PASSWORD no ambiente."""

from __future__ import annotations

import json
import os
import sys

import httpx

BASE = os.getenv("BACKEND_URL", "http://127.0.0.1:8000").rstrip("/")
SUPABASE = os.environ["SUPABASE_URL"].rstrip("/")
ANON = os.environ["SUPABASE_ANON_KEY"]
EMAIL = os.getenv("SMOKE_EMAIL", "")
PASSWORD = os.getenv("SMOKE_PASSWORD", "")


def login() -> str:
    if not EMAIL or not PASSWORD:
        raise SystemExit("Defina SMOKE_EMAIL e SMOKE_PASSWORD")
    resp = httpx.post(
        f"{SUPABASE}/auth/v1/token?grant_type=password",
        headers={"apikey": ANON, "Content-Type": "application/json"},
        json={"email": EMAIL, "password": PASSWORD},
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()["access_token"]


def main() -> None:
    health = httpx.get(f"{BASE}/health", timeout=10)
    health.raise_for_status()
    print("health", health.json())

    token = login()
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    bal = httpx.get(f"{BASE}/api/v1/billing/balance", headers=headers, timeout=30)
    bal.raise_for_status()
    print("balance", bal.json())

    # chat leitura
    with httpx.stream(
        "POST",
        f"{BASE}/api/v1/chat/stream",
        headers=headers,
        json={"message": "liste pedidos abertos", "domain": "vendas"},
        timeout=120,
    ) as stream:
        events = []
        for line in stream.iter_lines():
            if line:
                events.append(line)
        print("chat_lines", len(events))
        print("\n".join(events[:20]))

    # mutação HITL
    pending_id = None
    with httpx.stream(
        "POST",
        f"{BASE}/api/v1/chat/stream",
        headers=headers,
        json={
            "message": "cancele o pedido 00000000-0000-0000-0000-000000000001",
            "domain": "vendas",
        },
        timeout=120,
    ) as stream:
        buf = []
        for line in stream.iter_lines():
            buf.append(line)
            if line.startswith("data:"):
                try:
                    data = json.loads(line[5:].strip())
                    pending_id = data.get("pending_action_id") or data.get("id") or pending_id
                except json.JSONDecodeError:
                    pass
        print("cancel_events", len(buf))

    approvals = httpx.get(f"{BASE}/api/v1/approvals?status=pending", headers=headers, timeout=30)
    approvals.raise_for_status()
    items = approvals.json()
    print("pending_count", len(items))
    if items and not pending_id:
        pending_id = items[0]["id"]

    if pending_id:
        # rejeita o fake uuid para não quebrar pedidos reais no smoke automático
        rej = httpx.post(
            f"{BASE}/api/v1/approvals/{pending_id}/reject",
            headers=headers,
            json={"note": "smoke e2e — pedido fictício"},
            timeout=30,
        )
        print("reject", rej.status_code, rej.text[:200])
    else:
        print("no pending action created")

    bal2 = httpx.get(f"{BASE}/api/v1/billing/balance", headers=headers, timeout=30)
    print("balance_after", bal2.json())
    print("SMOKE_OK")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001
        print("SMOKE_FAIL", exc, file=sys.stderr)
        raise
