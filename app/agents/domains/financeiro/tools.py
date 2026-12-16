from __future__ import annotations

from typing import Any

from app.agents.callbacks.security import create_pending_action, hitl_tool_names
from app.agents.domains.financeiro.catalog import build_payload, by_name, tool_defs
from app.agents.domains.vendas.schemas import ToolResult
from app.core.supabase_client import SupabaseUserClient

FINANCEIRO_TOOL_DEFS = tool_defs()


def _is_uuidish(value: Any) -> bool:
    s = str(value or "").strip()
    if len(s) != 36 or s.count("-") != 4:
        return False
    hexpart = s.replace("-", "")
    return len(hexpart) == 32 and all(c in "0123456789abcdefABCDEF" for c in hexpart)


def _human(value: Any) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    if not s or _is_uuidish(s):
        return None
    return s


def _summary_financeiro(tool_name: str, args: dict[str, Any]) -> str:
    nome = _human(args.get("nome") or args.get("descricao") or args.get("titulo"))
    valor = args.get("valor")
    money = None
    try:
        if valor is not None:
            n = float(valor)
            money = f"R$ {n:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except (TypeError, ValueError):
        money = None

    labels = {
        "salvar_lancamento": "Salvar lançamento financeiro",
        "excluir_lancamento": "Excluir lançamento financeiro",
        "salvar_conta_financeira": "Salvar conta financeira",
        "excluir_conta_financeira": "Excluir conta financeira",
        "salvar_categoria_financeira": "Salvar categoria financeira",
        "excluir_categoria_financeira": "Excluir categoria financeira",
    }
    base = labels.get(tool_name)
    if not base:
        base = tool_name.replace("_", " ").strip()
        base = base[:1].upper() + base[1:] if base else "Ação financeira"

    partes = [base]
    if nome:
        partes.append(nome)
    if money:
        partes.append(f"({money})")
    return " ".join(partes)


async def run_financeiro_tool(
    *,
    tool_name: str,
    args: dict[str, Any],
    access_token: str,
    empresa_ids: list[str],
    tenant_id: str | None = None,
    user_id: str | None = None,
    session_id: str | None = None,
    batch_id: str | None = None,
) -> ToolResult:
    client = SupabaseUserClient(access_token)
    meta = by_name(tool_name)
    if not meta:
        return ToolResult(ok=False, message=f"Tool financeira desconhecida: {tool_name}")

    if not args.get("empresa_ids"):
        args["empresa_ids"] = empresa_ids
    if not args.get("empresa_id") and len(empresa_ids) == 1:
        args["empresa_id"] = empresa_ids[0]

    payload = build_payload(tool_name, args)

    if meta["kind"] == "hitl" or tool_name in hitl_tool_names():
        summary = _summary_financeiro(tool_name, args)
        pending = await create_pending_action(
            tenant_id=tenant_id or "",
            user_id=user_id or "",
            access_token=access_token,
            agent_domain="financeiro",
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
