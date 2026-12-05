from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from app.agents.domains.vendas.schemas import ToolResult
from app.core.supabase_client import SupabaseUserClient

FINANCEIRO_TOOL_DEFS: list[dict[str, Any]] = [
    {
        "name": "resumo_financeiro_painel",
        "description": "Resumo do painel financeiro (período).",
        "parameters": {
            "type": "object",
            "properties": {
                "de": {"type": "string", "description": "YYYY-MM-DD"},
                "ate": {"type": "string", "description": "YYYY-MM-DD"},
            },
        },
    },
    {
        "name": "resumo_fluxo_caixa",
        "description": "Resumo de fluxo de caixa no período.",
        "parameters": {
            "type": "object",
            "properties": {
                "de": {"type": "string"},
                "ate": {"type": "string"},
            },
        },
    },
    {
        "name": "resumo_dre",
        "description": "Resumo DRE no período.",
        "parameters": {
            "type": "object",
            "properties": {
                "de": {"type": "string"},
                "ate": {"type": "string"},
            },
        },
    },
    {
        "name": "listar_titulos_receber",
        "description": "Lista títulos a receber de uma empresa.",
        "parameters": {
            "type": "object",
            "properties": {
                "empresa_id": {"type": "string"},
                "status": {"type": "string"},
            },
            "required": ["empresa_id"],
        },
    },
    {
        "name": "listar_titulos_pagar",
        "description": "Lista títulos a pagar de uma empresa.",
        "parameters": {
            "type": "object",
            "properties": {
                "empresa_id": {"type": "string"},
                "status": {"type": "string"},
            },
            "required": ["empresa_id"],
        },
    },
]


def _periodo(args: dict[str, Any]) -> tuple[str, str]:
    hoje = date.today()
    de = args.get("de") or (hoje - timedelta(days=30)).isoformat()
    ate = args.get("ate") or hoje.isoformat()
    return str(de), str(ate)


async def run_financeiro_tool(
    *,
    tool_name: str,
    args: dict[str, Any],
    access_token: str,
    empresa_ids: list[str],
) -> ToolResult:
    client = SupabaseUserClient(access_token)
    de, ate = _periodo(args)
    empresas = args.get("empresa_ids") or empresa_ids

    if tool_name == "resumo_financeiro_painel":
        data = await client.rpc(
            "resumo_financeiro_painel",
            {"p_empresa_ids": empresas, "p_de": de, "p_ate": ate},
        )
        return ToolResult(ok=True, data=data)

    if tool_name == "resumo_fluxo_caixa":
        data = await client.rpc(
            "resumo_fluxo_caixa",
            {"p_empresa_ids": empresas, "p_de": de, "p_ate": ate},
        )
        return ToolResult(ok=True, data=data)

    if tool_name == "resumo_dre":
        data = await client.rpc(
            "resumo_dre",
            {"p_empresa_ids": empresas, "p_de": de, "p_ate": ate},
        )
        return ToolResult(ok=True, data=data)

    empresa_id = args.get("empresa_id") or (empresas[0] if empresas else None)
    if not empresa_id:
        return ToolResult(ok=False, message="empresa_id obrigatório")

    if tool_name == "listar_titulos_receber":
        data = await client.rpc(
            "listar_titulos_receber",
            {
                "p_empresa_id": empresa_id,
                "p_status": args.get("status"),
                "p_vencimento_de": None,
                "p_vencimento_ate": None,
            },
        )
        return ToolResult(ok=True, data=data)

    if tool_name == "listar_titulos_pagar":
        data = await client.rpc(
            "listar_titulos_pagar",
            {
                "p_empresa_id": empresa_id,
                "p_status": args.get("status"),
                "p_vencimento_de": None,
                "p_vencimento_ate": None,
            },
        )
        return ToolResult(ok=True, data=data)

    return ToolResult(ok=False, message=f"Tool financeira desconhecida: {tool_name}")
