from __future__ import annotations

import re
from typing import Any

from app.agents.artifacts.service import (
    money_br,
    now_sp_label,
    periodo_iso,
    render_template,
    save_html_export,
)
from app.core.supabase_client import SupabaseUserClient


def _pick(data: Any, *keys: str, default: Any = None) -> Any:
    if not isinstance(data, dict):
        return default
    for k in keys:
        if k in data and data[k] is not None:
            return data[k]
    return default


def _as_list(data: Any) -> list[Any]:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in ("itens", "items", "rows", "data", "metodos", "pagamentos"):
            if isinstance(data.get(k), list):
                return data[k]
    return []


async def gerar_relatorio_vendas(
    *,
    args: dict[str, Any],
    access_token: str,
    tenant_id: str,
    empresa_ids: list[str],
    session_id: str | None,
) -> dict[str, Any]:
    client = SupabaseUserClient(access_token)
    periodo = str(args.get("periodo") or "hoje")
    inicio, fim, periodo_label = periodo_iso(
        periodo,
        args.get("inicio") or args.get("de"),
        args.get("fim") or args.get("ate"),
    )
    # RPCs usam timestamptz; fim exclusivo no dia seguinte
    from datetime import datetime, timedelta, timezone

    try:
        from zoneinfo import ZoneInfo

        tz = ZoneInfo("America/Sao_Paulo")
    except Exception:  # noqa: BLE001
        tz = timezone(timedelta(hours=-3))
    ini_dt = datetime.fromisoformat(f"{inicio}T00:00:00").replace(tzinfo=tz)
    fim_date = datetime.fromisoformat(f"{fim}T00:00:00").replace(tzinfo=tz).date() + timedelta(days=1)
    fim_dt = datetime(fim_date.year, fim_date.month, fim_date.day, tzinfo=tz)

    empresas = list(args.get("empresa_ids") or empresa_ids or [])
    if args.get("empresa_id") and args["empresa_id"] not in empresas:
        empresas = [str(args["empresa_id"])]

    resumo = await client.rpc(
        "resumo_vendas",
        {
            "p_conta_id": tenant_id,
            "p_empresa_ids": empresas,
            "p_inicio": ini_dt.isoformat(),
            "p_fim": fim_dt.isoformat(),
            "p_atendente": args.get("atendente_id"),
            "p_regras_painel": False,
        },
    )

    data = resumo if isinstance(resumo, dict) else {}
    faturamento = _pick(data, "faturamento", "total", "total_vendas", "receita", default=0)
    qtd_pedidos = _pick(data, "pedidos", "qtd_pedidos", "quantidade_pedidos", "ticket_count", default=0)
    ticket = _pick(data, "ticket_medio", "ticket", default=None)
    if ticket is None and faturamento and qtd_pedidos:
        try:
            ticket = float(faturamento) / max(float(qtd_pedidos), 1)
        except (TypeError, ValueError):
            ticket = None

    kpis = [
        {"label": "Faturamento", "value": money_br(faturamento)},
        {"label": "Pedidos", "value": str(qtd_pedidos)},
        {"label": "Ticket médio", "value": money_br(ticket) if ticket is not None else "—"},
    ]

    metodos_raw = _as_list(_pick(data, "por_metodo", "metodos", "pagamentos", "formas_pagamento", default=[]))
    metodos = []
    for row in metodos_raw[:12]:
        if not isinstance(row, dict):
            continue
        label = str(row.get("metodo") or row.get("label") or row.get("nome") or "—")
        valor = row.get("total") or row.get("valor") or row.get("value") or 0
        metodos.append({"label": label, "value": money_br(valor)})

    top_raw = _as_list(_pick(data, "mais_vendidos", "top_itens", "itens", "produtos", default=[]))
    top_itens = []
    for row in top_raw[:10]:
        if not isinstance(row, dict):
            continue
        label = str(row.get("nome") or row.get("label") or row.get("item") or "—")
        q = row.get("quantidade") or row.get("qtd")
        v = row.get("total") or row.get("valor")
        if q is not None and v is not None:
            val = f"{q} · {money_br(v)}"
        elif v is not None:
            val = money_br(v)
        else:
            val = str(q if q is not None else "—")
        top_itens.append({"label": label, "value": val})

    empresa_label = (
        str(args.get("empresa_nome") or "").strip()
        or (f"{len(empresas)} empresa(s)" if empresas else "Escopo atual")
    )
    titulo = str(args.get("titulo") or "Relatório de vendas").strip() or "Relatório de vendas"

    html = render_template(
        "relatorio_vendas.html",
        {
            "titulo": titulo,
            "empresa_label": empresa_label,
            "periodo_label": periodo_label,
            "gerado_em": now_sp_label(),
            "kpis": kpis,
            "metodos": metodos,
            "top_itens": top_itens,
        },
    )
    slug = re.sub(r"[^a-z0-9]+", "_", titulo.lower()).strip("_") or "relatorio_vendas"
    artifact = await save_html_export(
        tenant_id=tenant_id,
        session_id=session_id,
        filename=f"{slug}.html",
        html=html,
        title=titulo,
    )
    return {
        "ok": True,
        "artifact": artifact,
        "resumo": {
            "faturamento": faturamento,
            "pedidos": qtd_pedidos,
            "periodo": periodo_label,
        },
    }


async def gerar_proposta_comercial(
    *,
    args: dict[str, Any],
    tenant_id: str,
    session_id: str | None,
) -> dict[str, Any]:
    cliente = str(args.get("cliente") or args.get("cliente_nome") or "Cliente").strip() or "Cliente"
    validade = str(args.get("validade") or "7 dias").strip() or "7 dias"
    resumo = str(args.get("resumo_executivo") or args.get("resumo") or "").strip()
    itens_in = args.get("itens") or []
    itens: list[dict[str, Any]] = []
    if isinstance(itens_in, list):
        for raw in itens_in:
            if not isinstance(raw, dict):
                continue
            try:
                qtd = float(raw.get("qtd") if raw.get("qtd") is not None else raw.get("quantidade") or 1)
                unit = float(raw.get("unitario") if raw.get("unitario") is not None else raw.get("preco") or 0)
            except (TypeError, ValueError):
                continue
            nome = str(raw.get("nome") or raw.get("item") or "Item").strip() or "Item"
            itens.append({"nome": nome, "qtd": qtd, "unitario": unit})

    if not itens:
        raise ValueError("Informe ao menos um item com nome, quantidade e unitário.")

    total = sum(i["qtd"] * i["unitario"] for i in itens)
    html = render_template(
        "proposta_comercial.html",
        {
            "cliente": cliente,
            "validade": validade,
            "resumo_executivo": resumo,
            "itens": itens,
            "total": total,
        },
    )
    slug = re.sub(r"[^a-z0-9]+", "_", cliente.lower()).strip("_") or "cliente"
    artifact = await save_html_export(
        tenant_id=tenant_id,
        session_id=session_id,
        filename=f"proposta_{slug}.html",
        html=html,
        title=f"Proposta — {cliente}",
    )
    return {"ok": True, "artifact": artifact, "total": total, "itens": len(itens)}
