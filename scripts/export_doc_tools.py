"""Gera tools-catalog.ts para a Documentação do FE."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.agents.domains.financeiro.catalog import FINANCEIRO_CATALOG  # noqa: E402
from app.agents.domains.vendas.catalog import VENDAS_CATALOG  # noqa: E402


def flat_props(params: dict | None) -> list[dict]:
    if not params:
        return []
    props = params.get("properties") or {}
    req = set(params.get("required") or [])
    out = []
    for k, v in props.items():
        t = v.get("type", "any") if isinstance(v, dict) else "any"
        out.append({"name": k, "type": str(t), "required": k in req})
    return out


rows: list[dict] = []
for t in VENDAS_CATALOG:
    rows.append(
        {
            "domain": "vendas",
            "name": t["name"],
            "kind": t["kind"],
            "description": t.get("description") or "",
            "params": flat_props(t.get("parameters")),
        }
    )
for t in FINANCEIRO_CATALOG:
    rows.append(
        {
            "domain": "financeiro",
            "name": t["name"],
            "kind": t["kind"],
            "description": t.get("description") or "",
            "params": flat_props(t.get("parameters")),
        }
    )

LIVE_VENDAS = [
    "listar_pedidos",
    "obter_pedido",
    "listar_comandas",
    "listar_mesas",
    "buscar_catalogo",
    "listar_mais_vendidos",
    "listar_clientes",
    "obter_cliente",
    "abrir_pedido",
    "adicionar_item_pedido",
    "aplicar_desconto",
    "registrar_pagamento",
    "enviar_itens_preparo",
    "concluir_pedido",
    "cancelar_pedido",
    "transferir_pedido",
    "mesclar_pedidos",
    "obter_caixa",
    "listar_caixas",
]
LIVE_FIN = [
    "painel_financeiro",
    "fluxo_caixa",
    "listar_titulos",
    "obter_titulo",
    "listar_contas",
]

header = """/** Catálogo espelhado de vendas/financeiro catalog.py — tool name = RPC. */

export type DocToolKind = 'read' | 'write' | 'hitl'

export type DocToolParam = { name: string; type: string; required: boolean }

export type DocTool = {
  domain: 'vendas' | 'financeiro'
  name: string
  kind: DocToolKind
  description: string
  params: DocToolParam[]
}

"""

body = header
body += "export const AGENT_TOOLS: DocTool[] = "
body += json.dumps(rows, ensure_ascii=False, indent=2)
body += "\n\nexport const LIVE_VENDAS_TOOLS = "
body += json.dumps(LIVE_VENDAS, ensure_ascii=False, indent=2)
body += " as const\n\nexport const LIVE_FINANCEIRO_TOOLS = "
body += json.dumps(LIVE_FIN, ensure_ascii=False, indent=2)
body += " as const\n\n"
body += """export const LIVE_FINANCEIRO_ALIAS: Record<string, string> = {
  painel_financeiro: 'resumo_financeiro_painel',
  fluxo_caixa: 'resumo_fluxo_caixa',
  listar_titulos: 'listar_titulos_receber / listar_titulos_pagar',
  obter_titulo: 'obter_titulo_receber / obter_titulo_pagar',
  listar_contas: 'listar_contas_financeiras',
}
"""

out = Path(r"c:\Users\leone\Ze Agente\src\pages\app\documentacao\content\tools-catalog.ts")
out.write_text(body, encoding="utf-8")
json_path = out.with_suffix(".json")
if json_path.exists():
    json_path.unlink()
print(f"wrote {len(rows)} tools -> {out}")
