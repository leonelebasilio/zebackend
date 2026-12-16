# Cobertura RPC → Agente (Chat + Live + RAG)

Espelho das RPCs usadas em `zefrontend/src/api/vendas.ts` e `financeiro.ts`.

| Domínio | Tools no catálogo | Leitura | Escrita direta | HITL (aprovação) | Live (voz) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Vendas | 55 | 18 | 14 | 23 | 55 (100% derivado do catálogo) |
| Financeiro | 24 | 11 | 0 | 13 | 5 (leituras principais) |
| Atendimento | 0 | 0 | 0 | 0 | Contrato ativo (fila em construção) |

## Regras operacionais de Vendas

- **Escrita direta (14 tools):** criação e alteração operacional de pedido (`abrir_pedido`, `definir_cliente_pedido`, `adicionar_item_pedido`, `alterar_item_pedido`, `remover_item_pedido`, `aplicar_desconto`, `registrar_pagamento`, `estornar_pagamento`, `enviar_itens_preparo`, `concluir_pedido`, `mesclar_pedidos`, `definir_comandas_pedido`, `transferir_pedido_mesa`, `transferir_pedido_comanda`).
- **Juntar pedido:** espelha o botão **Juntar (F10)** da tela Vender (`PdvVinculos.tsx`) usando exclusivamente `mesclar_pedidos`. O nome legado `transferir_pedido` foi removido.
- **Cliente por nome:** usa `listar_clientes(texto)` (sem RPC extra) somente no início se citado ou quando a fala exigir localizar/vincular cliente, seguido de `definir_cliente_pedido`.
- **HITL (23 tools):** `cancelar_pedido` + cadastros/alterações de catálogo, clientes, mesas/comandas/ambientes, caixa e configuração de vendas. Aprovação pode ser feita **inline no Chat/Live** ou na **Central de Aprovações** — sempre executando a RPC com o JWT do aprovador.
- **RAG (`buscar_base_conhecimento`):** consulta chunks reais gravados via `agent_salvar_chunks_doc` (upload em Conhecimento ou anexos do chat/Live quando o usuário pedir para guardar na base).

## Padrão para novos módulos (Financeiro, Atendimento e futuros)

1. Criar `app/agents/domains/<modulo>/{catalog,prompt,tools,agent}.py` espelhando as RPCs do FE (`src/api/<modulo>.ts`).
2. Derivar `LIVE_<MODULO>_TOOLS` diretamente do catálogo do módulo em `live_agent.py` e preencher `TOOL_STATUS_PT`.
3. Exportar o espelho de documentação no FE com `python scripts/export_doc_tools.py` e sincronizar `src/pages/app/documentacao/content/prompts.ts`.

## Revisão de segurança

- **JWT obrigatório + RPC-only:** todas as tools chamam PostgREST RPC com o JWT do usuário; sem acesso direto a tabelas de domínio pelo agente/FE.
- **Soft delete:** exclusões de domínio e de sessões/mensagens (`agent_excluir_sessao`) usam `deleted_at` / `deleted_by`.
- **Anexos:** bucket privado `ze-chat-attachments` com MIME allowlist, limite 10 MB, sanitização de nome e validação estrita de prefixo `{tenant_id}/` antes de qualquer download; `service_role` restrita ao backend.
- **Prompt & UI:** `business_rules` e `<personagem_live>` nunca sobrescrevem regras técnicas/segurança; respostas ricas no chat sanitizam HTML por allowlist (sem scripts) e só renderizam gráficos `ze-chart` de schema validado.
