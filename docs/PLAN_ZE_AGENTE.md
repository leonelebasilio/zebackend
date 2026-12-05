# Plano Mestre — Zé Agente (Backend + Frontend)

## Visão

- **Frontend:** [zefrontend](https://github.com/leonelebasilio/zefrontend) — React + Supabase RPCs.
- **Backend:** [zebackend](https://github.com/leonelebasilio/zebackend) — FastAPI + Google ADK + Pydantic v2.
- **Banco:** mesmo Supabase do frontend. Zero SQL solto de negócio; tools chamam RPCs com JWT do usuário.
- **tenant_id** = `conta_id` do ERP.

## Integração

- ERP (vendas/financeiro): FE → `supabase.rpc` direto.
- Agente/aprovações/créditos/knowledge/schedules: FE → `VITE_BACKEND_URL` + Bearer JWT → FastAPI → RPCs/Storage.

## Roadmap

| Etapa | Conteúdo | Marco |
| --- | --- | --- |
| 1 | Fundação SaaS (auth, créditos, storage) | Incluída |
| 2 | Prompts 3 camadas + RAG MVP | Incluída |
| 3 | Chat vendas + HITL + Central de Aprovações | **E2E parcial** |
| 4 | Agendamentos | **Em implementação** |
| 5 | Multimodal / anexos | Pós-3 (stubs) |
| 6 | Voz + financeiro/atendimento ativos | Pós-3 (stubs) |

## Critério Etapa 3 E2E

1. Login FE com JWT Supabase.
2. Chat: leitura via RPC (ex.: listar pedidos).
3. Mutação → `agent_pending_actions` + card/Central.
4. Aprovar → RPC executada; telas de vendas atualizam.
5. Créditos debitados / bloqueio se saldo zero.

## API (`/api/v1`)

| Grupo | Rotas |
| --- | --- |
| Chat | `POST /chat/sessions`, `POST /chat/stream` (SSE) |
| Aprovações | `GET /approvals`, `POST /approvals/{id}/approve\|reject` |
| Billing | `GET /billing/balance`, `/models`, `/usage`, `POST /billing/grant` |
| Knowledge | `GET /knowledge/docs`, `POST /upload`, `POST /search`, `GET\|PUT /config` |
| Schedules | `GET/POST /schedules`, `DELETE /schedules/{id}`, `GET .../runs`, `POST /schedules/process-due` |

## Stubs Etapas 4–6

### Etapa 4 — Agendamentos
- Tabelas: `agent_scheduled_actions`, `agent_scheduled_runs` (já no schema)
- RPCs: `agent_listar_schedules`, `agent_criar_schedule`, `agent_excluir_schedule`, `agent_listar_schedule_runs`, `agent_process_due_schedules` (service_role)
- Rotas: `GET/POST /schedules`, `DELETE /schedules/{id}`, `GET .../runs`, `POST /process-due`
- Worker: loop 30s no lifespan → cria `agent_pending_actions` (HITL) ao vencer `run_at`
- Payload: `{ tool_name, summary, rpc: {p_*}, args }`
- Cron recorrente completo: iteração seguinte (MVP desativa após o disparo)

### Etapa 5 — Multimodal
- Buckets: `ze-chat-attachments`, `ze-generated-exports`
- Contrato futuro: upload assinado → extração PDF/foto → `agent_pending_actions` de importação

### Etapa 6 — Voz + módulos
- Domínios stub: `app/agents/domains/financeiro`, `atendimento` (`status: stub`)
- Gemini Live / TTS: ativar após E2E vendas

## Domínios

- **vendas** (ativo): tools de leitura imediata + mutações HITL espelhando `src/api/vendas.ts`
- **financeiro / atendimento**: bundles stub prontos para ativação

## Modelos (padrão)

- **Default custo-benefício:** `gemini-4-hydrogen` (Gemini 4 Hydrogen) — recomendado para agentes.
- Alternativas de chat selecionáveis: `gemini-4-neon`, `gemini-4-carbon`, `gemini-3.5-flash-lite`, `gemini-2.5-flash-lite`.
- Catálogo também inclui embedding, decision, live/transcribe, imagem/vídeo/música (não selecionáveis no chat; etapas 2/5/6).
