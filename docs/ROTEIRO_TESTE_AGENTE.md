# Roteiro de teste — Zé Agente (fluxo principal)

Pré-requisitos: Vite (`:5173`), uvicorn (`:8000`), `.env` com `GEMINI_API_KEY` e Supabase, escopo **Padaria**, usuário com módulo Agente.

## 0. Saúde

1. `GET http://localhost:8000/health` → `ok: true`, `gemini_configured: true`.
2. Login no FE → menu **Agente** e **Suporte** visíveis.

## 1. Chat — leitura (linguagem natural)

1. Agente → Chat. Escopo = Padaria.
2. `olá, o que você consegue fazer?` → texto em português (sem JSON).
3. `quantos pedidos tem aberto agora?` → lista/resumo legível.
4. `busque no catálogo pão` (ou item da Padaria) → nomes/preços em texto.
5. `liste clientes` → resposta natural.
6. Confirme que **não** aparece blob JSON na bolha.
7. Recarregue a página: a conversa deve reaparecer na lista à esquerda.
8. **Nova conversa** cria thread limpa; a anterior permanece no histórico.
9. Hint de anexos visível sob o campo (imagens, PDF, TXT…).
10. **Falar**: grave → texto transcrito. Com **Voz ligada**, a resposta é lida em áudio.

## 2. Chat — mutação HITL

1. Pegue um UUID de pedido aberto (na resposta ou em Vendas → Pedidos).
2. `cancele o pedido <uuid> motivo teste agente`.
3. Deve aparecer card/aviso de **pendente** + item em **Aprovações**.
4. Em Aprovações → **Aprovar**.
5. Vendas → Pedidos deve atualizar sozinho (ou após breve refresh) com status cancelado.
6. Saldo em **Créditos** deve ter debitado turnos.

## 3. Aprovações — rejeitar

1. Peça outro cancelamento/desconto.
2. Em Aprovações → **Rejeitar**.
3. Pedido permanece inalterado.

## 4. Agendamentos

1. Agente → Agendamentos.
2. Crie um agendamento com `run_at` daqui a 1–2 minutos (cancelar/concluir pedido de teste).
3. Aguarde o worker (~30s) **ou** clique **Processar vencidos**.
4. Surge pending em Aprovações; aprove e confira o pedido.

## 5. Multimodal (anexo)

1. No Chat, **Anexar** um `.txt` com “produto;preco”.
2. Prévia aparece no chat (trecho do texto).
3. Anexe uma imagem pequena → thumb/prévia meta.

## 6. Config / Conhecimento / Créditos

1. Config: salve uma regra de negócio curta + modelo Hydrogen.
2. Conhecimento: envie um `.txt` de política; no chat `o que diz o manual sobre cancelamento?`.
3. Créditos: confira saldo, modelos selecionáveis e últimos débitos.

## 7. Financeiro no chat (Etapa 6)

1. `como está o fluxo de caixa deste mês?` ou `resumo financeiro do painel`.
2. Resposta em português com dados (ou erro de permissão/escopo claro).

## 8. Atendimento / Voz (contrato)

1. `como está o módulo de atendimento?` → explica que a fila ainda vem.
2. `GET /api/v1/voice/status` (Bearer) → `tts: contract_ready`.

## 9. Suporte / Manual

1. Ajuda → Suporte → Manual do Agente.
2. Confira TOC, tools e links para Chat/Aprovações.

## Checklist rápido

| Função | OK? |
| --- | --- |
| listar_pedidos | |
| obter_pedido | |
| buscar_catalogo | |
| listar_clientes | |
| resumo_vendas | |
| buscar_base_conhecimento | |
| abrir_pedido (HITL) | |
| aplicar_desconto (HITL) | |
| concluir_pedido (HITL) | |
| cancelar_pedido (HITL) | |
| agendamento → pending | |
| anexo prévia | |
| resumo financeiro / fluxo / DRE | |
| créditos / config | |
