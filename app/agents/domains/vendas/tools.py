from __future__ import annotations

from typing import Any

from app.agents.callbacks.security import create_pending_action, hitl_tool_names
from app.agents.domains.vendas.catalog import VENDAS_CATALOG, build_payload, by_name, tool_defs
from app.agents.domains.vendas.schemas import ToolResult
from app.core.supabase_client import SupabaseUserClient

VENDAS_TOOL_DEFS = tool_defs()


def _is_uuidish(value: Any) -> bool:
    s = str(value or "").strip()
    if len(s) != 36 or s.count("-") != 4:
        return False
    hexpart = s.replace("-", "")
    return len(hexpart) == 32 and all(c in "0123456789abcdefABCDEF" for c in hexpart)


def _human(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if float(value).is_integer():
            return str(int(value))
        return str(value)
    s = str(value).strip()
    if not s or _is_uuidish(s):
        return None
    return s


def _money(value: Any) -> str | None:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return f"R$ {n:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _item_blob(args: dict[str, Any]) -> dict[str, Any]:
    item = args.get("item")
    if isinstance(item, dict):
        return item
    payload_item = args.get("p_item")
    if isinstance(payload_item, dict):
        return payload_item
    return {}


def _nome_catalogo(args: dict[str, Any]) -> str | None:
    blob = _item_blob(args)
    return _human(args.get("nome") or blob.get("nome") or blob.get("name"))


def _summary(tool_name: str, args: dict[str, Any]) -> str:
    blob = _item_blob(args)
    nome = _nome_catalogo(args)
    numero = _human(args.get("numero") or args.get("comanda_numero") or args.get("mesa_numero"))
    pedido_ref = _human(args.get("pedido_numero") or args.get("pedido_ref") or args.get("numero_pedido"))
    motivo = _human(args.get("motivo"))
    qtd = args.get("quantidade")
    valor = args.get("valor") or args.get("preco") or blob.get("preco")

    if tool_name == "cancelar_pedido":
        alvo = f"pedido {pedido_ref}" if pedido_ref else "pedido"
        if motivo:
            return f"Cancelar {alvo} — {motivo}"
        return f"Cancelar {alvo}"

    if tool_name == "excluir_comanda":
        if numero:
            return f"Excluir a Comanda {numero}"
        return "Excluir comanda"

    if tool_name == "excluir_mesa":
        if numero or _human(args.get("nome")):
            return f"Excluir a Mesa {numero or _human(args.get('nome'))}"
        return "Excluir mesa"

    if tool_name == "excluir_ambiente":
        n = _human(args.get("nome"))
        return f"Excluir ambiente {n}" if n else "Excluir ambiente"

    if tool_name == "excluir_cliente":
        n = _human(args.get("nome"))
        return f"Excluir cliente {n}" if n else "Excluir cliente"

    if tool_name == "excluir_item_catalogo":
        return f"Excluir produto {nome}" if nome else "Excluir produto do catálogo"

    if tool_name == "excluir_categoria_catalogo":
        n = _human(args.get("nome"))
        return f"Excluir categoria {n}" if n else "Excluir categoria"

    if tool_name == "excluir_comentario_cliente":
        return "Excluir comentário de cliente"

    if tool_name in {"remover_item_pedido", "excluir_item_pedido"}:
        item_n = _human(args.get("item_numero") or args.get("sequencia") or args.get("linha"))
        if item_n and pedido_ref:
            return f"Excluir o item {item_n} do pedido {pedido_ref}"
        if item_n:
            return f"Excluir o item {item_n}"
        if nome:
            return f"Excluir {nome} do pedido"
        return "Excluir item do pedido"

    if tool_name == "salvar_item_catalogo":
        acao = "Atualizar" if args.get("id") or blob.get("id") else "Adicionar"
        tipo = _human(args.get("tipo") or blob.get("tipo")) or "produto"
        if nome and _money(valor):
            return f"{acao} {tipo} {nome} ({_money(valor)})"
        if nome:
            return f"{acao} {tipo} {nome}"
        return f"{acao} item no catálogo"

    if tool_name == "salvar_categoria_catalogo":
        n = _human(args.get("nome"))
        acao = "Atualizar" if args.get("id") else "Criar"
        return f"{acao} categoria {n}" if n else f"{acao} categoria"

    if tool_name == "salvar_cliente":
        n = _human(args.get("nome"))
        acao = "Atualizar" if args.get("id") else "Salvar"
        return f"{acao} cliente {n}" if n else f"{acao} cliente"

    if tool_name == "salvar_comentario_cliente":
        return "Salvar comentário de cliente"

    if tool_name == "salvar_mesa":
        n = _human(args.get("nome"))
        acao = "Atualizar" if args.get("id") else "Salvar"
        return f"{acao} mesa {n}" if n else f"{acao} mesa"

    if tool_name == "salvar_ambiente":
        n = _human(args.get("nome"))
        acao = "Atualizar" if args.get("id") else "Salvar"
        return f"{acao} ambiente {n}" if n else f"{acao} ambiente"

    if tool_name == "salvar_config_vendas":
        return "Alterar configuração de vendas"

    if tool_name == "criar_comandas_faixa":
        ini, fim = args.get("inicial"), args.get("final")
        if ini is not None and fim is not None:
            return f"Criar comandas {ini}–{fim}"
        return "Criar faixa de comandas"

    if tool_name == "criar_mesas_faixa":
        if qtd is not None:
            return f"Criar {qtd} mesas"
        return "Criar mesas"

    if tool_name == "abrir_pedido":
        if numero:
            return f"Abrir pedido na comanda {numero}"
        mesa = _human(args.get("mesa_nome") or args.get("mesa_numero"))
        if mesa:
            return f"Abrir pedido na mesa {mesa}"
        return "Abrir pedido"

    if tool_name == "adicionar_item_pedido":
        q = _human(qtd) or "1"
        alvo = f"à comanda {numero}" if numero else (f"ao pedido {pedido_ref}" if pedido_ref else "ao pedido")
        if nome:
            return f"Adicionar {nome} (x{q}) {alvo}"
        return f"Adicionar item {alvo}"

    if tool_name == "alterar_item_pedido":
        if nome and qtd is not None:
            return f"Alterar {nome} para quantidade {qtd}"
        if qtd is not None:
            return f"Alterar quantidade do item para {qtd}"
        return "Alterar item do pedido"

    if tool_name == "aplicar_desconto":
        m = _money(valor)
        if m and pedido_ref:
            return f"Desconto de {m} no pedido {pedido_ref}"
        if m:
            return f"Aplicar desconto de {m}"
        return "Aplicar desconto"

    if tool_name == "registrar_pagamento":
        m = _money(valor)
        metodo = _human(args.get("metodo"))
        partes = ["Registrar pagamento"]
        if m:
            partes.append(m)
        if metodo:
            partes.append(f"({metodo})")
        return " ".join(partes)

    if tool_name == "estornar_pagamento":
        return f"Estornar pagamento — {motivo}" if motivo else "Estornar pagamento"

    if tool_name == "enviar_itens_preparo":
        return f"Enviar pedido {pedido_ref} para preparo" if pedido_ref else "Enviar itens para preparo"

    if tool_name == "concluir_pedido":
        return f"Concluir pedido {pedido_ref}" if pedido_ref else "Concluir pedido"

    if tool_name == "mesclar_pedidos":
        return "Juntar pedidos"

    if tool_name == "definir_cliente_pedido":
        n = _human(args.get("cliente_nome") or args.get("nome"))
        if n:
            return f"Vincular cliente {n} ao pedido"
        return "Definir cliente do pedido"

    if tool_name == "transferir_pedido_mesa":
        return "Transferir pedido de mesa"

    if tool_name == "transferir_pedido_comanda":
        return "Transferir pedido de comanda"

    if tool_name == "definir_comandas_pedido":
        return "Definir comandas do pedido"

    if tool_name == "vincular_mesa_comanda":
        return "Vincular comanda à mesa"

    if tool_name == "desvincular_mesa_comanda":
        return "Desvincular comanda da mesa"

    if tool_name == "abrir_caixa":
        m = _money(args.get("saldo_abertura") or args.get("saldo"))
        return f"Abrir caixa com {m}" if m else "Abrir caixa"

    if tool_name == "lancar_movimento_caixa":
        tipo = _human(args.get("tipo")) or "movimento"
        m = _money(valor)
        if m:
            return f"Lançar {tipo} de {m} no caixa"
        return f"Lançar {tipo} no caixa"

    if tool_name == "conferir_caixa_pagamento":
        metodo = _human(args.get("metodo"))
        return f"Conferir {metodo} no caixa" if metodo else "Conferir pagamento no caixa"

    if tool_name == "fechar_caixa":
        m = _money(args.get("saldo_contado"))
        return f"Fechar caixa (contado {m})" if m else "Fechar caixa"

    # Fallback amigável: verbo a partir do nome, sem expor snake_case cru
    label = tool_name.replace("_", " ").strip()
    return label[:1].upper() + label[1:] if label else "Confirmar ação"


async def run_vendas_tool(
    *,
    tool_name: str,
    args: dict[str, Any],
    access_token: str,
    tenant_id: str,
    user_id: str,
    empresa_ids: list[str],
    session_id: str | None = None,
    batch_id: str | None = None,
) -> ToolResult:
    client = SupabaseUserClient(access_token)
    meta = by_name(tool_name)
    if not meta:
        return ToolResult(ok=False, message=f"Tool desconhecida: {tool_name}")

    # injeta contexto
    if not args.get("empresa_ids"):
        args["empresa_ids"] = empresa_ids
    if not args.get("empresa_id") and len(empresa_ids) == 1:
        args["empresa_id"] = empresa_ids[0]
    if not args.get("conta_id"):
        args["conta_id"] = tenant_id

    if meta["kind"] == "agent":
        try:
            if tool_name == "gerar_relatorio_vendas":
                from app.agents.artifacts.vendas_reports import gerar_relatorio_vendas

                data = await gerar_relatorio_vendas(
                    args=args,
                    access_token=access_token,
                    tenant_id=tenant_id,
                    empresa_ids=empresa_ids,
                    session_id=session_id,
                )
                art = data.get("artifact") if isinstance(data, dict) else None
                return ToolResult(
                    ok=True,
                    data=data,
                    artifact=art if isinstance(art, dict) else None,
                    message=f"Relatório pronto: {(art or {}).get('title') or 'vendas'}",
                )
            if tool_name == "gerar_proposta_comercial":
                from app.agents.artifacts.vendas_reports import gerar_proposta_comercial

                data = await gerar_proposta_comercial(
                    args=args,
                    tenant_id=tenant_id,
                    session_id=session_id,
                )
                art = data.get("artifact") if isinstance(data, dict) else None
                return ToolResult(
                    ok=True,
                    data=data,
                    artifact=art if isinstance(art, dict) else None,
                    message=f"Proposta pronta: {(art or {}).get('title') or 'comercial'}",
                )
            return ToolResult(ok=False, message=f"Tool de agente sem handler: {tool_name}")
        except Exception as exc:  # noqa: BLE001
            return ToolResult(ok=False, message=str(getattr(exc, "detail", exc)))

    payload = build_payload(tool_name, args)

    if tool_name in hitl_tool_names() or meta["kind"] == "hitl":
        summary = _summary(tool_name, args)
        pending = await create_pending_action(
            tenant_id=tenant_id,
            user_id=user_id,
            access_token=access_token,
            agent_domain="vendas",
            tool_name=tool_name,
            action_summary=summary,
            payload_json=payload,
            session_id=session_id,
            batch_id=batch_id,
        )
        return ToolResult(ok=True, pending_action=pending, message=f"Ação pendente de aprovação: {summary}")

    try:
        data = await client.rpc(tool_name, payload)
        return ToolResult(ok=True, data=data)
    except Exception as exc:  # noqa: BLE001
        return ToolResult(ok=False, message=str(getattr(exc, "detail", exc)))


# evita import circular em testes / introspecção
_ = VENDAS_CATALOG
