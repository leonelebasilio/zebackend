# Roteiro de teste — Zé Agente (Padaria · CNPJ 87.598.798/7654-34)

Pré-requisitos: Vite (`:5173`), uvicorn (`:8000`), `.env` com `GEMINI_API_KEY` e Supabase, escopo **Padaria (CNPJ 87.598.798/7654-34)**, usuário com módulo Agente.

## 0. Saúde

1. `GET http://localhost:8000/health` → `ok: true`, `gemini_configured: true`.
2. Login no FE → menu **Agente** e **Suporte** visíveis.

## 1. Chat — leitura, orientação e cliente por nome sob demanda

1. Agente → Chat. Escopo = Padaria.
2. `olá, tudo bem?` → saudação natural sem listar clientes automaticamente.
3. `quantos pedidos tem aberto agora?` → resumo legível (sem JSON bruto).
4. `mostre o resumo de vendas de hoje em gráfico` → resposta com gráfico `ze-chart` renderizado.
5. `busque a cliente Maria` → `listar_clientes(texto="Maria")` com sugestão do próximo passo.
6. Histórico à esquerda: confirme título sugerido automaticamente, edite o título inline (`Pencil`), teste busca por título e exclua uma conversa teste (`Trash2` → modal de confirmação de soft delete).

## 2. Chat — mutação direta vs HITL inline

1. **Direta (sem HITL):** `abra um pedido na comanda livre e inclua 1 pão de queijo` → executa na hora e atualiza Painel/Mesas/Comandas via `ze:mutation`.
2. **Juntar pedido:** `junte o pedido #X no pedido #Y` → usa `mesclar_pedidos` (igual botão Juntar / F10 em Vender).
3. **HITL inline:** `cancele o pedido #X motivo teste` → aparece cartão de aprovação **no próprio chat** com botões **Aprovar agora** e **Rejeitar**.
4. Clique **Aprovar agora** no chat → status muda para Aprovada e as telas de Vendas atualizam via `ze:mutation`.

## 3. Anexos — cardápio → catálogo (HITL) e RAG sob pedido

1. No Chat, clique **Anexar** e selecione uma foto de cardápio (`.png`/`.jpg`/`.webp`).
2. Escreva `cadastre os produtos deste cardápio` e envie → Zé analisa a imagem e propõe `salvar_item_catalogo` (HITL) para aprovação no chat.
3. Anexe um `.txt`/`.md`/imagem de política interna, marque **Salvar também na base de conhecimento (RAG)** (ou clique **Salvar na base RAG** no cartão do anexo) e pergunte depois sobre o conteúdo → `buscar_base_conhecimento` retorna os trechos indexados.

## 4. Live — experiência de telefone

1. Clique em **Ligar para o Zé** (ícone telefone).
2. Enquanto toca (`Chamando Zé…`), fale algo antes de atender → microfone NÃO envia áudio prematuro e aparece aviso na tela pedindo para aguardar.
3. Quando atender e terminar a saudação (`Na linha — pode falar`), teste:
   - Consultar pedidos/comandas e adicionar item por voz.
   - Clicar em **Anexar na ligação** e enviar uma foto/arquivo.
   - Pedir uma ação HITL (ex.: cancelar pedido) → cartão aparece na tela e pode ser aprovado/rejeitado sem sair da ligação.

## Checklist rápido

| Função | Tipo | OK? |
| --- | --- | --- |
| `listar_pedidos` / `obter_pedido` / `buscar_pedidos` | read | |
| `buscar_catalogo` / `listar_mais_vendidos` | read | |
| `listar_clientes(texto)` (sob demanda) | read | |
| `resumo_vendas` + bloco `ze-chart` | read | |
| `buscar_base_conhecimento` (RAG chunks) | read | |
| `abrir_pedido` / `adicionar_item_pedido` / `definir_cliente_pedido` | write direto | |
| `mesclar_pedidos` (Juntar) | write direto | |
| `aplicar_desconto` / `registrar_pagamento` / `concluir_pedido` | write direto | |
| `cancelar_pedido` / `salvar_item_catalogo` / `salvar_cliente` | HITL (inline + Central) | |
| Anexo foto cardápio → proposta catálogo | multimodal + HITL | |
| Anexo → RAG sob pedido (`from-attachment`) | RAG | |
| Live telefone (ringing, fala antecipada, 55 tools, anexo) | Live | |
| Renomear / sugerir título / soft-delete sessão | Sessões | |
