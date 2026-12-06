"""Gera tools-examples.ts (campos de resposta, exemplo Padaria, comandos)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.agents.domains.financeiro.catalog import FINANCEIRO_CATALOG  # noqa: E402
from app.agents.domains.vendas.catalog import VENDAS_CATALOG  # noqa: E402

PADARIA_ID = "aa0e8ddc-84f1-4e62-80f1-fcbe570990b0"
PEDIDO_ID = "b1c2d3e4-0001-4000-8000-000000000101"
ITEM_ID = "b1c2d3e4-0002-4000-8000-000000000201"
CLIENTE_ID = "b1c2d3e4-0003-4000-8000-000000000301"
COMANDA_ID = "b1c2d3e4-0004-4000-8000-000000000401"
MESA_ID = "b1c2d3e4-0005-4000-8000-000000000501"
CAIXA_ID = "b1c2d3e4-0006-4000-8000-000000000601"
CAT_ITEM = "b1c2d3e4-0007-4000-8000-000000000701"
TITULO_ID = "b1c2d3e4-0008-4000-8000-000000000801"
CONTA_FIN = "b1c2d3e4-0009-4000-8000-000000000901"
CATEG_FIN = "b1c2d3e4-000a-4000-8000-000000000a01"
PENDING_ID = "c0ffeeee-0001-4000-8000-000000000001"

ENV_OK = {"ok": True, "message": None}
ENV_HITL = {
    "ok": True,
    "message": "Ação pendente de aprovação: …",
    "pending_action": {
        "id": PENDING_ID,
        "tool_name": "{tool}",
        "action_summary": "Resumo amigável da ação na Padaria",
        "status": "pending",
        "agent_domain": "vendas",
    },
}


def dumps(obj: object) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2)


def hitl(tool: str, summary: str, domain: str = "vendas") -> dict:
    return {
        "ok": True,
        "message": f"Ação pendente de aprovação: {summary}",
        "pending_action": {
            "id": PENDING_ID,
            "tool_name": tool,
            "action_summary": summary,
            "status": "pending",
            "agent_domain": domain,
            "payload_json": {"empresa_id": PADARIA_ID},
        },
        "data": None,
    }


EXAMPLES: dict[str, dict] = {}

# ----- vendas leitura -----
EXAMPLES["obter_config_vendas"] = {
    "responseFields": [
        "empresa_id",
        "segmento",
        "taxa_servico_percent",
        "desconto_max_operador_percent",
        "exige_caixa",
        "exige_caixa_pedido",
        "permite_venda_sem_estoque",
        "permite_venda_sem_mesa_comanda",
        "permite_mesclar_pedidos",
        "ocupacao_demorada_minutos",
    ],
    "exampleResponse": dumps(
        {
            **ENV_OK,
            "data": {
                "empresa_id": PADARIA_ID,
                "segmento": "mesas",
                "taxa_servico_percent": 10,
                "desconto_max_operador_percent": 5,
                "exige_caixa": True,
                "exige_caixa_pedido": False,
                "permite_venda_sem_estoque": True,
                "permite_venda_sem_mesa_comanda": True,
                "permite_mesclar_pedidos": False,
                "ocupacao_demorada_minutos": 90,
            },
        }
    ),
    "commandExamples": [
        "mostre a configuração de vendas da Padaria",
        "qual o desconto máximo do operador na Padaria?",
    ],
}

EXAMPLES["listar_catalogo"] = {
    "responseFields": [
        "categorias[].id",
        "categorias[].nome",
        "itens[].id",
        "itens[].nome",
        "itens[].codigo_interno",
        "itens[].preco",
        "itens[].tipo",
        "itens[].categoria_id",
    ],
    "exampleResponse": dumps(
        {
            **ENV_OK,
            "data": {
                "categorias": [{"id": "…", "nome": "Pães", "empresa_id": PADARIA_ID}],
                "itens": [
                    {
                        "id": CAT_ITEM,
                        "nome": "Pão francês",
                        "codigo_interno": "PAD-0001",
                        "preco": 0.85,
                        "tipo": "produto",
                        "empresa_id": PADARIA_ID,
                    }
                ],
            },
        }
    ),
    "commandExamples": [
        "liste o catálogo da Padaria",
        "mostre todos os produtos da Padaria",
    ],
}

EXAMPLES["buscar_catalogo"] = {
    "responseFields": ["itens[].id", "itens[].nome", "itens[].codigo_interno", "itens[].preco", "itens[].tipo"],
    "exampleResponse": dumps(
        {
            **ENV_OK,
            "data": [
                {
                    "id": CAT_ITEM,
                    "nome": "Pão de queijo",
                    "codigo_interno": "PAD-0036",
                    "preco": 4.5,
                    "tipo": "produto",
                    "empresa_id": PADARIA_ID,
                }
            ],
        }
    ),
    "commandExamples": [
        "busque no catálogo da Padaria pão de queijo",
        "procure o item PAD-0036 na Padaria",
    ],
}

EXAMPLES["listar_mais_vendidos"] = {
    "responseFields": ["[].item_id", "[].nome", "[].quantidade", "[].total"],
    "exampleResponse": dumps(
        {
            **ENV_OK,
            "data": [
                {"item_id": CAT_ITEM, "nome": "Pão francês", "quantidade": 120, "total": 102.0},
                {"item_id": "…", "nome": "Café", "quantidade": 80, "total": 640.0},
            ],
        }
    ),
    "commandExamples": ["quais os mais vendidos da Padaria?", "top produtos da Padaria"],
}

EXAMPLES["listar_clientes"] = {
    "responseFields": ["[].id", "[].nome", "[].telefone", "[].email", "[].empresa_id"],
    "exampleResponse": dumps(
        {
            **ENV_OK,
            "data": [
                {
                    "id": CLIENTE_ID,
                    "nome": "Maria Silva",
                    "telefone": "11999990001",
                    "email": "maria@email.com",
                    "empresa_id": PADARIA_ID,
                }
            ],
        }
    ),
    "commandExamples": ["liste clientes da Padaria", "busque cliente Maria na Padaria"],
}

EXAMPLES["obter_cliente"] = {
    "responseFields": ["id", "nome", "telefone", "email", "documento", "endereco", "empresa_id"],
    "exampleResponse": dumps(
        {
            **ENV_OK,
            "data": {
                "id": CLIENTE_ID,
                "nome": "Maria Silva",
                "telefone": "11999990001",
                "email": "maria@email.com",
                "documento": "12345678901",
                "empresa_id": PADARIA_ID,
            },
        }
    ),
    "commandExamples": [f"detalhe o cliente {CLIENTE_ID}", "mostre a ficha da Maria na Padaria"],
}

EXAMPLES["listar_comentarios_cliente"] = {
    "responseFields": ["[].id", "[].texto", "[].created_at", "[].cliente_id"],
    "exampleResponse": dumps(
        {
            **ENV_OK,
            "data": [{"id": "…", "cliente_id": CLIENTE_ID, "texto": "Prefere pão sem gergelim", "created_at": "2026-12-01T10:00:00-03:00"}],
        }
    ),
    "commandExamples": ["liste comentários do cliente Maria na Padaria"],
}

EXAMPLES["listar_mesas"] = {
    "responseFields": [
        "ambientes[].id",
        "ambientes[].nome",
        "mesas[].id",
        "mesas[].nome",
        "mesas[].status",
        "mesas[].pedido_id",
        "mesas[].ocupacao_minutos",
    ],
    "exampleResponse": dumps(
        {
            **ENV_OK,
            "data": {
                "ambientes": [{"id": "…", "nome": "Salão", "empresa_id": PADARIA_ID}],
                "mesas": [
                    {
                        "id": MESA_ID,
                        "nome": "Mesa 3",
                        "status": "ocupada",
                        "pedido_id": PEDIDO_ID,
                        "ocupacao_minutos": 25,
                        "empresa_id": PADARIA_ID,
                    }
                ],
            },
        }
    ),
    "commandExamples": ["liste as mesas da Padaria", "como está o mapa de mesas da Padaria?"],
}

EXAMPLES["listar_comandas"] = {
    "responseFields": ["[].id", "[].numero", "[].status", "[].pedido_id", "[].mesa_id", "[].empresa_id"],
    "exampleResponse": dumps(
        {
            **ENV_OK,
            "data": [
                {
                    "id": COMANDA_ID,
                    "numero": 12,
                    "status": "livre",
                    "pedido_id": None,
                    "mesa_id": None,
                    "empresa_id": PADARIA_ID,
                }
            ],
        }
    ),
    "commandExamples": ["liste as comandas da Padaria", "quais comandas estão livres na Padaria?"],
}

EXAMPLES["listar_pedidos"] = {
    "responseFields": [
        "[].id",
        "[].numero",
        "[].status",
        "[].total",
        "[].subtotal",
        "[].desconto",
        "[].cliente_id",
        "[].mesa_nome",
        "[].comanda_numero",
        "[].aberto_em",
    ],
    "exampleResponse": dumps(
        {
            **ENV_OK,
            "data": [
                {
                    "id": PEDIDO_ID,
                    "numero": 1042,
                    "status": "aberto",
                    "total": 28.5,
                    "subtotal": 28.5,
                    "desconto": 0,
                    "mesa_nome": "Mesa 3",
                    "comanda_numero": 12,
                    "empresa_id": PADARIA_ID,
                    "aberto_em": "2026-12-06T08:15:00-03:00",
                }
            ],
        }
    ),
    "commandExamples": [
        "liste pedidos abertos da Padaria",
        "quantos pedidos abertos tem na Padaria?",
    ],
}

EXAMPLES["buscar_pedidos"] = {
    "responseFields": ["[].id", "[].numero", "[].status", "[].total", "[].mesa_nome", "[].cliente_nome"],
    "exampleResponse": dumps(
        {
            **ENV_OK,
            "data": [
                {
                    "id": PEDIDO_ID,
                    "numero": 1042,
                    "status": "aberto",
                    "total": 28.5,
                    "mesa_nome": "Mesa 3",
                    "cliente_nome": "Maria Silva",
                }
            ],
        }
    ),
    "commandExamples": ["busque o pedido da mesa 3 na Padaria", "procure pedido Maria na Padaria"],
}

EXAMPLES["obter_pedido"] = {
    "responseFields": [
        "id",
        "numero",
        "status",
        "total",
        "itens[].id",
        "itens[].nome",
        "itens[].quantidade",
        "itens[].preco_unitario",
        "pagamentos[].forma",
        "pagamentos[].valor",
        "mesa_nome",
        "comanda_numero",
    ],
    "exampleResponse": dumps(
        {
            **ENV_OK,
            "data": {
                "id": PEDIDO_ID,
                "numero": 1042,
                "status": "aberto",
                "total": 28.5,
                "empresa_id": PADARIA_ID,
                "mesa_nome": "Mesa 3",
                "comanda_numero": 12,
                "itens": [
                    {
                        "id": ITEM_ID,
                        "nome": "Pão de queijo",
                        "quantidade": 2,
                        "preco_unitario": 4.5,
                        "total": 9.0,
                    }
                ],
                "pagamentos": [],
            },
        }
    ),
    "commandExamples": [f"detalhe o pedido {PEDIDO_ID}", "mostre o pedido 1042 da Padaria"],
}

EXAMPLES["listar_operadores_vendas"] = {
    "responseFields": ["[].user_id", "[].nome", "[].email"],
    "exampleResponse": dumps(
        {**ENV_OK, "data": [{"user_id": "…", "nome": "João Operador", "email": "joao@padaria.local"}]}
    ),
    "commandExamples": ["liste operadores de vendas da Padaria"],
}

EXAMPLES["obter_caixa"] = {
    "responseFields": ["id", "status", "saldo_abertura", "aberto_em", "empresa_id", "operador_id"],
    "exampleResponse": dumps(
        {
            **ENV_OK,
            "data": {
                "id": CAIXA_ID,
                "status": "aberto",
                "saldo_abertura": 100.0,
                "empresa_id": PADARIA_ID,
                "aberto_em": "2026-12-06T07:00:00-03:00",
            },
        }
    ),
    "commandExamples": ["como está o caixa da Padaria?", "há caixa aberto na Padaria?"],
}

EXAMPLES["listar_caixas"] = {
    "responseFields": ["[].id", "[].status", "[].saldo_abertura", "[].aberto_em", "[].fechado_em"],
    "exampleResponse": dumps(
        {
            **ENV_OK,
            "data": [
                {
                    "id": CAIXA_ID,
                    "status": "aberto",
                    "saldo_abertura": 100.0,
                    "aberto_em": "2026-12-06T07:00:00-03:00",
                    "fechado_em": None,
                }
            ],
        }
    ),
    "commandExamples": ["liste os caixas da Padaria"],
}

EXAMPLES["obter_caixa_detalhe"] = {
    "responseFields": [
        "caixa.id",
        "caixa.status",
        "movimentos[].tipo",
        "movimentos[].valor",
        "movimentos[].motivo",
        "totais",
    ],
    "exampleResponse": dumps(
        {
            **ENV_OK,
            "data": {
                "caixa": {"id": CAIXA_ID, "status": "aberto", "saldo_abertura": 100.0},
                "movimentos": [{"tipo": "suprimento", "valor": 50.0, "motivo": "troco"}],
                "totais": {"entradas": 50.0, "saidas": 0.0},
            },
        }
    ),
    "commandExamples": [f"detalhe o caixa {CAIXA_ID} da Padaria"],
}

EXAMPLES["resumo_vendas"] = {
    "responseFields": ["periodo", "faturamento", "ticket_medio", "qtd_pedidos", "por_forma_pagamento"],
    "exampleResponse": dumps(
        {
            **ENV_OK,
            "data": {
                "periodo": "hoje",
                "faturamento": 1850.4,
                "ticket_medio": 32.1,
                "qtd_pedidos": 58,
                "empresa_id": PADARIA_ID,
            },
        }
    ),
    "commandExamples": ["resumo de vendas de hoje na Padaria", "faturamento da Padaria hoje"],
}

EXAMPLES["buscar_base_conhecimento"] = {
    "responseFields": ["[].titulo", "[].trecho", "[].score", "[].doc_id"],
    "exampleResponse": dumps(
        {
            **ENV_OK,
            "data": [
                {
                    "titulo": "Política de cancelamento Padaria",
                    "trecho": "Cancelamentos após o preparo exigem gerente…",
                    "score": 0.82,
                }
            ],
        }
    ),
    "commandExamples": ["busque na base de conhecimento política de cancelamento"],
}

# ----- vendas write / hitl with shared patterns -----
WRITE_PEDIDO = {
    "abrir_pedido": (
        ["id", "numero", "status", "empresa_id", "comanda_id", "mesa_id", "total"],
        {
            "id": PEDIDO_ID,
            "numero": 1043,
            "status": "aberto",
            "empresa_id": PADARIA_ID,
            "comanda_id": COMANDA_ID,
            "total": 0,
        },
        ["abra um pedido na comanda 12 da Padaria", "abra pedido na mesa 3 da Padaria"],
    ),
    "definir_cliente_pedido": (
        ["id", "cliente_id", "status"],
        {"id": PEDIDO_ID, "cliente_id": CLIENTE_ID, "status": "aberto"},
        [f"vincule o cliente Maria ao pedido {PEDIDO_ID} na Padaria"],
    ),
    "transferir_pedido_mesa": (
        ["id", "mesa_id", "mesa_nome"],
        {"id": PEDIDO_ID, "mesa_id": MESA_ID, "mesa_nome": "Mesa 5"},
        [f"transfira o pedido {PEDIDO_ID} para a mesa 5 da Padaria"],
    ),
    "definir_comandas_pedido": (
        ["id", "comanda_ids"],
        {"id": PEDIDO_ID, "comanda_ids": [COMANDA_ID]},
        [f"associe a comanda 12 ao pedido {PEDIDO_ID}"],
    ),
    "transferir_pedido_comanda": (
        ["id", "comanda_id", "comanda_numero"],
        {"id": PEDIDO_ID, "comanda_id": COMANDA_ID, "comanda_numero": 15},
        [f"transfira o pedido {PEDIDO_ID} para a comanda 15"],
    ),
    "mesclar_pedidos": (
        ["pedido_destino_id", "pedidos_origem", "total"],
        {"pedido_destino_id": PEDIDO_ID, "pedidos_origem": ["…"], "total": 55.0},
        ["mescle o pedido A no pedido B da Padaria"],
    ),
    "adicionar_item_pedido": (
        ["pedido_id", "item_id", "nome", "quantidade", "total"],
        {
            "pedido_id": PEDIDO_ID,
            "item_id": ITEM_ID,
            "nome": "Pão de queijo",
            "quantidade": 2,
            "total": 9.0,
        },
        [
            "adicione 2 pães de queijo na comanda 12 da Padaria",
            f"adicione o item PAD-0036 qtd 2 no pedido {PEDIDO_ID}",
        ],
    ),
    "alterar_item_pedido": (
        ["item_id", "quantidade", "observacao"],
        {"item_id": ITEM_ID, "quantidade": 3, "observacao": "bem assado"},
        [f"altere a quantidade do item {ITEM_ID} para 3"],
    ),
    "remover_item_pedido": (
        ["ok", "item_id"],
        {"ok": True, "item_id": ITEM_ID},
        [f"remova o item {ITEM_ID} do pedido {PEDIDO_ID}"],
    ),
    "aplicar_desconto": (
        ["id", "desconto", "motivo_desconto", "total"],
        {"id": PEDIDO_ID, "desconto": 5.0, "motivo_desconto": "cortesia", "total": 23.5},
        [f"aplique R$ 5 de desconto no pedido {PEDIDO_ID} motivo cortesia"],
    ),
    "registrar_pagamento": (
        ["pagamento_id", "pedido_id", "forma", "valor"],
        {"pagamento_id": "…", "pedido_id": PEDIDO_ID, "forma": "pix", "valor": 23.5},
        [f"registre pagamento pix de R$ 23,50 no pedido {PEDIDO_ID}"],
    ),
    "estornar_pagamento": (
        ["pagamento_id", "estornado"],
        {"pagamento_id": "…", "estornado": True},
        ["estorne o pagamento … do pedido da Padaria"],
    ),
    "enviar_itens_preparo": (
        ["pedido_id", "itens_enviados"],
        {"pedido_id": PEDIDO_ID, "itens_enviados": [ITEM_ID]},
        [f"envie os itens do pedido {PEDIDO_ID} para o preparo"],
    ),
    "concluir_pedido": (
        ["id", "status", "fechado_em", "total"],
        {
            "id": PEDIDO_ID,
            "status": "concluido",
            "fechado_em": "2026-12-06T09:00:00-03:00",
            "total": 23.5,
        },
        [f"conclua o pedido {PEDIDO_ID} da Padaria"],
    ),
}

for name, (fields, data, cmds) in WRITE_PEDIDO.items():
    EXAMPLES[name] = {
        "responseFields": fields,
        "exampleResponse": dumps({**ENV_OK, "data": data}),
        "commandExamples": cmds,
    }

EXAMPLES["cancelar_pedido"] = {
    "responseFields": [
        "pending_action.id",
        "pending_action.tool_name",
        "pending_action.action_summary",
        "pending_action.status",
        "message",
    ],
    "exampleResponse": dumps(hitl("cancelar_pedido", f"Cancelar pedido {PEDIDO_ID} na Padaria — cliente desistiu")),
    "commandExamples": [f"cancele o pedido {PEDIDO_ID} motivo cliente desistiu"],
}

HITL_VENDAS = {
    "salvar_config_vendas": (
        "Salvar config de vendas da Padaria (desconto máx 10%)",
        ["salve desconto máximo de 10% na config de vendas da Padaria"],
    ),
    "salvar_categoria_catalogo": (
        "Salvar categoria Pães na Padaria",
        ["crie a categoria Pães no catálogo da Padaria"],
    ),
    "excluir_categoria_catalogo": (
        "Excluir categoria … da Padaria",
        ["exclua a categoria Pães da Padaria"],
    ),
    "salvar_item_catalogo": (
        "Salvar item Café R$ 8 na Padaria",
        ["cadastre o produto Café a R$ 8 na Padaria"],
    ),
    "excluir_item_catalogo": (
        "Excluir item PAD-0036 da Padaria",
        ["exclua o item PAD-0036 da Padaria"],
    ),
    "salvar_cliente": (
        "Salvar cliente Maria Silva na Padaria",
        ["cadastre o cliente Maria telefone 11999990001 na Padaria"],
    ),
    "excluir_cliente": (
        "Excluir cliente Maria da Padaria",
        ["exclua o cliente Maria da Padaria"],
    ),
    "salvar_comentario_cliente": (
        "Comentário no cliente Maria",
        ["adicione comentário 'sem gergelim' no cliente Maria"],
    ),
    "excluir_comentario_cliente": (
        "Excluir comentário do cliente",
        ["remova o comentário … do cliente Maria"],
    ),
    "criar_comandas_faixa": (
        "Criar comandas 1–20 na Padaria",
        ["crie comandas de 1 a 20 na Padaria"],
    ),
    "criar_mesas_faixa": (
        "Criar 5 mesas na Padaria",
        ["crie 5 mesas no salão da Padaria"],
    ),
    "excluir_comanda": ("Excluir comanda 99 da Padaria", ["exclua a comanda 99 da Padaria"]),
    "salvar_ambiente": ("Salvar ambiente Salão na Padaria", ["crie o ambiente Salão na Padaria"]),
    "excluir_ambiente": ("Excluir ambiente …", ["exclua o ambiente Varanda da Padaria"]),
    "salvar_mesa": ("Salvar Mesa 10 na Padaria", ["cadastre a mesa 10 na Padaria"]),
    "excluir_mesa": ("Excluir Mesa 10", ["exclua a mesa 10 da Padaria"]),
    "vincular_mesa_comanda": (
        "Vincular mesa 3 à comanda 12",
        ["vincule a mesa 3 à comanda 12 na Padaria"],
    ),
    "desvincular_mesa_comanda": (
        "Desvincular mesa/comanda",
        ["desvincule a comanda 12 da mesa 3"],
    ),
    "abrir_caixa": (
        "Abrir caixa da Padaria com R$ 100",
        ["abra o caixa da Padaria com R$ 100"],
    ),
    "lancar_movimento_caixa": (
        "Sangria R$ 50 no caixa da Padaria",
        ["faça sangria de R$ 50 motivo troco no caixa da Padaria"],
    ),
    "conferir_caixa_pagamento": (
        "Conferir pagamento no caixa",
        ["confira o pagamento pix no caixa da Padaria"],
    ),
    "fechar_caixa": (
        "Fechar caixa da Padaria",
        ["feche o caixa da Padaria com saldo contado R$ 350"],
    ),
}

for name, (summary, cmds) in HITL_VENDAS.items():
    EXAMPLES[name] = {
        "responseFields": [
            "pending_action.id",
            "pending_action.tool_name",
            "pending_action.action_summary",
            "pending_action.status",
            "pending_action.payload_json",
            "message",
        ],
        "exampleResponse": dumps(hitl(name, summary)),
        "commandExamples": cmds,
    }

# ----- financeiro -----
EXAMPLES["obter_config_financeiro"] = {
    "responseFields": [
        "empresa_id",
        "conta_id",
        "debito_dias",
        "credito_dias_parcela",
        "taxa_debito_percent",
        "taxa_credito_percent",
    ],
    "exampleResponse": dumps(
        {
            **ENV_OK,
            "data": {
                "empresa_id": PADARIA_ID,
                "debito_dias": 1,
                "credito_dias_parcela": 30,
                "taxa_debito_percent": 1.5,
                "taxa_credito_percent": 3.2,
            },
        }
    ),
    "commandExamples": ["mostre a configuração financeira da Padaria"],
}

EXAMPLES["listar_contas_financeiras"] = {
    "responseFields": ["[].id", "[].nome", "[].tipo", "[].saldo"],
    "exampleResponse": dumps(
        {
            **ENV_OK,
            "data": [{"id": CONTA_FIN, "nome": "Caixa Padaria", "tipo": "caixa", "saldo": 1200.0}],
        }
    ),
    "commandExamples": ["liste as contas financeiras da Padaria"],
}

EXAMPLES["listar_categorias_financeiras"] = {
    "responseFields": ["[].id", "[].nome", "[].tipo", "[].codigo"],
    "exampleResponse": dumps(
        {
            **ENV_OK,
            "data": [{"id": CATEG_FIN, "nome": "Fornecedores", "tipo": "despesa", "codigo": "2.1"}],
        }
    ),
    "commandExamples": ["liste o plano de contas da Padaria"],
}

EXAMPLES["listar_titulos_receber"] = {
    "responseFields": ["[].id", "[].descricao", "[].valor", "[].vencimento", "[].status", "[].cliente_nome"],
    "exampleResponse": dumps(
        {
            **ENV_OK,
            "data": [
                {
                    "id": TITULO_ID,
                    "descricao": "Fiado Maria",
                    "valor": 45.0,
                    "vencimento": "2026-12-10",
                    "status": "aberto",
                    "cliente_nome": "Maria Silva",
                }
            ],
        }
    ),
    "commandExamples": ["liste títulos a receber da Padaria", "o que a Padaria tem a receber?"],
}

EXAMPLES["obter_titulo_receber"] = {
    "responseFields": ["id", "descricao", "valor", "vencimento", "status", "liquidacoes"],
    "exampleResponse": dumps(
        {
            **ENV_OK,
            "data": {
                "id": TITULO_ID,
                "descricao": "Fiado Maria",
                "valor": 45.0,
                "status": "aberto",
                "liquidacoes": [],
            },
        }
    ),
    "commandExamples": [f"detalhe o título a receber {TITULO_ID}"],
}

EXAMPLES["listar_titulos_pagar"] = {
    "responseFields": ["[].id", "[].descricao", "[].valor", "[].vencimento", "[].status", "[].fornecedor"],
    "exampleResponse": dumps(
        {
            **ENV_OK,
            "data": [
                {
                    "id": "…",
                    "descricao": "Farinha Moinho Sul",
                    "valor": 800.0,
                    "vencimento": "2026-12-15",
                    "status": "aberto",
                }
            ],
        }
    ),
    "commandExamples": ["liste contas a pagar da Padaria"],
}

EXAMPLES["obter_titulo_pagar"] = {
    "responseFields": ["id", "descricao", "valor", "vencimento", "status", "liquidacoes"],
    "exampleResponse": dumps(
        {
            **ENV_OK,
            "data": {"id": "…", "descricao": "Farinha Moinho Sul", "valor": 800.0, "status": "aberto"},
        }
    ),
    "commandExamples": ["detalhe o título a pagar da farinha na Padaria"],
}

EXAMPLES["resumo_financeiro_painel"] = {
    "responseFields": ["a_receber", "a_pagar", "saldo_contas", "periodo"],
    "exampleResponse": dumps(
        {
            **ENV_OK,
            "data": {"a_receber": 450.0, "a_pagar": 1200.0, "saldo_contas": 3200.0, "periodo": "mês"},
        }
    ),
    "commandExamples": ["como está o painel financeiro da Padaria?"],
}

EXAMPLES["resumo_fluxo_caixa"] = {
    "responseFields": ["entradas", "saidas", "saldo", "series[].data", "series[].valor"],
    "exampleResponse": dumps(
        {
            **ENV_OK,
            "data": {
                "entradas": 1850.4,
                "saidas": 900.0,
                "saldo": 950.4,
                "series": [{"data": "2026-12-06", "valor": 950.4}],
            },
        }
    ),
    "commandExamples": ["mostre o fluxo de caixa deste mês na Padaria"],
}

EXAMPLES["resumo_dre"] = {
    "responseFields": ["receita", "custos", "despesas", "resultado", "periodo"],
    "exampleResponse": dumps(
        {
            **ENV_OK,
            "data": {
                "receita": 52000.0,
                "custos": 18000.0,
                "despesas": 12000.0,
                "resultado": 22000.0,
                "periodo": "2026-11",
            },
        }
    ),
    "commandExamples": ["mostre o DRE da Padaria"],
}

HITL_FIN = {
    "salvar_config_financeiro": "Salvar prazos/taxas financeiras da Padaria",
    "salvar_conta_financeira": "Salvar conta Caixa Padaria",
    "excluir_conta_financeira": "Excluir conta financeira …",
    "salvar_categoria_financeira": "Salvar categoria Fornecedores",
    "excluir_categoria_financeira": "Excluir categoria …",
    "aplicar_categorias_sugeridas": "Aplicar categorias sugeridas na Padaria",
    "salvar_titulo_receber": "Criar título a receber Fiado Maria R$ 45",
    "cancelar_titulo_receber": "Cancelar título a receber …",
    "liquidar_titulo_receber": "Liquidar título a receber Maria",
    "estornar_liquidacao_receber": "Estornar liquidação a receber …",
    "salvar_titulo_pagar": "Criar título a pagar Farinha R$ 800",
    "cancelar_titulo_pagar": "Cancelar título a pagar …",
    "liquidar_titulo_pagar": "Liquidar título a pagar Farinha",
    "estornar_liquidacao_pagar": "Estornar liquidação a pagar …",
}

CMDS_FIN = {
    "salvar_config_financeiro": ["salve débito D+1 e crédito 30 dias na Padaria"],
    "salvar_conta_financeira": ["crie a conta Caixa Padaria"],
    "excluir_conta_financeira": ["exclua a conta financeira … da Padaria"],
    "salvar_categoria_financeira": ["crie a categoria Fornecedores no financeiro da Padaria"],
    "excluir_categoria_financeira": ["exclua a categoria …"],
    "aplicar_categorias_sugeridas": ["aplique as categorias sugeridas na Padaria"],
    "salvar_titulo_receber": ["crie um título a receber de R$ 45 da Maria vencendo dia 10 na Padaria"],
    "cancelar_titulo_receber": ["cancele o título a receber …"],
    "liquidar_titulo_receber": ["liquide o título a receber da Maria na Padaria"],
    "estornar_liquidacao_receber": ["estorne a liquidação do título …"],
    "salvar_titulo_pagar": ["crie um título a pagar de R$ 800 da farinha vencendo dia 15"],
    "cancelar_titulo_pagar": ["cancele o título a pagar …"],
    "liquidar_titulo_pagar": ["liquide o título a pagar da farinha"],
    "estornar_liquidacao_pagar": ["estorne a liquidação a pagar …"],
}

for name, summary in HITL_FIN.items():
    EXAMPLES[name] = {
        "responseFields": [
            "pending_action.id",
            "pending_action.tool_name",
            "pending_action.action_summary",
            "pending_action.status",
            "message",
        ],
        "exampleResponse": dumps(hitl(name, summary, domain="financeiro")),
        "commandExamples": CMDS_FIN[name],
    }

# Defaults for any missing tool
ALL = list(VENDAS_CATALOG) + list(FINANCEIRO_CATALOG)
for t in ALL:
    name = t["name"]
    if name in EXAMPLES:
        continue
    kind = t["kind"]
    if kind == "hitl":
        EXAMPLES[name] = {
            "responseFields": [
                "pending_action.id",
                "pending_action.tool_name",
                "pending_action.action_summary",
                "pending_action.status",
                "message",
            ],
            "exampleResponse": dumps(hitl(name, f"Ação {name} na Padaria", domain=t.get("domain", "vendas") if False else ("financeiro" if name in HITL_FIN else "vendas"))),
            "commandExamples": [f"execute {name} na Padaria"],
        }
    else:
        EXAMPLES[name] = {
            "responseFields": ["data", "ok", "message"],
            "exampleResponse": dumps({**ENV_OK, "data": {"empresa_id": PADARIA_ID, "resultado": "…"}}),
            "commandExamples": [f"use {name} na Padaria"],
        }

out_path = Path(r"c:\Users\leone\Ze Agente\src\pages\app\documentacao\content\tools-examples.ts")
header = """/** Exemplos de resposta e comandos — empresa Padaria (seed). */

export type DocToolExample = {
  responseFields: string[]
  exampleResponse: string
  commandExamples: string[]
}

export const PADARIA_EMPRESA_ID = '%s'
export const PADARIA_NOME = 'Padaria'

export const TOOL_EXAMPLES: Record<string, DocToolExample> = 
""" % PADARIA_ID

body = header + json.dumps(EXAMPLES, ensure_ascii=False, indent=2) + "\n"
out_path.write_text(body, encoding="utf-8")
print(f"wrote {len(EXAMPLES)} examples -> {out_path}")
missing = [t["name"] for t in ALL if t["name"] not in EXAMPLES]
print("missing", missing)
