# Especificação Técnica: Conversação em Tempo Real (Gemini Live API + Google ADK)

## 1. Visão Geral

A conversação por voz em tempo real do Zé Agente opera como uma ponte bidirecional de baixa latência entre o navegador e a Gemini Live API, orquestrada pelo Google ADK (`runner.run_live()`) no backend FastAPI.

Fluxo:

1. **Frontend**: captura o microfone via AudioWorklet (PCM 16-bit, 16 kHz, mono) e envia chunks contínuos por WebSocket.
2. **Backend**: valida o JWT do Supabase, verifica saldo de créditos, monta o `ze_orchestrator` com tools filtradas por RBAC e abre uma sessão Live (`LiveRequestQueue` + `runner.run_live()`).
3. **Gemini Live API**: processa áudio nativamente (sem STT/TTS separado), executa function calling nas tools do ADK e devolve áudio em streaming (PCM 16-bit, 24 kHz) + transcrições.
4. **Barge-in**: se o usuário falar enquanto o Zé responde, o modelo interrompe e o backend envia `interrupted` para o frontend limpar o buffer de reprodução.

**Modelo Live**: nunca fixar o identificador no código. Usar `GEMINI_LIVE_MODEL` (env) ou `ai_models_catalog` (modalidade live).

## 2. Contrato de Áudio e WebSocket

| Direção | Formato | Sample Rate | Canais |
|---------|--------|-------------|--------|
| Upstream (mic → backend) | PCM 16-bit LE | 16000 Hz | mono |
| Downstream (backend → speaker) | PCM 16-bit LE | 24000 Hz | mono |

Áudio em frames **binários**; controle/transcrição em frames **JSON**.

### Cliente → Backend

- `{"type":"auth","token":"<jwt>","session_id":"<uuid>","current_route":"/vendas/...","empresa_ids":[]}` (primeiro frame)
- `{"type":"end_turn"}`
- `{"type":"ping"}` (a cada ~20s)
- `{"type":"text","text":"..."}` (opcional, texto na mesma sessão)

### Backend → Cliente

- `{"type":"ready","session_id":"...","voice_name":"Aoede","character_name":"Zé","kickoff_text":"...","language_code":"pt-BR"}`
- `{"type":"transcript","role":"user"|"assistant","text":"...","is_final":true}`
- `{"type":"interrupted"}`
- `{"type":"tool_status","agent":"vendas","message":"..."}`
- `{"type":"approval_required","action_id":"...","summary":"..."}`
- `{"type":"credits_exhausted","message":"..."}`
- `{"type":"error","code":"...","message":"..."}`
- `{"type":"pong"}`

Endpoint: `WS /api/v1/voice/live`

## 3. Backend

Arquivos:

- `app/api/v1/voice_live.py` — WebSocket
- `app/core/live_session.py` — RunConfig, idle 90s, cap 15 min
- `app/agents/callbacks/live_billing.py` — débito `channel=voice_live`
- `app/agents/ze_orchestrator/live_agent.py` — `build_ze_orchestrator_for_user`
- Config por empresa: RPC `agent_obter_live_config` / `agent_salvar_live_config` (`agent_live_config_empresa`)
  — `voice_name`, `character_name`, `persona_text`, `greeting_text`, `language_code`.
  HTTP: `GET/PUT /api/v1/knowledge/live-config`, lista de vozes em `/knowledge/live-voices`.
  A voz entra no `RunConfig.speech_config`; personagem/saudação no prompt + kickoff do `ready`.

## 4. HITL e créditos

- Mutações sensíveis / cancelar pedido: pending + `approval_required` no WS; o Zé narra que o botão está na tela.
- Pedido abrir/itens/desconto/pagamento/concluir: executam na hora (regra de produto).
- Debitar a cada `usage_metadata`; idle 90s; máximo 15 min por chamada.
- Transcrições persistem na mesma `session_id` do chat texto.

## 5. Frontend

- AudioWorklet PCM 16 kHz + player 24 kHz com flush em `interrupted`
- Botão **Conversa ao Vivo**; PTT/texto como fallback
