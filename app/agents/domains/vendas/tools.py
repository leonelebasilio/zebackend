from __future__ import annotations

from typing import Any

from app.agents.callbacks.security import create_pending_action, hitl_tool_names
from app.agents.domains.vendas.catalog import VENDAS_CATALOG, build_payload, by_name, tool_defs
from app.agents.domains.vendas.schemas import ToolResult
from app.core.supabase_client import SupabaseUserClient

VENDAS_TOOL_DEFS = tool_defs()


def _summary(tool_name: str, args: dict[str, Any]) -> str:
    if tool_name == "cancelar_pedido":
        return f"Cancelar pedido {args.get('pedido_id')} — {args.get('motivo') or 'sem motivo'}"
    if tool_name == "abrir_pedido":
        return f"Abrir pedido na empresa {args.get('empresa_id')}"
    if tool_name == "salvar_cliente":
        return f"Salvar cliente {args.get('nome')}"
    if tool_name == "salvar_mesa":
        return f"Salvar mesa {args.get('nome')}"
    if tool_name == "criar_comandas_faixa":
        return f"Criar comandas {args.get('inicial')}–{args.get('final')}"
    if tool_name == "criar_mesas_faixa":
        return f"Criar {args.get('quantidade')} mesas"
    if tool_name == "salvar_config_vendas":
        return f"Alterar configuração de vendas da empresa {args.get('empresa_id')}"
    if tool_name == "adicionar_item_pedido":
        return f"Adicionar item ao pedido {args.get('pedido_id')}"
    if tool_name == "aplicar_desconto":
        return f"Desconto R$ {args.get('valor')} no pedido {args.get('pedido_id')}"
    return f"Executar {tool_name}"


async def run_vendas_tool(
    *,
    tool_name: str,
    args: dict[str, Any],
    access_token: str,
    tenant_id: str,
    user_id: str,
    empresa_ids: list[str],
    session_id: str | None = None,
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
        )
        return ToolResult(ok=True, pending_action=pending, message=f"Ação pendente de aprovação: {summary}")

    try:
        data = await client.rpc(tool_name, payload)
        return ToolResult(ok=True, data=data)
    except Exception as exc:  # noqa: BLE001
        return ToolResult(ok=False, message=str(getattr(exc, "detail", exc)))


def listar_capacidades() -> list[str]:
    return [f"{t['name']} ({t['kind']})" for t in VENDAS_CATALOG]
