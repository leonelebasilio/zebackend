# Roteiro de teste — Zé Agente (Padaria · CNPJ 87.598.798/7654-34)

Pré-requisitos: Vite (`:5173`), uvicorn (`:8000`), `.env` com `GEMINI_API_KEY` e Supabase, escopo **Padaria (CNPJ 87.598.798/7654-34)** no topo do app, usuário com módulo Agente.

Catálogo útil da Padaria (exemplos reais):

| Item | Código | Preço |
| --- | --- | ---: |
| Café expresso | PAD-0017 | R$ 6,00 |
| Café com leite | PAD-0016 | R$ 7,50 |
| Pão de queijo (un) | PAD-0043 | R$ 3,50 |
| Água mineral (conferir nome exato no catálogo) | — | — |

Comandas de exemplo: **15–22** (use uma **livre**; se estiver ocupada, o Zé deve **reutilizar** o pedido aberto).

---

## A) Plano básico (smoke · ~10–15 min)

Objetivo: garantir que Chat, Live e o layout novo não quebraram o fluxo principal.

### A0. Saúde

1. `GET http://127.0.0.1:8000/health` → `ok: true`, `gemini_configured: true`.
2. FE em http://localhost:5173 → login → escopo **Padaria**.
3. Abrir **Agente → Chat**. Confirme: histórico à esquerda, compositor embaixo com **Anexar**, **Áudio**, **Ligar para o Zé** e **Enviar** (sem painel verde no topo).

### A1. Chat — leitura

| # | Prompt | Esperado |
| --- | --- | --- |
| 1 | `olá, tudo bem?` | Saudação curta, sem listar clientes sozinho |
| 2 | `quantos pedidos tem aberto agora?` | Resumo legível (números/comandas), sem JSON bruto |
| 3 | `mostre o resumo de vendas de hoje` | Texto + (opcional) gráfico `ze-chart` |

### A2. Chat — escrita direta (comanda + item por nome)

| # | Prompt | Esperado |
| --- | --- | --- |
| 4 | `abrir comanda 20 e inserir um café expresso` | Abre (ou reutiliza) pedido na 20 e adiciona **1× Café expresso (PAD-0017)** — **uma vez só** |
| 5 | Conferir em **Vendas → Comandas / Painel** | Pedido atualizado via `ze:mutation` (sem refresh manual longo) |

### A3. Live — telefone no compositor

| # | Passo | Esperado |
| --- | --- | --- |
| 6 | Clicar **Ligar para o Zé** | Barra inferior: “Chamando Zé…”, toque; **não** some o campo de texto |
| 7 | Falar **antes** de atender | Aviso âmbar pedindo para aguardar; áudio não sobe |
| 8 | Após “Na linha, pode falar”: `abre a comanda 21 e coloca um pão de queijo` | Pedido na 21 com **Pão de queijo (un)** (não o combo) |
| 9 | **Desligar** | Volta aos botões Anexar / Áudio / Ligar |

### A4. Checklist rápido do básico

- [ ] Layout: Ligar + estado da ligação no compositor
- [ ] Chat leitura (pedidos / resumo)
- [ ] Chat escrita por **nome** (café expresso)
- [ ] Live ringing + aviso de fala antecipada
- [ ] Live escrita (comanda + item)
- [ ] Escopo Padaria selecionado (sem pedir “selecione a empresa” com escopo certo)

---

## B) Plano completo (Padaria · exemplos reais)

Objetivo: cobrir leitura, escrita, HITL, anexos/RAG, sessões e Live com frases reais da Padaria.

### B1. Chat — leitura e orientação

| # | Prompt | Tools / resultado esperado |
| --- | --- | --- |
| 1 | `olá, tudo bem?` | Sem `listar_clientes` automático |
| 2 | `quais pedidos estão abertos agora e em quais mesas ou comandas?` | `listar_pedidos` |
| 3 | `mostre o resumo de vendas de hoje e os produtos mais vendidos em gráfico` | `resumo_vendas` + bloco `ze-chart` na UI |
| 4 | `busque a cliente Maria` | `listar_clientes(texto="Maria")` + próximo passo sugerido |
| 5 | `procure no catálogo café` | `buscar_catalogo` / `listar_catalogo` com Café expresso, Café com leite, combos |

### B2. Chat — PDV por nome e por código

| # | Prompt | Esperado |
| --- | --- | --- |
| 6 | `abrir comanda 22 e inserir um café expresso` | `listar_comandas` → `abrir_pedido` (se livre) → `adicionar_item_pedido` com PAD-0017 |
| 7 | `na comanda 22 adiciona mais um café com leite` | Reutiliza pedido; adiciona PAD-0016 **sem** abrir de novo |
| 8 | `na comanda 22 coloca 2xPAD-0043` | Adiciona 2× Pão de queijo (un) pelo código |
| 9 | `junte o pedido #X no pedido #Y` (dois abertos) | **Somente** `mesclar_pedidos` (igual botão Juntar / F10) |

### B3. Chat — HITL inline

| # | Prompt | Esperado |
| --- | --- | --- |
| 10 | `cancele o pedido #<numero ou uuid> motivo teste roteiro` | Cartão **Confirmação necessária** no chat |
| 11 | Clicar **Aprovar agora** | Status Aprovada + telas de Vendas atualizam (`ze:mutation`, source approvals) |
| 12 | (Opcional) outra ação HITL: cadastro de produto via texto | Cartão no chat; rejeitar não grava |

### B4. Anexos + RAG

| # | Passo | Esperado |
| --- | --- | --- |
| 13 | **Anexar** foto de cardápio + `cadastre os produtos deste cardápio` | Análise multimodal → proposta(s) `salvar_item_catalogo` HITL |
| 14 | Anexar `.txt`/`.md`, marcar **Salvar também na base de conhecimento** e enviar | Indexação; depois `o que a base diz sobre …?` usa `buscar_base_conhecimento` |
| 15 | No cartão do anexo: **Salvar na base de conhecimento** | Badge “Na base…” |

### B5. Sessões (histórico)

| # | Passo | Esperado |
| --- | --- | --- |
| 16 | Após 1ª mensagem do usuário | Título sugerido automaticamente |
| 17 | Menu **⋯** → Renomear | Título atualiza |
| 18 | **⋯** → Sugerir título | Novo título pelo assunto |
| 19 | **⋯** → Excluir | Soft delete; some da lista; histórico de auditoria preservado |
| 20 | Busca no histórico | Filtra por título |

### B6. Live — completo

| # | Passo | Esperado |
| --- | --- | --- |
| 21 | **Ligar para o Zé** | Ringing no compositor; escopo Padaria já aplicado (UUID, não slug/CNPJ) |
| 22 | Falar cedo | Aviso + bloqueio de PCM |
| 23 | Por voz: `abre a comanda 24 e coloca um café expresso` | Mesmo resultado do chat |
| 24 | **Anexar** durante a ligação | Arquivo sobe no turno Live |
| 25 | Pedir cancelamento HITL por voz | Cartão na tela; aprovar sem sair da ligação |
| 26 | Silenciar microfone → falar → reativar | Status “Microfone silenciado” / volta a ouvir |
| 27 | **Desligar** | Estado idle; controles de áudio/ligar voltam |

### B7. Regressões conhecidas (não aceitar)

| Sintoma | Causa típica | OK quando |
| --- | --- | --- |
| “Selecione a empresa no topo…” com Padaria já escolhida | `empresa_ids` vazio ou slug inventado pelo modelo | Tools usam UUID do escopo |
| “Pedido aberto, mas o item não entrou” pedindo só PAD-… | Recuperação só lia SKU | Aceita nome (`café expresso`) e grava |
| Item duplicado no mesmo turno | Recuperação + Gemini | Entra **1×** |
| “Combo pão de queijo + suco” no lugar de “pão de queijo” | Match frouxo no catálogo | Prefere **Pão de queijo (un)** |
| Painel verde enorme no topo do Chat | Layout antigo | Ligação só no compositor |

### B8. Matriz de tools (marcar)

| Função | Tipo | OK? |
| --- | --- | --- |
| `listar_pedidos` / `obter_pedido` / `buscar_pedidos` | read | |
| `buscar_catalogo` / `listar_catalogo` / `listar_mais_vendidos` | read | |
| `listar_clientes(texto)` (sob demanda) | read | |
| `resumo_vendas` + `ze-chart` | read | |
| `buscar_base_conhecimento` | read / RAG | |
| `abrir_pedido` / `adicionar_item_pedido` / `definir_cliente_pedido` | write | |
| `mesclar_pedidos` (Juntar) | write | |
| `aplicar_desconto` / `registrar_pagamento` / `concluir_pedido` | write | |
| `cancelar_pedido` / `salvar_item_catalogo` / `salvar_cliente` | HITL | |
| Anexo cardápio → catálogo | multimodal + HITL | |
| Anexo → RAG sob pedido | RAG | |
| Live (ringing, fala antecipada, tools, anexo) | Live | |
| Renomear / sugerir título / soft-delete sessão | Sessões | |

---

## C) Evidência automatizada (dev)

No backend, com token do usuário Padaria:

```bash
# parser nome/SKU
python scripts/_tmp_unit_line_items.py   # ou testes equivalentes

# chat natural (empresa UUID Padaria)
# prompt: "abrir comanda N e inserir um café expresso"
# espera: tool_result adicionar_item_pedido ok=true
```

Validado em 15–16/12/2026 (America/Sao_Paulo): tools diretas + chat SSE com comanda 20/21 após correção de recuperação por nome e escopo UUID no Live/Chat.
