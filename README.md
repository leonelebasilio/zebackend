# Zé Agente — Backend (FastAPI + Google ADK)

API de agentes sobre o mesmo Supabase do [zefrontend](https://github.com/leonelebasilio/zefrontend).
Regras de negócio ficam nas RPCs; o Python orquestra chat, HITL, créditos e Storage.

## Rodar local

```powershell
cd C:\Users\leone\zebackend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
# preencha SUPABASE_* e GEMINI_API_KEY
uvicorn app.main:app --reload --port 8000
```

- Docs: http://localhost:8000/docs
- Health: `GET /health`
- Conversa ao vivo: `WS /api/v1/voice/live` (auth no 1º frame JSON; PCM 16 kHz → 24 kHz). Spec: `docs/REALTIME_VOICE_LIVE.md`.
- Em proxy (Cloudflare/Render), permita WebSocket e idle ≥ 90s; o cliente envia `ping` a cada 20s.

## Contrato com o frontend

O FE envia `Authorization: Bearer <access_token>` do Supabase Auth em `/api/v1/*`.
ERP continua em `supabase.rpc` direto; agente/aprovações/créditos passam por este backend.

Ver `docs/PLAN_ZE_AGENTE.md` e `docs/REALTIME_VOICE_LIVE.md`.
