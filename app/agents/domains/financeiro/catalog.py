"""Catálogo completo de tools Financeiro = RPCs de src/api/financeiro.ts."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Callable

PayloadBuilder = Callable[[dict[str, Any]], dict[str, Any]]


def _periodo(a: dict[str, Any]) -> tuple[str, str]:
    hoje = date.today()
    de = a.get("de") or a.get("inicio") or (hoje - timedelta(days=30)).isoformat()
    ate = a.get("ate") or a.get("fim") or hoje.isoformat()
    return str(de), str(ate)


FINANCEIRO_CATALOG: list[dict[str, Any]] = [
    {
        "name": "obter_config_financeiro",
        "kind": "read",
        "description": "Lê configuração financeira da empresa.",
        "parameters": {"type": "object", "properties": {"empresa_id": {"type": "string"}}, "required": ["empresa_id"]},
        "payload": lambda a: {"p_empresa_id": a.get("empresa_id")},
    },
    {
        "name": "listar_contas_financeiras",
        "kind": "read",
        "description": "Lista contas financeiras (caixa/banco) da empresa.",
        "parameters": {"type": "object", "properties": {"empresa_id": {"type": "string"}}, "required": ["empresa_id"]},
        "payload": lambda a: {"p_empresa_id": a.get("empresa_id")},
    },
    {
        "name": "listar_categorias_financeiras",
        "kind": "read",
        "description": "Lista plano de contas / categorias financeiras.",
        "parameters": {"type": "object", "properties": {"empresa_id": {"type": "string"}}, "required": ["empresa_id"]},
        "payload": lambda a: {"p_empresa_id": a.get("empresa_id")},
    },
    {
        "name": "listar_titulos_receber",
        "kind": "read",
        "description": "Lista títulos a receber.",
        "parameters": {
            "type": "object",
            "properties": {"empresa_id": {"type": "string"}, "status": {"type": "string"}},
            "required": ["empresa_id"],
        },
        "payload": lambda a: {
            "p_empresa_id": a.get("empresa_id"),
            "p_status": a.get("status"),
            "p_vencimento_de": a.get("vencimento_de"),
            "p_vencimento_ate": a.get("vencimento_ate"),
        },
    },
    {
        "name": "obter_titulo_receber",
        "kind": "read",
        "description": "Detalha título a receber.",
        "parameters": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
        "payload": lambda a: {"p_id": a.get("id")},
    },
    {
        "name": "listar_titulos_pagar",
        "kind": "read",
        "description": "Lista títulos a pagar.",
        "parameters": {
            "type": "object",
            "properties": {"empresa_id": {"type": "string"}, "status": {"type": "string"}},
            "required": ["empresa_id"],
        },
        "payload": lambda a: {
            "p_empresa_id": a.get("empresa_id"),
            "p_status": a.get("status"),
            "p_vencimento_de": a.get("vencimento_de"),
            "p_vencimento_ate": a.get("vencimento_ate"),
        },
    },
    {
        "name": "obter_titulo_pagar",
        "kind": "read",
        "description": "Detalha título a pagar.",
        "parameters": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
        "payload": lambda a: {"p_id": a.get("id")},
    },
    {
        "name": "resumo_financeiro_painel",
        "kind": "read",
        "description": "Resumo do painel financeiro no período.",
        "parameters": {"type": "object", "properties": {"de": {"type": "string"}, "ate": {"type": "string"}}},
        "payload": lambda a: {
            "p_empresa_ids": a.get("empresa_ids") or [],
            "p_de": _periodo(a)[0],
            "p_ate": _periodo(a)[1],
        },
    },
    {
        "name": "resumo_fluxo_caixa",
        "kind": "read",
        "description": "Resumo de fluxo de caixa no período.",
        "parameters": {"type": "object", "properties": {"de": {"type": "string"}, "ate": {"type": "string"}}},
        "payload": lambda a: {
            "p_empresa_ids": a.get("empresa_ids") or [],
            "p_de": _periodo(a)[0],
            "p_ate": _periodo(a)[1],
        },
    },
    {
        "name": "resumo_dre",
        "kind": "read",
        "description": "Resumo DRE no período.",
        "parameters": {"type": "object", "properties": {"de": {"type": "string"}, "ate": {"type": "string"}}},
        "payload": lambda a: {
            "p_empresa_ids": a.get("empresa_ids") or [],
            "p_de": _periodo(a)[0],
            "p_ate": _periodo(a)[1],
        },
    },
    # HITL escritas
    {
        "name": "salvar_config_financeiro",
        "kind": "hitl",
        "description": "Altera configuração financeira (aprovação).",
        "parameters": {
            "type": "object",
            "properties": {
                "empresa_id": {"type": "string"},
                "debito_dias": {"type": "integer"},
                "credito_dias_parcela": {"type": "integer"},
                "taxa_debito_percent": {"type": "number"},
                "taxa_credito_percent": {"type": "number"},
            },
            "required": ["empresa_id"],
        },
        "payload": lambda a: {
            "p_empresa_id": a.get("empresa_id") or a.get("p_empresa_id"),
            "p_debito_dias": a.get("debito_dias", a.get("p_debito_dias")),
            "p_credito_dias_parcela": a.get("credito_dias_parcela", a.get("p_credito_dias_parcela")),
            "p_taxa_debito_percent": a.get("taxa_debito_percent", a.get("p_taxa_debito_percent")),
            "p_taxa_credito_percent": a.get("taxa_credito_percent", a.get("p_taxa_credito_percent")),
        },
    },
    {
        "name": "salvar_conta_financeira",
        "kind": "hitl",
        "description": "Cria/edita conta financeira.",
        "parameters": {
            "type": "object",
            "properties": {"empresa_id": {"type": "string"}, "nome": {"type": "string"}, "id": {"type": "string"}},
            "required": ["empresa_id", "nome"],
        },
        "payload": lambda a: {
            "p_empresa_id": a.get("empresa_id"),
            "p_id": a.get("id"),
            "p_nome": a.get("nome"),
            "p_tipo": a.get("tipo"),
            "p_ativo": a.get("ativo", True),
        },
    },
    {
        "name": "excluir_conta_financeira",
        "kind": "hitl",
        "description": "Exclui conta financeira.",
        "parameters": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
        "payload": lambda a: {"p_id": a.get("id")},
    },
    {
        "name": "salvar_categoria_financeira",
        "kind": "hitl",
        "description": "Cria/edita categoria do plano de contas.",
        "parameters": {
            "type": "object",
            "properties": {"empresa_id": {"type": "string"}, "nome": {"type": "string"}, "id": {"type": "string"}},
            "required": ["empresa_id", "nome"],
        },
        "payload": lambda a: {
            "p_empresa_id": a.get("empresa_id"),
            "p_id": a.get("id"),
            "p_codigo": a.get("codigo"),
            "p_nome": a.get("nome"),
            "p_natureza": a.get("natureza") or a.get("tipo"),
            "p_ordem": a.get("ordem", 0),
            "p_ativo": a.get("ativo", True),
        },
    },
    {
        "name": "excluir_categoria_financeira",
        "kind": "hitl",
        "description": "Exclui categoria financeira.",
        "parameters": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
        "payload": lambda a: {"p_id": a.get("id")},
    },
    {
        "name": "aplicar_categorias_sugeridas",
        "kind": "hitl",
        "description": "Aplica categorias sugeridas na empresa.",
        "parameters": {"type": "object", "properties": {"empresa_id": {"type": "string"}}, "required": ["empresa_id"]},
        "payload": lambda a: {"p_empresa_id": a.get("empresa_id")},
    },
    {
        "name": "salvar_titulo_receber",
        "kind": "hitl",
        "description": "Cria/edita título a receber.",
        "parameters": {
            "type": "object",
            "properties": {
                "empresa_id": {"type": "string"},
                "valor": {"type": "number"},
                "vencimento": {"type": "string"},
                "descricao": {"type": "string"},
            },
            "required": ["empresa_id", "valor", "vencimento"],
        },
        "payload": lambda a: {
            "p_empresa_id": a.get("empresa_id"),
            "p_id": a.get("id"),
            "p_valor": a.get("valor"),
            "p_vencimento": a.get("vencimento"),
            "p_categoria_id": a.get("categoria_id"),
            "p_cliente_id": a.get("cliente_id"),
            "p_descricao": a.get("descricao"),
        },
    },
    {
        "name": "cancelar_titulo_receber",
        "kind": "hitl",
        "description": "Cancela título a receber.",
        "parameters": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
        "payload": lambda a: {"p_id": a.get("id")},
    },
    {
        "name": "liquidar_titulo_receber",
        "kind": "hitl",
        "description": "Liquida título a receber.",
        "parameters": {
            "type": "object",
            "properties": {"id": {"type": "string"}, "valor": {"type": "number"}, "conta_id": {"type": "string"}},
            "required": ["id"],
        },
        "payload": lambda a: {
            "p_id": a.get("id"),
            "p_conta_financeira_id": a.get("conta_financeira_id") or a.get("conta_id"),
            "p_valor": a.get("valor"),
            "p_forma": a.get("forma") or "transferencia",
            "p_liquidado_em": a.get("liquidado_em") or a.get("data"),
        },
    },
    {
        "name": "estornar_liquidacao_receber",
        "kind": "hitl",
        "description": "Estorna liquidação a receber.",
        "parameters": {"type": "object", "properties": {"liquidacao_id": {"type": "string"}}, "required": ["liquidacao_id"]},
        "payload": lambda a: {"p_liquidacao_id": a.get("liquidacao_id")},
    },
    {
        "name": "salvar_titulo_pagar",
        "kind": "hitl",
        "description": "Cria/edita título a pagar.",
        "parameters": {
            "type": "object",
            "properties": {
                "empresa_id": {"type": "string"},
                "valor": {"type": "number"},
                "vencimento": {"type": "string"},
                "descricao": {"type": "string"},
            },
            "required": ["empresa_id", "valor", "vencimento"],
        },
        "payload": lambda a: {
            "p_empresa_id": a.get("empresa_id"),
            "p_id": a.get("id"),
            "p_valor": a.get("valor"),
            "p_vencimento": a.get("vencimento"),
            "p_categoria_id": a.get("categoria_id"),
            "p_fornecedor_nome": a.get("fornecedor_nome") or a.get("fornecedor"),
            "p_descricao": a.get("descricao"),
        },
    },
    {
        "name": "cancelar_titulo_pagar",
        "kind": "hitl",
        "description": "Cancela título a pagar.",
        "parameters": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
        "payload": lambda a: {"p_id": a.get("id")},
    },
    {
        "name": "liquidar_titulo_pagar",
        "kind": "hitl",
        "description": "Liquida título a pagar.",
        "parameters": {
            "type": "object",
            "properties": {"id": {"type": "string"}, "valor": {"type": "number"}, "conta_id": {"type": "string"}},
            "required": ["id"],
        },
        "payload": lambda a: {
            "p_id": a.get("id"),
            "p_conta_financeira_id": a.get("conta_financeira_id") or a.get("conta_id"),
            "p_valor": a.get("valor"),
            "p_forma": a.get("forma") or "transferencia",
            "p_liquidado_em": a.get("liquidado_em") or a.get("data"),
        },
    },
    {
        "name": "estornar_liquidacao_pagar",
        "kind": "hitl",
        "description": "Estorna liquidação a pagar.",
        "parameters": {"type": "object", "properties": {"liquidacao_id": {"type": "string"}}, "required": ["liquidacao_id"]},
        "payload": lambda a: {"p_liquidacao_id": a.get("liquidacao_id")},
    },
]


def tool_defs() -> list[dict[str, Any]]:
    return [
        {"name": t["name"], "description": t["description"], "parameters": t["parameters"]}
        for t in FINANCEIRO_CATALOG
    ]


def by_name(name: str) -> dict[str, Any] | None:
    for t in FINANCEIRO_CATALOG:
        if t["name"] == name:
            return t
    return None


def hitl_names() -> set[str]:
    return {t["name"] for t in FINANCEIRO_CATALOG if t["kind"] == "hitl"}


def build_payload(name: str, args: dict[str, Any]) -> dict[str, Any]:
    t = by_name(name)
    if not t:
        return args
    builder: PayloadBuilder = t["payload"]
    return builder(args)
