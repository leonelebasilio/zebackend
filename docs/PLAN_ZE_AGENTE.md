# Plano Mestre — Zé Agente (Backend + Frontend)

## Visão

- **Frontend:** [zefrontend](https://github.com/leonelebasilio/zefrontend) — React + Supabase RPCs.
- **Backend:** [zebackend](https://github.com/leonelebasilio/zebackend) — FastAPI + Google ADK + Pydantic v2.
- **Banco:** mesmo Supabase do frontend. Zero SQL solto de negócio; tools chamam RPCs com JWT do usuário.
- **tenant_id** = `conta_id` do ERP.

## Integração

- ERP (vendas/financeiro): FE → `supabase.rpc` direto.
- Agente/aprovações/créditos/knowledge/schedules/anexos/voz: FE → `VITE_BACKEND_URL` + Bearer JWT → FastAPI → RPCs/Storage.

## Roadmap

| Etapa | Conteúdo | Marco |
| --- | --- | --- |
| 1 | Fundação SaaS (auth, créditos, storage) | Incluída |
| 2 | Prompts 3 camadas + RAG MVP | Incluída |
| 3 | Chat vendas + HITL + Central de Aprovações | Incluída (resposta em linguagem natural) |
| 4 | Agendamentos | Incluída |
| 5 | Multimodal / anexos | Incluída (upload + prévia) |
| 6 | Voz + financeiro/atendimento | Incluída (TTS contrato + leituras financeiras) |

## Critério Etapa 3 E2E

1. Login FE com JWT Supabase.
2. Chat: leitura via RPC (ex.: listar pedidos) → resposta **em português**, nunca JSON bruto na bolha.
3. Mutação → `agent_pending_actions` + card/Central.
4. Aprovar → RPC executada; telas de vendas atualizam (`ze:mutation`).
5. Créditos debitados / bloqueio se saldo zero.

### Contrato de chat (importante)

- SSE: `status` | `token` (texto natural) | `pending_action` | `tool_result` (interno) | `done` | `error`
- O FE **não** renderiza `tool_result` / JSON de tools; só `token` + cards de pending.
- Narração Gemini após tools é **parte do plano**, não um desvio.

## API (`/api/v1`)

| Grupo | Rotas |
| --- | --- |
| Chat | `POST/GET /chat/sessions`, `GET/DELETE .../messages`, `POST /chat/stream` (SSE + persistência) |
| Aprovações | `GET /approvals`, `POST /approvals/{id}/approve\|reject` |
| Billing | `GET /billing/balance`, `/models`, `/usage`, `POST /billing/grant` |
| Knowledge | `GET /knowledge/docs`, `POST /upload`, `POST /search`, `GET\|PUT /config` |
| Schedules | `GET/POST /schedules`, `DELETE /schedules/{id}`, `GET .../runs`, `POST /process-due` |
| Attachments | `POST /attachments/upload` |
| Voice | `GET /voice/status`, `POST /voice/transcribe`, `POST /voice/tts`, `POST /voice/live/session` |

## Etapas 4–6 (detalhe)

### Etapa 4 — Agendamentos
- RPCs + worker 30s → pending HITL ao vencer `run_at`
- FE: `/app/agente/agendamentos`

### Etapa 5 — Multimodal
- Bucket `ze-chat-attachments`
- Upload via BE (service_role) + prévia (texto/imagem) no chat
- Importação estruturada completa (PDF→itens) evolui sobre este contrato

### Etapa 6 — Voz + módulos
- Financeiro: tools de leitura (painel, fluxo, DRE, títulos)
- Atendimento: contrato ativo, sem tools de fila ainda
- Voz: STT Gemini (`/voice/transcribe`) + TTS Gemini ou fallback do navegador; modo push-to-talk no chat
- Histórico: `agent_chat_messages` + listagem de sessões no FE

## Domínios

- **vendas** (ativo): leitura + mutações HITL
- **financeiro** (ativo leitura): roteado por palavras-chave no chat
- **atendimento** (contrato): explica estado do módulo

## Modelos (padrão)

- **Default:** `gemini-4-hydrogen`
- Alternativas: Neon, Carbon, Flash-Lite, etc.
