"""Catálogo completo de tools de Vendas = RPCs de src/api/vendas.ts."""

from __future__ import annotations

from typing import Any, Callable

PayloadBuilder = Callable[[dict[str, Any]], dict[str, Any]]


def _p(args: dict[str, Any], **keys: str) -> dict[str, Any]:
    """Mapeia chaves amigáveis → p_*. Sempre envia as chaves mapeadas (null ok) p/ PostgREST."""
    out: dict[str, Any] = {}
    for src, dest in keys.items():
        if src in args:
            out[dest] = args[src]
        elif dest in args:
            out[dest] = args[dest]
        else:
            out[dest] = None
    # preserva extras já no formato p_*
    for k, v in args.items():
        if k.startswith("p_") and k not in out:
            out[k] = v
    return out


def _identity(args: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in args.items() if k.startswith("p_") or True}


# rpc_name, kind: read|hitl, description, parameters schema, payload builder
VENDAS_CATALOG: list[dict[str, Any]] = [
    # ----- leituras -----
    {
        "name": "obter_config_vendas",
        "kind": "read",
        "description": "Lê configuração de vendas da empresa (taxas, desconto máx, regras de caixa/mesa).",
        "parameters": {"type": "object", "properties": {"empresa_id": {"type": "string"}}, "required": ["empresa_id"]},
        "payload": lambda a: _p(a, empresa_id="p_empresa_id"),
    },
    {
        "name": "listar_catalogo",
        "kind": "read",
        "description": "Lista catálogo completo (itens e categorias) das empresas do escopo.",
        "parameters": {"type": "object", "properties": {"empresa_ids": {"type": "array", "items": {"type": "string"}}}},
        "payload": lambda a: _p(a, empresa_ids="p_empresa_ids"),
    },
    {
        "name": "buscar_catalogo",
        "kind": "read",
        "description": "Busca itens do catálogo por texto/tipo.",
        "parameters": {
            "type": "object",
            "properties": {
                "empresa_id": {"type": "string"},
                "texto": {"type": "string"},
                "tipo": {"type": "string"},
            },
            "required": ["empresa_id"],
        },
        "payload": lambda a: _p(a, empresa_id="p_empresa_id", texto="p_texto", tipo="p_tipo"),
    },
    {
        "name": "listar_mais_vendidos",
        "kind": "read",
        "description": "Lista os itens mais vendidos da empresa.",
        "parameters": {"type": "object", "properties": {"empresa_id": {"type": "string"}}, "required": ["empresa_id"]},
        "payload": lambda a: {**_p(a, empresa_id="p_empresa_id"), "p_limite": a.get("limite", 8)},
    },
    {
        "name": "listar_clientes",
        "kind": "read",
        "description": (
            "Lista ou busca clientes do escopo por nome, telefone, email ou Instagram usando `texto`. "
            "Chame somente no início se o usuário citar um cliente ou quando a conversa exigir localizar/vincular cliente."
        ),
        "parameters": {"type": "object", "properties": {"texto": {"type": "string"}, "empresa_ids": {"type": "array", "items": {"type": "string"}}}},
        "payload": lambda a: _p(a, empresa_ids="p_empresa_ids", texto="p_texto"),
    },
    {
        "name": "obter_cliente",
        "kind": "read",
        "description": "Detalha a ficha completa de um cliente pelo UUID (resolva o UUID antes com listar_clientes).",
        "parameters": {"type": "object", "properties": {"cliente_id": {"type": "string"}, "id": {"type": "string"}}, "required": []},
        "payload": lambda a: {"p_id": a.get("cliente_id") or a.get("id") or a.get("p_id")},
    },
    {
        "name": "listar_comentarios_cliente",
        "kind": "read",
        "description": "Lista comentários de um cliente.",
        "parameters": {"type": "object", "properties": {"cliente_id": {"type": "string"}}, "required": ["cliente_id"]},
        "payload": lambda a: _p(a, cliente_id="p_cliente_id"),
    },
    {
        "name": "listar_mesas",
        "kind": "read",
        "description": "Lista mapa de mesas/ambientes das empresas do escopo.",
        "parameters": {"type": "object", "properties": {"empresa_ids": {"type": "array", "items": {"type": "string"}}}},
        "payload": lambda a: _p(a, empresa_ids="p_empresa_ids"),
    },
    {
        "name": "listar_comandas",
        "kind": "read",
        "description": "Lista comandas das empresas do escopo.",
        "parameters": {"type": "object", "properties": {"empresa_ids": {"type": "array", "items": {"type": "string"}}}},
        "payload": lambda a: _p(a, empresa_ids="p_empresa_ids"),
    },
    {
        "name": "listar_pedidos",
        "kind": "read",
        "description": "Lista pedidos (filtro status/limite/período).",
        "parameters": {
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "limite": {"type": "integer"},
                "inicio": {"type": "string"},
                "fim": {"type": "string"},
            },
        },
        "payload": lambda a: {
            "p_conta_id": a.get("conta_id") or a.get("p_conta_id"),
            "p_empresa_ids": a.get("empresa_ids") or a.get("p_empresa_ids") or [],
            "p_status": a.get("status"),
            "p_limite": a.get("limite", 30),
            "p_atendente": a.get("atendente_id"),
            "p_inicio": a.get("inicio") or a.get("de"),
            "p_fim": a.get("fim") or a.get("ate"),
            "p_regras_painel": False,
        },
    },
    {
        "name": "buscar_pedidos",
        "kind": "read",
        "description": "Busca pedidos por texto (número, cliente, mesa, comanda, produto).",
        "parameters": {
            "type": "object",
            "properties": {"texto": {"type": "string"}, "status": {"type": "string"}},
        },
        "payload": lambda a: {
            "p_conta_id": a.get("conta_id"),
            "p_empresa_ids": a.get("empresa_ids") or [],
            "p_texto": a.get("texto"),
            "p_status": a.get("status"),
            "p_limite": 100,
            "p_atendente": a.get("atendente_id"),
        },
    },
    {
        "name": "obter_pedido",
        "kind": "read",
        "description": "Detalhe completo de um pedido (itens, pagamentos, mesa/comanda).",
        "parameters": {"type": "object", "properties": {"pedido_id": {"type": "string"}}, "required": ["pedido_id"]},
        "payload": lambda a: _p(a, pedido_id="p_pedido_id"),
    },
    {
        "name": "listar_operadores_vendas",
        "kind": "read",
        "description": "Lista operadores/atendentes de vendas.",
        "parameters": {"type": "object", "properties": {}},
        "payload": lambda a: {
            "p_conta_id": a.get("conta_id"),
            "p_empresa_ids": a.get("empresa_ids") or [],
        },
    },
    {
        "name": "obter_caixa",
        "kind": "read",
        "description": "Caixa aberto atual da empresa.",
        "parameters": {"type": "object", "properties": {"empresa_id": {"type": "string"}}, "required": ["empresa_id"]},
        "payload": lambda a: _p(a, empresa_id="p_empresa_id"),
    },
    {
        "name": "listar_caixas",
        "kind": "read",
        "description": "Histórico de caixas da empresa.",
        "parameters": {"type": "object", "properties": {"empresa_id": {"type": "string"}}, "required": ["empresa_id"]},
        "payload": lambda a: _p(a, empresa_id="p_empresa_id"),
    },
    {
        "name": "obter_caixa_detalhe",
        "kind": "read",
        "description": "Detalhe de um caixa (movimentos, pagamentos, pedidos).",
        "parameters": {"type": "object", "properties": {"caixa_id": {"type": "string"}}, "required": ["caixa_id"]},
        "payload": lambda a: _p(a, caixa_id="p_caixa_id"),
    },
    {
        "name": "resumo_vendas",
        "kind": "read",
        "description": "Resumo/indicadores de vendas no período.",
        "parameters": {
            "type": "object",
            "properties": {"inicio": {"type": "string"}, "fim": {"type": "string"}, "de": {"type": "string"}, "ate": {"type": "string"}},
        },
        "payload": lambda a: {
            "p_conta_id": a.get("conta_id"),
            "p_empresa_ids": a.get("empresa_ids") or [],
            "p_inicio": a.get("inicio") or a.get("de"),
            "p_fim": a.get("fim") or a.get("ate"),
            "p_atendente": a.get("atendente_id"),
            "p_regras_painel": False,
        },
    },
    {
        "name": "buscar_base_conhecimento",
        "kind": "read",
        "description": "Consulta a base de conhecimento (RAG) do estabelecimento para políticas, procedimentos e documentos indexados.",
        "parameters": {
            "type": "object",
            "properties": {"consulta": {"type": "string"}, "dominio": {"type": "string"}},
            "required": ["consulta"],
        },
        "payload": lambda a: {"p_consulta": a.get("consulta", ""), "p_dominio": a.get("dominio", "vendas")},
    },
    # ----- tools só do Agente (artifacts / exportáveis) -----
    {
        "name": "gerar_relatorio_vendas",
        "kind": "agent",
        "description": (
            "Gera relatório HTML exportável de vendas (KPIs do período) e salva como artifact. "
            "Use quando o usuário pedir relatório, fechamento, demonstrativo ou exportar resumo. "
            "Não invente números — usa resumo_vendas."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "periodo": {
                    "type": "string",
                    "description": "hoje | semana | mes | custom",
                },
                "inicio": {"type": "string"},
                "fim": {"type": "string"},
                "empresa_id": {"type": "string"},
                "titulo": {"type": "string"},
            },
        },
        "payload": lambda a: a,
    },
    {
        "name": "gerar_proposta_comercial",
        "kind": "agent",
        "description": (
            "Gera proposta comercial HTML exportável (itens, totais) e salva como artifact. "
            "Use quando o usuário pedir proposta, orçamento ou documento para enviar ao cliente."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "cliente": {"type": "string"},
                "validade": {"type": "string"},
                "resumo_executivo": {"type": "string"},
                "itens": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "nome": {"type": "string"},
                            "qtd": {"type": "number"},
                            "unitario": {"type": "number"},
                        },
                    },
                },
            },
            "required": ["cliente", "itens"],
        },
        "payload": lambda a: a,
    },
    # ----- mutações HITL -----
    {
        "name": "salvar_config_vendas",
        "kind": "hitl",
        "description": "Altera configuração de vendas (requer aprovação).",
        "parameters": {
            "type": "object",
            "properties": {
                "empresa_id": {"type": "string"},
                "taxa": {"type": "number"},
                "desconto_max": {"type": "number"},
                "exige_caixa": {"type": "boolean"},
                "exige_caixa_pedido": {"type": "boolean"},
                "permite_sem_estoque": {"type": "boolean"},
                "permite_venda_sem_mesa_comanda": {"type": "boolean"},
                "permite_mesclar_pedidos": {"type": "boolean"},
                "ocupacao_demorada_minutos": {"type": "integer"},
            },
            "required": ["empresa_id"],
        },
        "payload": lambda a: {
            "p_empresa_id": a.get("empresa_id"),
            "p_taxa_servico_percent": a.get("taxa"),
            "p_desconto_max_operador_percent": a.get("desconto_max"),
            "p_exige_caixa": a.get("exige_caixa"),
            "p_permite_venda_sem_estoque": a.get("permite_sem_estoque"),
            "p_exige_caixa_pedido": a.get("exige_caixa_pedido"),
            "p_permite_venda_sem_mesa_comanda": a.get("permite_venda_sem_mesa_comanda"),
            "p_permite_mesclar_pedidos": a.get("permite_mesclar_pedidos"),
            "p_ocupacao_demorada_minutos": a.get("ocupacao_demorada_minutos"),
        },
    },
    {
        "name": "salvar_categoria_catalogo",
        "kind": "hitl",
        "description": "Cria/edita categoria do catálogo (aprovação).",
        "parameters": {
            "type": "object",
            "properties": {
                "empresa_id": {"type": "string"},
                "id": {"type": "string"},
                "nome": {"type": "string"},
                "categoria_pai_id": {"type": "string"},
            },
            "required": ["empresa_id", "nome"],
        },
        "payload": lambda a: _p(
            a, empresa_id="p_empresa_id", id="p_id", nome="p_nome", categoria_pai_id="p_categoria_pai_id"
        ),
    },
    {
        "name": "excluir_categoria_catalogo",
        "kind": "hitl",
        "description": "Exclui (soft) categoria do catálogo.",
        "parameters": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
        "payload": lambda a: _p(a, id="p_id"),
    },
    {
        "name": "salvar_item_catalogo",
        "kind": "hitl",
        "description": (
            "Cria ou edita produto, serviço ou combo no catálogo (requer aprovação humana). "
            "Use também ao extrair itens de um anexo/foto de cardápio — uma proposta HITL por item, nunca grave foto crua do cardápio como foto_url."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "empresa_id": {"type": "string"},
                "item": {"type": "object"},
                "nome": {"type": "string"},
                "preco": {"type": "number"},
                "tipo": {"type": "string"},
            },
            "required": ["empresa_id"],
        },
        "payload": lambda a: {
            "p_empresa_id": a.get("empresa_id"),
            "p_item": a.get("item")
            or {
                k: v
                for k, v in a.items()
                if k not in {"empresa_id", "item"} and not k.startswith("p_")
            },
        },
    },
    {
        "name": "excluir_item_catalogo",
        "kind": "hitl",
        "description": "Exclui (soft) item do catálogo.",
        "parameters": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
        "payload": lambda a: _p(a, id="p_id"),
    },
    {
        "name": "salvar_cliente",
        "kind": "hitl",
        "description": "Cria ou atualiza cliente.",
        "parameters": {
            "type": "object",
            "properties": {
                "empresa_id": {"type": "string"},
                "id": {"type": "string"},
                "nome": {"type": "string"},
                "telefone": {"type": "string"},
                "email": {"type": "string"},
                "documento": {"type": "string"},
            },
            "required": ["empresa_id", "nome"],
        },
        "payload": lambda a: {
            "p_empresa_id": a.get("empresa_id"),
            "p_id": a.get("id"),
            "p_nome": a.get("nome"),
            "p_telefone": a.get("telefone"),
            "p_email": a.get("email"),
            "p_documento": a.get("documento"),
            "p_sexo": a.get("sexo"),
            "p_nascimento": a.get("nascimento"),
            "p_foto_url": a.get("foto_url"),
            "p_instagram": a.get("instagram"),
            "p_facebook": a.get("facebook"),
            "p_tiktok": a.get("tiktok"),
            "p_linkedin": a.get("linkedin"),
            "p_youtube": a.get("youtube"),
        },
    },
    {
        "name": "excluir_cliente",
        "kind": "hitl",
        "description": "Exclui (soft) cliente.",
        "parameters": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
        "payload": lambda a: _p(a, id="p_id"),
    },
    {
        "name": "salvar_comentario_cliente",
        "kind": "hitl",
        "description": "Salva comentário em cliente.",
        "parameters": {
            "type": "object",
            "properties": {"cliente_id": {"type": "string"}, "texto": {"type": "string"}, "id": {"type": "string"}},
            "required": ["cliente_id", "texto"],
        },
        "payload": lambda a: _p(a, cliente_id="p_cliente_id", id="p_id", texto="p_texto"),
    },
    {
        "name": "excluir_comentario_cliente",
        "kind": "hitl",
        "description": "Exclui comentário de cliente.",
        "parameters": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
        "payload": lambda a: _p(a, id="p_id"),
    },
    {
        "name": "criar_comandas_faixa",
        "kind": "hitl",
        "description": "Cria faixa de comandas numeradas.",
        "parameters": {
            "type": "object",
            "properties": {
                "empresa_id": {"type": "string"},
                "inicial": {"type": "integer"},
                "final": {"type": "integer"},
            },
            "required": ["empresa_id", "inicial", "final"],
        },
        "payload": lambda a: _p(a, empresa_id="p_empresa_id", inicial="p_inicial", final="p_final"),
    },
    {
        "name": "criar_mesas_faixa",
        "kind": "hitl",
        "description": "Cria várias mesas de uma vez.",
        "parameters": {
            "type": "object",
            "properties": {
                "empresa_id": {"type": "string"},
                "quantidade": {"type": "integer"},
                "lugares": {"type": "integer"},
                "ambiente_id": {"type": "string"},
                "inicio": {"type": "integer"},
            },
            "required": ["empresa_id", "quantidade"],
        },
        "payload": lambda a: {
            "p_empresa_id": a.get("empresa_id"),
            "p_quantidade": a.get("quantidade"),
            "p_lugares": a.get("lugares", 4),
            "p_ambiente_id": a.get("ambiente_id"),
            "p_inicio": a.get("inicio"),
        },
    },
    {
        "name": "excluir_comanda",
        "kind": "hitl",
        "description": "Exclui comanda.",
        "parameters": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
        "payload": lambda a: _p(a, id="p_id"),
    },
    {
        "name": "salvar_ambiente",
        "kind": "hitl",
        "description": "Cria/edita ambiente de mesas.",
        "parameters": {
            "type": "object",
            "properties": {"empresa_id": {"type": "string"}, "id": {"type": "string"}, "nome": {"type": "string"}},
            "required": ["empresa_id", "nome"],
        },
        "payload": lambda a: _p(a, empresa_id="p_empresa_id", id="p_id", nome="p_nome"),
    },
    {
        "name": "excluir_ambiente",
        "kind": "hitl",
        "description": "Exclui ambiente.",
        "parameters": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
        "payload": lambda a: _p(a, id="p_id"),
    },
    {
        "name": "salvar_mesa",
        "kind": "hitl",
        "description": "Cria/edita mesa.",
        "parameters": {
            "type": "object",
            "properties": {
                "empresa_id": {"type": "string"},
                "id": {"type": "string"},
                "ambiente_id": {"type": "string"},
                "nome": {"type": "string"},
                "lugares": {"type": "integer"},
            },
            "required": ["empresa_id", "nome"],
        },
        "payload": lambda a: {
            "p_empresa_id": a.get("empresa_id"),
            "p_id": a.get("id"),
            "p_ambiente_id": a.get("ambiente_id"),
            "p_nome": a.get("nome"),
            "p_lugares": a.get("lugares", 4),
        },
    },
    {
        "name": "excluir_mesa",
        "kind": "hitl",
        "description": "Exclui mesa.",
        "parameters": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
        "payload": lambda a: _p(a, id="p_id"),
    },
    {
        "name": "abrir_pedido",
        "kind": "hitl",
        "description": (
            "Abre novo pedido na hora (PDV/mesa/comanda/agente). "
            "Use quando a comanda/mesa estiver livre. Depois chame adicionar_item_pedido. "
            "Se a comanda já tiver pedido aberto, NÃO chame de novo — só adicione itens. "
            "Não requer aprovação."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "empresa_id": {"type": "string"},
                "cliente_id": {"type": "string"},
                "mesa_id": {"type": "string"},
                "comanda_id": {"type": "string"},
                "comanda_ids": {"type": "array", "items": {"type": "string"}},
                "origem": {"type": "string"},
            },
            "required": ["empresa_id"],
        },
        "payload": lambda a: {
            "p_empresa_id": a.get("empresa_id"),
            "p_cliente_id": a.get("cliente_id"),
            "p_mesa_id": a.get("mesa_id"),
            "p_comanda_id": a.get("comanda_id"),
            "p_origem": a.get("origem") or "agente",
            "p_agente_ref": "ze_agente",
            "p_agendamento_id": None,
            "p_chave_idempotencia": a.get("chave"),
            "p_comanda_ids": a.get("comanda_ids"),
        },
    },
    {
        "name": "definir_cliente_pedido",
        "kind": "hitl",
        "description": "Vincula ou remove cliente de um pedido (resolva cliente_id antes com listar_clientes(texto) quando o usuário falar o nome).",
        "parameters": {
            "type": "object",
            "properties": {"pedido_id": {"type": "string"}, "cliente_id": {"type": "string"}},
            "required": ["pedido_id"],
        },
        "payload": lambda a: _p(a, pedido_id="p_pedido_id", cliente_id="p_cliente_id"),
    },
    {
        "name": "transferir_pedido_mesa",
        "kind": "hitl",
        "description": "Transfere pedido para outra mesa.",
        "parameters": {
            "type": "object",
            "properties": {"pedido_id": {"type": "string"}, "mesa_id": {"type": "string"}},
            "required": ["pedido_id", "mesa_id"],
        },
        "payload": lambda a: _p(a, pedido_id="p_pedido_id", mesa_id="p_mesa_id"),
    },
    {
        "name": "definir_comandas_pedido",
        "kind": "hitl",
        "description": "Define as comandas vinculadas ao pedido.",
        "parameters": {
            "type": "object",
            "properties": {
                "pedido_id": {"type": "string"},
                "comanda_ids": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["pedido_id", "comanda_ids"],
        },
        "payload": lambda a: _p(a, pedido_id="p_pedido_id", comanda_ids="p_comanda_ids"),
    },
    {
        "name": "transferir_pedido_comanda",
        "kind": "hitl",
        "description": "Transfere pedido entre comandas.",
        "parameters": {
            "type": "object",
            "properties": {
                "pedido_id": {"type": "string"},
                "comanda_origem": {"type": "string"},
                "comanda_destino": {"type": "string"},
            },
            "required": ["pedido_id", "comanda_origem", "comanda_destino"],
        },
        "payload": lambda a: _p(
            a,
            pedido_id="p_pedido_id",
            comanda_origem="p_comanda_origem",
            comanda_destino="p_comanda_destino",
        ),
    },
    {
        "name": "vincular_mesa_comanda",
        "kind": "hitl",
        "description": "Vincula comanda a uma mesa.",
        "parameters": {
            "type": "object",
            "properties": {"mesa_id": {"type": "string"}, "comanda_id": {"type": "string"}},
            "required": ["mesa_id", "comanda_id"],
        },
        "payload": lambda a: _p(a, mesa_id="p_mesa_id", comanda_id="p_comanda_id"),
    },
    {
        "name": "desvincular_mesa_comanda",
        "kind": "hitl",
        "description": "Desvincula comanda de uma mesa.",
        "parameters": {
            "type": "object",
            "properties": {"mesa_id": {"type": "string"}, "comanda_id": {"type": "string"}},
            "required": ["mesa_id", "comanda_id"],
        },
        "payload": lambda a: _p(a, mesa_id="p_mesa_id", comanda_id="p_comanda_id"),
    },
    {
        "name": "mesclar_pedidos",
        "kind": "hitl",
        "description": (
            "Junta/mescla dois pedidos abertos da mesma empresa (pedido_origem entra em pedido_destino), "
            "espelhando o botão Juntar (F10) da tela Vender."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "pedido_destino": {"type": "string"},
                "pedido_origem": {"type": "string"},
            },
            "required": ["pedido_destino", "pedido_origem"],
        },
        "payload": lambda a: _p(a, pedido_destino="p_pedido_destino", pedido_origem="p_pedido_origem"),
    },
    {
        "name": "adicionar_item_pedido",
        "kind": "hitl",
        "description": (
            "Adiciona item do catálogo a um pedido na hora (p_item_id = id do catálogo). "
            "Requer pedido_id já existente (abrir_pedido antes se a comanda estava livre). "
            "Vários itens = várias chamadas. Não requer aprovação."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "pedido_id": {"type": "string"},
                "item_id": {"type": "string"},
                "catalogo_item_id": {"type": "string"},
                "quantidade": {"type": "number"},
                "observacao": {"type": "string"},
            },
            "required": ["pedido_id"],
        },
        "payload": lambda a: {
            "p_pedido_id": a.get("pedido_id"),
            "p_item_id": a.get("item_id") or a.get("catalogo_item_id"),
            "p_quantidade": a.get("quantidade", 1),
            "p_observacao": a.get("observacao"),
        },
    },
    {
        "name": "alterar_item_pedido",
        "kind": "hitl",
        "description": "Altera quantidade/obs de item do pedido.",
        "parameters": {
            "type": "object",
            "properties": {
                "item_id": {"type": "string"},
                "quantidade": {"type": "number"},
                "observacao": {"type": "string"},
            },
            "required": ["item_id", "quantidade"],
        },
        "payload": lambda a: _p(a, item_id="p_item_id", quantidade="p_quantidade", observacao="p_observacao"),
    },
    {
        "name": "remover_item_pedido",
        "kind": "hitl",
        "description": "Remove item do pedido.",
        "parameters": {"type": "object", "properties": {"item_id": {"type": "string"}}, "required": ["item_id"]},
        "payload": lambda a: _p(a, item_id="p_item_id"),
    },
    {
        "name": "aplicar_desconto",
        "kind": "hitl",
        "description": "Aplica desconto em pedido.",
        "parameters": {
            "type": "object",
            "properties": {
                "pedido_id": {"type": "string"},
                "valor": {"type": "number"},
                "motivo": {"type": "string"},
            },
            "required": ["pedido_id", "valor", "motivo"],
        },
        "payload": lambda a: _p(a, pedido_id="p_pedido_id", valor="p_valor", motivo="p_motivo"),
    },
    {
        "name": "registrar_pagamento",
        "kind": "hitl",
        "description": "Registra pagamento no pedido.",
        "parameters": {
            "type": "object",
            "properties": {
                "pedido_id": {"type": "string"},
                "metodo": {"type": "string"},
                "valor": {"type": "number"},
                "troco": {"type": "number"},
                "parcelas": {"type": "integer"},
            },
            "required": ["pedido_id", "metodo", "valor"],
        },
        "payload": lambda a: {
            "p_pedido_id": a.get("pedido_id"),
            "p_metodo": a.get("metodo"),
            "p_valor": a.get("valor"),
            "p_troco": a.get("troco", 0),
            "p_parcelas": a.get("parcelas", 1),
            "p_vencimento": a.get("vencimento"),
            "p_status": a.get("status"),
            "p_id_externo": None,
        },
    },
    {
        "name": "estornar_pagamento",
        "kind": "hitl",
        "description": "Estorna pagamento.",
        "parameters": {
            "type": "object",
            "properties": {"pagamento_id": {"type": "string"}, "motivo": {"type": "string"}},
            "required": ["pagamento_id", "motivo"],
        },
        "payload": lambda a: _p(a, pagamento_id="p_pagamento_id", motivo="p_motivo"),
    },
    {
        "name": "enviar_itens_preparo",
        "kind": "hitl",
        "description": "Envia itens do pedido para preparo/cozinha.",
        "parameters": {"type": "object", "properties": {"pedido_id": {"type": "string"}}, "required": ["pedido_id"]},
        "payload": lambda a: _p(a, pedido_id="p_pedido_id"),
    },
    {
        "name": "concluir_pedido",
        "kind": "hitl",
        "description": "Conclui/fecha pedido.",
        "parameters": {"type": "object", "properties": {"pedido_id": {"type": "string"}}, "required": ["pedido_id"]},
        "payload": lambda a: _p(a, pedido_id="p_pedido_id"),
    },
    {
        "name": "cancelar_pedido",
        "kind": "hitl",
        "description": "Cancela pedido com motivo.",
        "parameters": {
            "type": "object",
            "properties": {"pedido_id": {"type": "string"}, "motivo": {"type": "string"}},
            "required": ["pedido_id"],
        },
        "payload": lambda a: {
            "p_pedido_id": a.get("pedido_id"),
            "p_motivo": a.get("motivo") or "Solicitado pelo agente",
        },
    },
    {
        "name": "abrir_caixa",
        "kind": "hitl",
        "description": "Abre caixa com saldo inicial.",
        "parameters": {
            "type": "object",
            "properties": {"empresa_id": {"type": "string"}, "saldo_abertura": {"type": "number"}},
            "required": ["empresa_id"],
        },
        "payload": lambda a: {
            "p_empresa_id": a.get("empresa_id"),
            "p_saldo_abertura": a.get("saldo_abertura", a.get("saldo", 0)),
        },
    },
    {
        "name": "lancar_movimento_caixa",
        "kind": "hitl",
        "description": "Lança sangria ou suprimento no caixa.",
        "parameters": {
            "type": "object",
            "properties": {
                "empresa_id": {"type": "string"},
                "tipo": {"type": "string"},
                "valor": {"type": "number"},
                "motivo": {"type": "string"},
            },
            "required": ["empresa_id", "tipo", "valor", "motivo"],
        },
        "payload": lambda a: _p(a, empresa_id="p_empresa_id", tipo="p_tipo", valor="p_valor", motivo="p_motivo"),
    },
    {
        "name": "conferir_caixa_pagamento",
        "kind": "hitl",
        "description": "Confere valor de um método no fechamento de caixa.",
        "parameters": {
            "type": "object",
            "properties": {
                "caixa_id": {"type": "string"},
                "metodo": {"type": "string"},
                "valor": {"type": "number"},
                "conferido": {"type": "boolean"},
            },
            "required": ["caixa_id", "metodo"],
        },
        "payload": lambda a: _p(
            a, caixa_id="p_caixa_id", metodo="p_metodo", valor="p_valor", conferido="p_conferido"
        ),
    },
    {
        "name": "fechar_caixa",
        "kind": "hitl",
        "description": "Fecha o caixa com saldo contado.",
        "parameters": {
            "type": "object",
            "properties": {"empresa_id": {"type": "string"}, "saldo_contado": {"type": "number"}},
            "required": ["empresa_id", "saldo_contado"],
        },
        "payload": lambda a: _p(a, empresa_id="p_empresa_id", saldo_contado="p_saldo_contado"),
    },
]

# Criar/alterar pedido executa na hora; só exclusão (cancelar) permanece HITL.
_PEDIDO_DIRECT_WRITE = {
    "abrir_pedido",
    "definir_cliente_pedido",
    "transferir_pedido_mesa",
    "definir_comandas_pedido",
    "transferir_pedido_comanda",
    "mesclar_pedidos",
    "adicionar_item_pedido",
    "alterar_item_pedido",
    "remover_item_pedido",
    "aplicar_desconto",
    "registrar_pagamento",
    "estornar_pagamento",
    "enviar_itens_preparo",
    "concluir_pedido",
}
for _t in VENDAS_CATALOG:
    if _t["name"] in _PEDIDO_DIRECT_WRITE:
        _t["kind"] = "write"


def tool_defs() -> list[dict[str, Any]]:
    return [
        {"name": t["name"], "description": t["description"], "parameters": t["parameters"]}
        for t in VENDAS_CATALOG
    ]


def by_name(name: str) -> dict[str, Any] | None:
    for t in VENDAS_CATALOG:
        if t["name"] == name:
            return t
    return None


def hitl_names() -> set[str]:
    return {t["name"] for t in VENDAS_CATALOG if t["kind"] == "hitl"}


def build_payload(name: str, args: dict[str, Any]) -> dict[str, Any]:
    t = by_name(name)
    if not t:
        return args
    builder: PayloadBuilder = t["payload"]
    return builder(args)
