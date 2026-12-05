# Cobertura RPC → Agente

Espelho das RPCs usadas em `zefrontend/src/api/vendas.ts` e `financeiro.ts`.

| Domínio | Tools no agente | Mutações HITL |
| --- | ---: | ---: |
| Vendas | 55 | ~37 |
| Financeiro | 24 | ~13 |

Leituras executam na hora; escritas criam `agent_pending_actions` e rodam na aprovação com o JWT do aprovador (`tool_name` = nome da RPC).

Objetivo: tudo que o frontend faz em Vendas/Financeiro pode ser pedido no chat ou na voz natural.
