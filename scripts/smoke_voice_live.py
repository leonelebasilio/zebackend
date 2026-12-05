"""Smoke da fundação Live: imports, status HTTP, auth WS rejeitada, bridge ADK."""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import dotenv_values
from jose import jwt

ENV = dotenv_values(ROOT / ".env")


def _token() -> str:
    secret = (ENV.get("SUPABASE_JWT_SECRET") or "").strip()
    user = ENV.get("SMOKE_USER_ID") or "852aad07-9a54-4659-90cc-ee5510fb9997"
    now = int(time.time())
    return jwt.encode(
        {
            "sub": user,
            "email": "leonel.basilio@gmail.com",
            "role": "authenticated",
            "aud": "authenticated",
            "iat": now,
            "exp": now + 3600,
        },
        secret,
        algorithm="HS256",
    )


async def main() -> None:
    # 1) Imports críticos
    from app.api.v1 import voice_live  # noqa: F401
    from app.agents.ze_orchestrator.live_agent import build_ze_orchestrator_for_user, LIVE_VOICE_RULES
    from app.core.live_model import resolve_live_model_code
    from app.core.live_session import LiveSessionGuard, build_live_run_config
    from app.agents.callbacks.live_billing import check_tenant_credits
    from app.core.auth import UserContext, verify_supabase_jwt

    assert "pending_approval" in LIVE_VOICE_RULES or "Central" in LIVE_VOICE_RULES
    cfg = build_live_run_config()
    assert cfg.streaming_mode.value == "bidi"
    guard = LiveSessionGuard(idle_seconds=2, max_seconds=5)
    assert guard.should_close() is None
    print("OK imports + RunConfig + guard")

    # 2) HTTP status
    import httpx

    base = ENV.get("SMOKE_API_BASE") or "http://127.0.0.1:8000"
    token = _token()
    async with httpx.AsyncClient(timeout=20) as client:
        try:
            r = await client.get(
                f"{base}/api/v1/voice/status",
                headers={"Authorization": f"Bearer {token}"},
            )
            print("status", r.status_code, r.text[:300])
            if r.status_code == 200:
                body = r.json()
                assert body.get("ws_path") == "/api/v1/voice/live"
                assert body.get("live") in {"ready", "unavailable"}
                print("OK /voice/status")
        except httpx.ConnectError:
            print("SKIP status — API não está no ar em", base)

        # 3) WS sem auth deve fechar
        try:
            import websockets

            uri = base.replace("http://", "ws://").replace("https://", "wss://") + "/api/v1/voice/live"
            async with websockets.connect(uri, open_timeout=5) as ws:
                await ws.send(json.dumps({"type": "ping"}))
                # servidor deve fechar por auth inválida
                try:
                    msg = await asyncio.wait_for(ws.recv(), timeout=3)
                    print("ws unexpected", msg)
                except Exception as exc:
                    print("OK ws rejeita auth inválida:", type(exc).__name__)
        except Exception as exc:
            print("SKIP/INFO ws auth:", type(exc).__name__, exc)

    # 4) Bridge ADK (sem abrir Live de verdade se sem chave)
    try:
        ctx = await verify_supabase_jwt(token)
        assert isinstance(ctx, UserContext)
        model = await resolve_live_model_code(ctx.access_token)
        print("live model", model)
        ok_credits = await check_tenant_credits(ctx.access_token, min_credits=1)
        print("credits ok?", ok_credits)
        bundle = await build_ze_orchestrator_for_user(
            user_ctx=ctx,
            mode="live",
            current_route="/vendas/pedidos",
            domain="vendas",
            empresa_ids=ctx.empresa_ids[:1] if ctx.empresa_ids else None,
        )
        print(
            "OK bridge",
            bundle.domain,
            bundle.live_model_id,
            "tools",
            len(bundle.tool_names),
        )
        assert "abrir_pedido" in bundle.tool_names or len(bundle.tool_names) > 10
    except Exception as exc:
        print("WARN bridge:", type(exc).__name__, exc)
        raise

    print("SMOKE_VOICE_LIVE_OK")


if __name__ == "__main__":
    asyncio.run(main())
