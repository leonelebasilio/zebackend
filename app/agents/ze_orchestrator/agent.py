from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

from app.agents.callbacks.billing import after_model_callback, before_model_callback
from app.agents.callbacks.security import filter_tools_for_role
from app.agents.domains.atendimento.agent import build_atendimento_agent_bundle
from app.agents.domains.financeiro.agent import build_financeiro_agent_bundle
from app.agents.domains.financeiro.tools import FINANCEIRO_TOOL_DEFS, run_financeiro_tool
from app.agents.domains.vendas.agent import build_vendas_agent_bundle
from app.agents.domains.vendas.tools import VENDAS_TOOL_DEFS, run_vendas_tool
from app.core.config import get_settings
from app.core.supabase_client import SupabaseUserClient

logger = logging.getLogger(__name__)


_CONFIRM_RE = re.compile(
    r"^\s*(sim|sí|ok|pode|pode sim|isso|confirmo|confirma|quero|fa[cç]a|manda|vai|"
    r"pode abrir|pode adicionar|pode criar|claro|certo|uhum|afirmativo)[\s!.]*$",
    re.I,
)


def _detect_domain(message: str, requested: str | None) -> str:
    req = (requested or "vendas").strip().lower()
    if req in {"financeiro", "atendimento", "vendas"} and req != "auto":
        # Se o FE mandar domínio explícito diferente de vendas, respeita.
        if req != "vendas":
            return req
    lower = (message or "").lower().strip()
    # Confirmações curtas: mantém o domínio pedido (não “reinicia” o agente).
    if _CONFIRM_RE.match(lower):
        return req if req in {"financeiro", "atendimento", "vendas"} else "vendas"
    if any(
        w in lower
        for w in (
            "financeiro",
            "fluxo de caixa",
            "fluxo caixa",
            " dre",
            "dre ",
            "a receber",
            "a pagar",
            "título",
            "titulo",
        )
    ):
        return "financeiro"
    if any(w in lower for w in ("whatsapp", "instagram", "atendimento", "fila de conversa")):
        return "atendimento"
    return "vendas"


async def _load_agent_config(access_token: str, domain: str) -> dict[str, Any]:
    client = SupabaseUserClient(access_token)
    try:
        cfg = await client.rpc("agent_obter_config", {"p_domain": domain})
        if isinstance(cfg, dict):
            return cfg
    except Exception as exc:  # noqa: BLE001
        logger.warning("agent_configs: %s", exc)
    return {}


def _parse_tool_calls_from_text(text: str) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    for match in re.finditer(r"```tool_call\s*(\{.*?\})\s*```", text, re.DOTALL):
        try:
            calls.append(json.loads(match.group(1)))
        except json.JSONDecodeError:
            continue
    return calls


def _heuristic_intent(message: str, empresa_ids: list[str] | None = None) -> dict[str, Any] | None:
    """Fallback só quando o Gemini não está disponível ou não retornou tool call."""
    lower = (message or "").lower().strip()
    emp = (empresa_ids or [None])[0]

    if re.search(r"\b(list(e|ar)?|mostra|exiba|quais|ver|quantos?)\b.*\bpedidos?\b", lower) or (
        "pedido" in lower and "aberto" in lower
    ):
        status = "aberto" if "aberto" in lower else None
        if "cancelad" in lower:
            status = "cancelado"
        if "conclu" in lower:
            status = "concluido"
        return {"name": "listar_pedidos", "args": {"status": status, "limite": 30}}

    m = re.search(
        r"cancel[ae]\s+(?:o\s+)?pedido\s+([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})",
        lower,
    )
    if m:
        return {
            "name": "cancelar_pedido",
            "args": {"pedido_id": m.group(1), "motivo": "Solicitado pelo chat do agente"},
        }
    m2 = re.search(
        r"cancel[ae].*?([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})",
        lower,
    )
    if m2 and "pedido" in lower:
        return {
            "name": "cancelar_pedido",
            "args": {"pedido_id": m2.group(1), "motivo": "Solicitado pelo chat do agente"},
        }

    if emp and re.search(r"\b(cat[aá]logo|produtos?|itens?)\b", lower):
        return {"name": "buscar_catalogo", "args": {"empresa_id": emp, "texto": ""}}

    # Cliente sob demanda: só busca quando houver pedido explícito, extraindo o nome se citado.
    m_cli = re.search(
        r"\b(?:busc\w*|procur\w*|ach\w*|ficha|dados|detalh\w*|encontr\w*|cham\w*)\s+"
        r"(?:o\s+|a\s+|do\s+|da\s+)?(?:cliente\s+)?([A-ZÁÀÂÃÉÊÍÓÔÕÚÇa-záàâãéêíóôõúç]{2,}(?:\s+[A-ZÁÀÂÃÉÊÍÓÔÕÚÇa-záàâãéêíóôõúç]{2,})?)",
        message or "",
        re.I,
    )
    if re.search(r"\bclientes?\b", lower):
        nome_extraido: str | None = None
        m_named = re.search(
            r"\bcliente\s+(?:chamad[oa]\s+)?([A-ZÁÀÂÃÉÊÍÓÔÕÚÇa-záàâãéêíóôõúç]{2,}(?:\s+[A-ZÁÀÂÃÉÊÍÓÔÕÚÇa-záàâãéêíóôõúç]{2,})?)",
            message or "",
            re.I,
        )
        if m_named:
            cand = m_named.group(1).strip()
            if cand.lower() not in {"da", "do", "de", "na", "no", "em", "padaria", "novo", "nova", "lista", "todos"}:
                nome_extraido = cand
        elif m_cli:
            cand = m_cli.group(1).strip()
            if cand.lower() not in {"cliente", "clientes", "da", "do", "padaria"}:
                nome_extraido = cand
        return {"name": "listar_clientes", "args": {"texto": nome_extraido}}

    return None


def _compact_tool_payload(name: str, data: Any) -> Any:
    """Reduz payload para o modelo narrar sem despejar JSON bruto no usuário."""
    if name == "listar_pedidos" and isinstance(data, list):
        return {
            "quantidade": len(data),
            "pedidos": [
                {
                    "id": p.get("id"),
                    "numero": p.get("numero"),
                    "status": p.get("status"),
                    "total": p.get("total"),
                    "cliente": p.get("cliente_nome"),
                    "comanda": p.get("comanda_numero"),
                    "mesa": p.get("mesa_nome"),
                    "itens_qtd": p.get("itens_qtd"),
                    "atendente": p.get("atendente_nome"),
                }
                for p in data[:25]
                if isinstance(p, dict)
            ],
        }
    if name == "buscar_catalogo" and isinstance(data, list):
        return {
            "quantidade": len(data),
            "itens": [
                {
                    "id": i.get("id"),
                    "codigo": (
                        i.get("codigo_interno")
                        or i.get("codigo")
                        or i.get("sku")
                        or i.get("referencia")
                        or i.get("codigo_barras")
                    ),
                    "nome": i.get("nome") or i.get("nome_exibicao"),
                    "preco": i.get("preco_base") or i.get("preco") or i.get("preco_venda"),
                }
                for i in data[:20]
                if isinstance(i, dict)
            ],
        }
    if isinstance(data, list):
        return {"quantidade": len(data), "amostra": data[:15]}
    return data


def _uuidish(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    v = value.strip()
    if re.fullmatch(
        r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
        v,
        re.I,
    ):
        return v
    return None


def _extract_pedido_id(data: Any) -> str | None:
    if isinstance(data, dict):
        return _uuidish(str(data.get("id") or data.get("pedido_id") or ""))
    return None


def _extract_catalog_rows(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, list):
        return [r for r in data if isinstance(r, dict)]
    if isinstance(data, dict):
        for key in ("itens", "items", "amostra", "resultado"):
            rows = data.get(key)
            if isinstance(rows, list):
                return [r for r in rows if isinstance(r, dict)]
    return []


def _fold_pt(text: str) -> str:
    """Normaliza texto para comparação (minúsculas, sem acento)."""
    table = str.maketrans(
        "áàâãäéèêëíìîïóòôõöúùûüçñÁÀÂÃÄÉÈÊËÍÌÎÏÓÒÔÕÖÚÙÛÜÇÑ",
        "aaaaaeeeeiiiiooooouuuucnAAAAAEEEEIIIIOOOOOUUUUCN",
    )
    return (text or "").translate(table).lower().strip()


def _pick_catalog_item_id(rows: list[dict[str, Any]], sku_hint: str | None = None) -> str | None:
    if not rows:
        return None
    if sku_hint:
        hint_raw = sku_hint.strip()
        hint = hint_raw.upper()
        hint_fold = _fold_pt(hint_raw)
        scored: list[tuple[int, str]] = []
        for row in rows:
            code = str(
                row.get("codigo_interno")
                or row.get("codigo")
                or row.get("sku")
                or row.get("referencia")
                or row.get("codigo_barras")
                or ""
            ).upper()
            nome = str(row.get("nome") or row.get("nome_exibicao") or "")
            nome_u = nome.upper()
            nome_fold = _fold_pt(nome)
            item_id = _uuidish(str(row.get("id") or ""))
            if not item_id:
                continue
            if hint and (hint == code or hint in code):
                scored.append((100, item_id))
                continue
            if hint_fold and hint_fold == nome_fold:
                scored.append((95, item_id))
                continue
            tokens = [t for t in re.split(r"\s+", hint_fold) if len(t) >= 3]
            if tokens and all(t in nome_fold for t in tokens):
                extras = [
                    w
                    for w in re.split(r"\s+", nome_fold)
                    if len(w) >= 3 and w not in tokens and w not in {"com", "de", "da", "do", "e"}
                ]
                # Prefere o item mais curto/exato (evita "Combo pão de queijo + suco"
                # quando o pedido foi só "pão de queijo").
                score = 85 - min(40, len(extras) * 12) - min(10, max(0, len(nome_fold) - len(hint_fold)) // 4)
                scored.append((score, item_id))
                continue
            if hint_fold and hint_fold in nome_fold:
                scored.append((55, item_id))
                continue
            if hint and hint in nome_u:
                scored.append((50, item_id))
                continue
        if scored:
            scored.sort(key=lambda x: x[0], reverse=True)
            return scored[0][1]
    return _uuidish(str(rows[0].get("id") or ""))


def _line_items_from_text(*texts: str) -> list[tuple[str, float]]:
    """Extrai (SKU ou nome de produto, qtd) de frases do PDV/agente."""
    blob = "\n".join(t for t in texts if t)
    items: list[tuple[str, float]] = []
    seen: set[str] = set()

    def _add(key: str, qty: float) -> None:
        clean = re.sub(r"\s+", " ", (key or "").strip())
        if not clean:
            return
        mark = clean.upper()
        if mark in seen:
            return
        seen.add(mark)
        items.append((clean, max(qty, 0.001)))

    for mq in re.finditer(
        r"(\d+(?:[.,]\d+)?)\s*x\s*(?:item\s+)?([A-Za-z]{2,}-\d{3,})",
        blob,
        re.I,
    ):
        try:
            qty = float(mq.group(1).replace(",", "."))
        except ValueError:
            qty = 1.0
        _add(mq.group(2).upper(), qty)
    for m in re.finditer(r"(?<![A-Za-z0-9])([A-Za-z]{2,}-\d{3,})\b", blob, re.I):
        _add(m.group(1).upper(), 1.0)

    # Nomes naturais:
    # - "inserir um café expresso"
    # - "adiciona 2 pães de queijo"
    # - "inserir na comanda 14 um cafe expresso"
    # - "abre a comanda 16 e coloca um pão de queijo"
    if not items:
        verb = r"(?:adicion\w*|inclu\w*|coloc\w*|inser\w*|lan[cç]a\w*|anot\w*)"
        qty_art = (
            r"(?:(?P<qty>\d+(?:[.,]\d+)?)\s*(?:x|un(?:idade)?s?)?\s+)?"
            r"(?:(?:um|uma|uns|umas|o|a|os|as)\s+)?"
        )
        nome_pat = r"(?P<nome>[a-zA-ZÀ-ÿ0-9][a-zA-ZÀ-ÿ0-9\s\-']{1,60}?)"
        stop = r"(?=\s*(?:$|[.!?]| e (?:abr|adicion|inclu|coloc|inser)|[,;]| com | no pix| no cart))"
        patterns = [
            # verbo (+ na comanda/mesa N) + artigo/qtd + nome
            rf"\b{verb}\s+(?:(?:na|no|em)\s+(?:comanda|mesa)\s*\d+\s+)?{qty_art}{nome_pat}{stop}",
            # "abrir ... e <verbo> ..."
            rf"\b(?:abr\w*|abre|abrir)\b.{{0,80}}?\b{verb}\s+{qty_art}{nome_pat}{stop}",
        ]
        for pat in patterns:
            for m in re.finditer(pat, blob, re.I | re.S):
                nome = (m.group("nome") or "").strip(" .,!;:")
                if re.search(r"\b(comanda|mesa|pedido|cliente)\b", nome, re.I):
                    continue
                if len(nome) < 3:
                    continue
                qty_raw = m.groupdict().get("qty")
                try:
                    qty = float(str(qty_raw).replace(",", ".")) if qty_raw else 1.0
                except ValueError:
                    qty = 1.0
                _add(nome, qty)
                if items:
                    break
            if items:
                break
    return items


def _sku_and_qty_from_text(*texts: str) -> tuple[str | None, float]:
    items = _line_items_from_text(*texts)
    if not items:
        return None, 1.0
    return items[0][0], items[0][1]


def _catalog_rows_from_outputs(tool_outputs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for t in tool_outputs:
        if t.get("tool") not in {"buscar_catalogo", "listar_catalogo"} or not t.get("ok"):
            continue
        rows.extend(_extract_catalog_rows(t.get("data")))
    return rows


def _wants_add_item(message: str, history: list[dict[str, str]]) -> bool:
    blob = " ".join([message or ""] + [h.get("text") or "" for h in history[-6:]])
    return bool(
        re.search(
            r"\b(adicion|inclu|coloc|lan[cç]a|inser|1x|pad-\d+|item|produto|baguete)\w*\b",
            blob,
            re.I,
        )
    )


def _summarize_tool(name: str, data: Any, *, ok: bool = True, message: str | None = None) -> str:
    """Fallback local em linguagem natural (se a narração Gemini falhar)."""
    if not ok:
        return message or f"Não consegui concluir {name}."
    if name == "abrir_pedido" and isinstance(data, dict):
        num = data.get("numero") or "?"
        return f"Pedido #{num} aberto."
    if name == "adicionar_item_pedido" and isinstance(data, dict):
        num = data.get("numero") or "?"
        return f"Item incluído no pedido #{num}."
    if name == "listar_pedidos":
        rows = data if isinstance(data, list) else []
        if not rows:
            return "Não há pedidos com esse filtro no escopo atual."
        lines = [f"Há **{len(rows)}** pedido(s) aberto(s) agora:"]
        for p in rows[:12]:
            if not isinstance(p, dict):
                continue
            num = p.get("numero") or "?"
            total = p.get("total")
            cliente = p.get("cliente_nome") or "sem cliente"
            comanda = p.get("comanda_numero")
            extra = f", comanda {comanda}" if comanda else ""
            valor = f" — R$ {total}" if total is not None else ""
            lines.append(f"• Pedido #{num}{valor} — {cliente}{extra}")
        if len(rows) > 12:
            lines.append(f"… e mais {len(rows) - 12}.")
        return "\n".join(lines)
    if isinstance(data, list):
        return f"Encontrei {len(data)} registro(s) em {name}."
    if isinstance(data, dict):
        return f"Consulta {name} concluída."
    return f"Consulta {name} concluída."


def _truthful_fallback(
    tool_outputs: list[dict[str, Any]],
    *,
    wants_item: bool = False,
) -> str:
    """Mensagem amigável e honesta a partir do que realmente rodou."""
    ok_writes = [t for t in tool_outputs if t.get("ok") and t["tool"] in {
        "abrir_pedido", "adicionar_item_pedido", "alterar_item_pedido", "remover_item_pedido",
        "definir_comandas_pedido", "aplicar_desconto", "registrar_pagamento", "concluir_pedido",
    }]
    fails = [t for t in tool_outputs if not t.get("ok")]
    opened = any(t["tool"] == "abrir_pedido" and t.get("ok") for t in tool_outputs)
    added = any(t["tool"] == "adicionar_item_pedido" and t.get("ok") for t in tool_outputs)
    parts: list[str] = []
    for t in ok_writes:
        parts.append(_summarize_tool(t["tool"], t.get("data"), ok=True))
    for t in fails:
        # Se o item entrou no pedido já aberto, o erro de "abrir de novo" não importa ao cliente
        if (
            t["tool"] == "abrir_pedido"
            and added
            and "já está em outro pedido" in str(t.get("message") or "").lower()
        ):
            continue
        detail = str(t.get("message") or "erro no sistema")
        # Mensagem RPC costuma vir com JSON — resume
        m = re.search(r"'message': '([^']+)'", detail)
        if m:
            detail = m.group(1)
        parts.append(
            "Não consegui "
            + (
                "adicionar o item ao pedido"
                if t["tool"] == "adicionar_item_pedido"
                else ("abrir um pedido novo" if t["tool"] == "abrir_pedido" else f"concluir {t['tool']}")
            )
            + f": {detail}."
        )
    if wants_item and opened and not added and not any(
        t["tool"] == "adicionar_item_pedido" and not t.get("ok") for t in fails
    ):
        parts.append(
            "O pedido até foi aberto, mas o item ainda não entrou. "
            "Pode tentar de novo com o nome do produto (ex.: café expresso) "
            "ou o código interno (ex.: PAD-0017)?"
        )
    if not parts:
        return (
            "Não consegui concluir essa ação agora. "
            "Nada foi gravado neste passo — pode tentar de novo em instantes?"
        )
    return " ".join(parts)


async def _load_chat_history(
    access_token: str,
    session_id: str | None,
    current_message: str,
    *,
    limit: int = 24,
) -> list[dict[str, str]]:
    """Carrega turnos anteriores da sessão (sem repetir a msg atual já salva)."""
    if not session_id:
        return []
    client = SupabaseUserClient(access_token)
    try:
        rows = await client.rpc(
            "agent_listar_mensagens",
            {"p_session_id": session_id, "p_limite": limit},
        )
    except Exception as exc:  # noqa: BLE001
        logger.info("histórico indisponível: %s", exc)
        return []
    if not isinstance(rows, list):
        return []

    history: list[dict[str, str]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        role = str(row.get("role") or "")
        content = str(row.get("content") or "").strip()
        if not content or role not in {"user", "assistant", "system"}:
            continue
        if role == "system":
            # pending/anexo: resume curto para o modelo
            content = f"[sistema] {content[:400]}"
            role = "user"
        history.append({"role": role, "text": content[:1500]})

    # chat.py salva a mensagem do usuário antes do stream — remove o eco da atual
    cur = (current_message or "").strip()
    if history and cur and history[-1]["role"] == "user" and history[-1]["text"].strip() == cur:
        history = history[:-1]
    # limita aos últimos turnos
    return history[-limit:]


async def _load_attachment_parts(
    tenant_id: str,
    attachments: list[dict[str, Any]] | None,
) -> tuple[list[Any], list[str]]:
    """Carrega anexos do Storage do tenant para passar ao Gemini (imagem/PDF/texto)."""
    if not attachments or not tenant_id:
        return [], []
    from google.genai import types
    from app.api.v1.attachments import download_attachment_for_tenant

    parts: list[Any] = []
    notes: list[str] = []
    for att in attachments[:3]:
        path = str(att.get("path") or "").strip()
        filename = str(att.get("filename") or "anexo").strip()
        mime = str(att.get("mime") or "").strip().lower()
        rag_info = att.get("rag_indexed")
        if rag_info:
            notes.append(
                f"Anexo «{filename}» já foi indexado na base de conhecimento "
                f"({rag_info.get('chunks', 0)} trecho(s))."
            )
        if not path:
            continue
        try:
            content, detected = await download_attachment_for_tenant(tenant_id, path)
            final_mime = mime or detected
            if final_mime.startswith("image/") or final_mime == "application/pdf":
                parts.append(types.Part.from_bytes(data=content, mime_type=final_mime))
                notes.append(
                    f"Anexo multimodal recebido: «{filename}» ({final_mime}, {len(content)} bytes)."
                )
            else:
                try:
                    decoded = content.decode("utf-8")[:15_000]
                except UnicodeDecodeError:
                    decoded = content.decode("latin-1", errors="ignore")[:15_000]
                parts.append(
                    types.Part.from_text(
                        text=f"Conteúdo do anexo «{filename}» ({final_mime}):\n{decoded}"
                    )
                )
                notes.append(f"Anexo de texto recebido: «{filename}».")
        except Exception as exc:  # noqa: BLE001
            logger.warning("não foi possível carregar anexo %s: %s", path, exc)
            notes.append(f"Anexo «{filename}» não pôde ser lido do Storage ({exc}).")
    return parts, notes


async def _call_gemini(
    system: str,
    user_message: str,
    tools: list[dict],
    *,
    model_code: str | None = None,
    audio_bytes: bytes | None = None,
    audio_mime: str | None = None,
    history: list[dict[str, str]] | None = None,
    attachment_parts: list[Any] | None = None,
    attachment_notes: list[str] | None = None,
) -> tuple[str, int, int, list[dict]]:
    settings = get_settings()
    if not settings.gemini_configured:
        return "", 0, 0, []
    key = settings.gemini_api_key.strip()
    model = (model_code or settings.agente_modelo or "gemini-4-hydrogen").strip()

    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=key)
        decls = [
            types.FunctionDeclaration(
                name=t["name"],
                description=t.get("description", ""),
                parameters=t.get("parameters") or {"type": "object", "properties": {}},
            )
            for t in tools
        ]
        config = types.GenerateContentConfig(
            system_instruction=system
            + "\n\nSe a última mensagem do usuário for confirmação curta (sim/ok/pode), "
            "CONTINUE a ação proposta no histórico: chame as tools de mutação agora "
            "(ex.: abrir_pedido + adicionar_item_pedido). Não reinicie. Não peça confirmação outra vez. "
            "Consultas sozinhas não bastam quando o usuário já autorizou a operação.",
            tools=[types.Tool(function_declarations=decls)] if decls else None,
            temperature=0.2,
        )

        contents: list[Any] = []
        for turn in history or []:
            role = "user" if turn.get("role") == "user" else "model"
            text = (turn.get("text") or "").strip()
            if not text:
                continue
            contents.append(types.Content(role=role, parts=[types.Part.from_text(text=text)]))

        if audio_bytes:
            hint = (user_message or "").strip() or (
                "Ouça o áudio do usuário em português do Brasil. "
                "Entenda o pedido e use as tools necessárias. "
                "Não peça para o usuário digitar de novo o que já foi falado."
            )
            user_parts: list[Any] = [
                types.Part.from_bytes(data=audio_bytes, mime_type=audio_mime or "audio/webm"),
            ]
            if attachment_parts:
                user_parts.extend(attachment_parts)
            if attachment_notes:
                hint = "\n".join(attachment_notes) + "\n\n" + hint
            user_parts.append(types.Part.from_text(text=hint))
            contents.append(types.Content(role="user", parts=user_parts))
            timeout_s = 55
        else:
            user_parts = list(attachment_parts or [])
            msg_text = user_message
            if attachment_notes:
                msg_text = "\n".join(attachment_notes) + "\n\n" + msg_text
            user_parts.append(types.Part.from_text(text=msg_text))
            contents.append(types.Content(role="user", parts=user_parts))
            timeout_s = 50 if attachment_parts else (35 if history else 25)

        def _run():
            return client.models.generate_content(
                model=model,
                contents=contents,
                config=config,
            )

        resp = await asyncio.wait_for(asyncio.to_thread(_run), timeout=timeout_s)
        text = getattr(resp, "text", None) or ""
        fn_calls: list[dict] = []
        for cand in getattr(resp, "candidates", None) or []:
            content = getattr(cand, "content", None)
            for part in getattr(content, "parts", None) or []:
                fc = getattr(part, "function_call", None)
                if fc:
                    fn_calls.append({"name": fc.name, "args": dict(fc.args or {})})
        usage = getattr(resp, "usage_metadata", None)
        inp = int(getattr(usage, "prompt_token_count", 0) or 0) if usage else 0
        out = int(getattr(usage, "candidates_token_count", 0) or 0) if usage else 0
        return text, inp, out, fn_calls
    except Exception as exc:  # noqa: BLE001
        logger.exception("Gemini falhou: %s", exc)
        return "", 0, 0, []


async def _narrate_tool_results(
    *,
    system: str,
    user_message: str,
    tool_outputs: list[dict[str, Any]],
    model_code: str,
    history: list[dict[str, str]] | None = None,
) -> tuple[str, int, int]:
    """Segunda passagem: transforma resultado das tools em resposta para o usuário final."""
    settings = get_settings()
    if not settings.gemini_configured or not tool_outputs:
        return "", 0, 0

    compact = [
        {
            "tool": t["tool"],
            "ok": bool(t.get("ok")),
            "resultado": _compact_tool_payload(t["tool"], t.get("data")) if t.get("ok") else None,
            "erro": t.get("message") if not t.get("ok") else None,
        }
        for t in tool_outputs
    ]
    hist_txt = ""
    if history:
        hist_txt = "Contexto recente da conversa:\n" + "\n".join(
            f"- {h.get('role')}: {h.get('text')}" for h in history[-6:]
        ) + "\n\n"
    prompt = (
        f"{hist_txt}"
        "O usuário perguntou:\n"
        f"{user_message}\n\n"
        "Resultado REAL das tools neste turno (JSON compacto):\n"
        f"{json.dumps(compact, ensure_ascii=False, default=str)}\n\n"
        "Responda em português do Brasil, em linguagem natural, objetiva e amigável, "
        "para o usuário final do balcão. "
        "NÃO devolva JSON. NÃO invente dados. "
        "Só confirme ações com ok=true. Se ok=false ou a tool não rodou, diga com clareza "
        "e de forma amigável que NÃO foi possível concluir (ex.: item não foi incluído). "
        "Nunca diga que adicionou item se adicionar_item_pedido não estiver ok=true. "
        "Se só abriu o pedido e o item falhou, diga as duas coisas."
    )

    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=settings.gemini_api_key.strip())
        config = types.GenerateContentConfig(
            system_instruction=system
            + "\nNeste turno você só narra resultados já obtidos. Sem chamar tools.",
            temperature=0.3,
        )

        def _run():
            return client.models.generate_content(
                model=model_code or settings.agente_modelo,
                contents=prompt,
                config=config,
            )

        resp = await asyncio.wait_for(asyncio.to_thread(_run), timeout=25)
        text = (getattr(resp, "text", None) or "").strip()
        usage = getattr(resp, "usage_metadata", None)
        inp = int(getattr(usage, "prompt_token_count", 0) or 0) if usage else 0
        out = int(getattr(usage, "candidates_token_count", 0) or 0) if usage else 0
        return text, inp, out
    except Exception as exc:  # noqa: BLE001
        logger.exception("Narração Gemini falhou: %s", exc)
        return "", 0, 0


def _chunk_tokens(text: str, size: int = 80) -> list[str]:
    return [text[i : i + size] for i in range(0, len(text), size)] if text else []


async def stream_chat_turn(
    *,
    message: str,
    tenant_id: str,
    user_id: str,
    access_token: str,
    role: str | None,
    empresa_ids: list[str],
    session_id: str | None = None,
    domain: str = "vendas",
    audio_bytes: bytes | None = None,
    audio_mime: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Gera eventos SSE: status | token | pending_action | done | error."""
    settings = get_settings()
    sid = session_id or str(uuid4())
    yield {"event": "session", "data": {"session_id": sid}}
    yield {
        "event": "status",
        "data": {
            "text": (
                "Analisando anexo…"
                if attachments
                else ("Ouvindo áudio…" if audio_bytes else "Pensando…")
            )
        },
    }

    try:
        await before_model_callback(access_token)
    except Exception as exc:  # noqa: BLE001
        yield {"event": "error", "data": {"message": str(getattr(exc, "detail", exc))}}
        yield {"event": "done", "data": {"session_id": sid, "pending_actions": [], "billing": None}}
        return

    if not empresa_ids:
        yield {
            "event": "token",
            "data": {
                "text": (
                    "Não há empresa no escopo atual. No topo do app, selecione a Padaria "
                    "(CNPJ 87.598.798/7654-34) e tente de novo.\n"
                )
            },
        }

    resolved_domain = _detect_domain(message, domain)
    cfg = await _load_agent_config(access_token, resolved_domain)
    rules = cfg.get("business_rules") or None
    model_code = (cfg.get("model_code") or settings.agente_modelo or "gemini-4-hydrogen").strip()

    if resolved_domain == "financeiro":
        bundle = build_financeiro_agent_bundle(rules)
        tool_defs = FINANCEIRO_TOOL_DEFS
    elif resolved_domain == "atendimento":
        bundle = build_atendimento_agent_bundle(rules)
        tool_defs = []
    else:
        bundle = build_vendas_agent_bundle(rules)
        tool_defs = VENDAS_TOOL_DEFS

    yield {"event": "status", "data": {"text": f"Domínio: {resolved_domain}"}}

    if resolved_domain == "atendimento":
        # Sem tools: responde só com o prompt (Gemini ou texto fixo).
        pass

    allowed_names = filter_tools_for_role(role, [t["name"] for t in tool_defs]) if tool_defs else []
    # Financeiro: leituras liberadas para todos os papéis do módulo agente
    if resolved_domain == "financeiro":
        allowed_names = [t["name"] for t in tool_defs]
    tools = [t for t in tool_defs if t["name"] in allowed_names]

    history = await _load_chat_history(access_token, sid, message)
    if history:
        yield {"event": "status", "data": {"text": f"Contexto: {len(history)} msg(s)"}}

    fn_calls: list[dict] = []
    text = ""
    inp = 0
    out = 0

    write_tool_names = {
        t["name"]
        for t in (tool_defs or [])
        if t["name"] in allowed_names
        and t["name"]
        in {
            "abrir_pedido",
            "adicionar_item_pedido",
            "alterar_item_pedido",
            "remover_item_pedido",
            "definir_cliente_pedido",
            "definir_comandas_pedido",
            "transferir_pedido_mesa",
            "transferir_pedido_comanda",
            "mesclar_pedidos",
            "aplicar_desconto",
            "registrar_pagamento",
            "estornar_pagamento",
            "enviar_itens_preparo",
            "concluir_pedido",
            "cancelar_pedido",
        }
    }

    attachment_parts, attachment_notes = await _load_attachment_parts(tenant_id, attachments)

    if settings.gemini_configured:
        text, inp, out, fn_calls = await _call_gemini(
            bundle["system_prompt"],
            message,
            tools,
            model_code=model_code,
            audio_bytes=audio_bytes,
            audio_mime=audio_mime,
            history=history,
            attachment_parts=attachment_parts or None,
            attachment_notes=attachment_notes or None,
        )
        logger.info(
            "chat gemini model=%s text_len=%s tools=%s audio=%s hist=%s msg=%r",
            model_code,
            len(text or ""),
            [c.get("name") for c in fn_calls],
            bool(audio_bytes),
            len(history),
            message[:80],
        )
        if not fn_calls and text:
            fn_calls = _parse_tool_calls_from_text(text)

        if not fn_calls and not audio_bytes:
            again = _heuristic_intent(message, empresa_ids)
            if again and again["name"] in allowed_names:
                fn_calls = [again]
        if not fn_calls and not text:
            text = (
                "Não consegui gerar resposta pelo modelo agora. "
                "Tente de novo em instantes ou reformule a pergunta."
            )
    else:
        if resolved_domain == "atendimento":
            text = (
                "O módulo de Atendimento (WhatsApp/Instagram em fila única) ainda está em construção. "
                "Por enquanto use Vendas no chat ou o menu Atendimento quando a fila estiver ativa."
            )
        else:
            heuristic = _heuristic_intent(message, empresa_ids)
            if heuristic and heuristic["name"] in allowed_names:
                fn_calls = [heuristic]
            else:
                text = (
                    "O Gemini não está configurado no backend (GEMINI_API_KEY). "
                    "Configure a chave e reinicie o uvicorn para conversar livremente."
                )

    is_confirm = bool(_CONFIRM_RE.match((message or "").strip()))
    wants_item = _wants_add_item(message, history)

    # Em confirmação (“sim”), NÃO emitir texto do modelo sem tools — evita falso positivo.
    streamed_raw_text = False
    if text and not fn_calls and not is_confirm:
        for piece in _chunk_tokens(text):
            yield {"event": "token", "data": {"text": piece}}
        streamed_raw_text = True

    pending_cards: list[dict[str, Any]] = []
    tool_outputs: list[dict[str, Any]] = []
    wrote_ok = False
    hitl_batches: dict[str, str] = {}

    def _batch_id_for(tool_name: str, calls: list[dict]) -> str | None:
        """Mesma tool HITL ≥2 vezes no lote → um batch_id compartilhado."""
        from app.agents.callbacks.security import hitl_tool_names

        if tool_name not in hitl_tool_names():
            return None
        count = sum(1 for c in calls if c.get("name") == tool_name)
        if count < 2:
            return None
        if tool_name not in hitl_batches:
            hitl_batches[tool_name] = str(uuid4())
        return hitl_batches[tool_name]

    async def _exec_one(
        call: dict, *, sibling_calls: list[dict] | None = None
    ) -> AsyncIterator[dict[str, Any]]:
        nonlocal wrote_ok
        name = call.get("name")
        args = dict(call.get("args") or {})
        if name not in allowed_names:
            yield {"event": "error", "data": {"message": f"Tool não permitida para o papel: {name}"}}
            return
        args.setdefault("conta_id", tenant_id)
        # Escopo confiável do request — ignora empresa_ids inventados pelo modelo
        # (slug/CNPJ textual quebra UUID nas RPCs).
        if empresa_ids:
            args["empresa_ids"] = list(empresa_ids)
            if args.get("empresa_id") not in empresa_ids:
                args["empresa_id"] = empresa_ids[0]
        else:
            args["empresa_ids"] = []
            args.pop("empresa_id", None)

        batch_id = _batch_id_for(name, sibling_calls or [call])

        yield {"event": "status", "data": {"text": f"Consultando {name}…"}}

        try:
            if resolved_domain == "financeiro":
                result = await run_financeiro_tool(
                    tool_name=name,
                    args=args,
                    access_token=access_token,
                    empresa_ids=empresa_ids,
                    tenant_id=tenant_id,
                    user_id=user_id,
                    session_id=sid,
                    batch_id=batch_id,
                )
            else:
                result = await run_vendas_tool(
                    tool_name=name,
                    args=args,
                    access_token=access_token,
                    tenant_id=tenant_id,
                    user_id=user_id,
                    empresa_ids=empresa_ids,
                    session_id=sid,
                    batch_id=batch_id,
                )
        except Exception as exc:  # noqa: BLE001
            logger.exception("tool %s falhou", name)
            msg = str(getattr(exc, "detail", exc))
            tool_outputs.append({"tool": name, "data": None, "ok": False, "message": msg})
            yield {"event": "error", "data": {"message": f"Falha em {name}: {msg}"}}
            return

        if result.pending_action:
            pending_cards.append(result.pending_action)
            yield {"event": "pending_action", "data": result.pending_action}
            yield {
                "event": "token",
                "data": {
                    "text": f"{result.message or 'Ação enviada para a Central de Aprovações.'}\n"
                },
            }
            return

        if getattr(result, "artifact", None):
            art = result.artifact if isinstance(result.artifact, dict) else {}
            yield {"event": "artifact", "data": art}
            yield {
                "event": "token",
                "data": {
                    "text": (
                        f"{result.message or 'Documento pronto.'} "
                        "Abra o painel ao lado para visualizar e exportar.\n"
                    )
                },
            }
            tool_outputs.append(
                {"tool": name, "data": result.data, "ok": result.ok, "message": result.message}
            )
            yield {
                "event": "tool_result",
                "data": {
                    "tool": name,
                    "ok": result.ok,
                    "summary": result.message or "Artifact gerado",
                    "artifact": True,
                },
            }
            return

        if name in write_tool_names and result.ok:
            wrote_ok = True

        tool_outputs.append(
            {"tool": name, "data": result.data, "ok": result.ok, "message": result.message}
        )
        yield {
            "event": "tool_result",
            "data": {
                "tool": name,
                "ok": result.ok,
                "summary": _summarize_tool(
                    name, result.data, ok=result.ok, message=result.message
                ),
                "count": len(result.data) if isinstance(result.data, list) else None,
            },
        }

    for call in fn_calls:
        async for ev in _exec_one(call, sibling_calls=fn_calls):
            yield ev

    # 2ª rodada: após leituras / “sim”, executar mutações de verdade
    write_intent = bool(
        re.search(
            r"\b(adicion|abra|abrir|coloque|lan[cç]a|cancele|cancelar|mescl|transf|"
            r"desconto|pague|pagar|conclu|registre|defina|vincule|inser)\w*\b",
            message or "",
            re.I,
        )
    )
    need_followup = (
        settings.gemini_configured
        and resolved_domain == "vendas"
        and not wrote_ok
        and not pending_cards
        and (is_confirm or write_intent or wants_item)
        and not audio_bytes
    )

    async def _follow_mutations(prompt: str) -> AsyncIterator[dict[str, Any]]:
        nonlocal inp, out, text
        t_f, i_f, o_f, calls_f = await _call_gemini(
            bundle["system_prompt"],
            prompt,
            tools,
            model_code=model_code,
            history=history + [{"role": "user", "text": message}],
        )
        inp += i_f
        out += o_f
        if not calls_f and t_f:
            # Ignora texto-só em follow-up de mutação (falso positivo)
            logger.info("follow-up sem tools (texto ignorado): %s", t_f[:120])
            return
        if not calls_f:
            return
        already = {t["tool"] for t in tool_outputs}
        new_calls = [
            c
            for c in calls_f
            if c.get("name") in write_tool_names or c.get("name") not in already
        ]
        writes = [c for c in new_calls if c.get("name") in write_tool_names]
        batch_calls = writes or new_calls
        for call in batch_calls:
            async for ev in _exec_one(call, sibling_calls=batch_calls):
                yield ev

    if need_followup:
        yield {"event": "status", "data": {"text": "Aplicando ação com os dados consultados…"}}
        compact = [
            {
                "tool": t["tool"],
                "ok": t.get("ok", True),
                "resultado": _compact_tool_payload(t["tool"], t.get("data")),
                "erro": t.get("message") if not t.get("ok", True) else None,
            }
            for t in tool_outputs
        ]
        hist_snip = [
            {"role": h.get("role"), "text": (h.get("text") or "")[:500]}
            for h in history[-8:]
        ]
        follow_msg = (
            f"Mensagem do usuário: {message}\n\n"
            f"Contexto recente: {json.dumps(hist_snip, ensure_ascii=False)}\n\n"
            "Resultado das tools já executadas neste turno (JSON):\n"
            f"{json.dumps(compact, ensure_ascii=False, default=str)}\n\n"
            "O usuário pediu a ação. Execute AGORA, nesta ordem:\n"
            "1) listar_comandas (ou listar_mesas) e achar o UUID pelo número.\n"
            "2) listar_pedidos status=aberto: se a comanda JÁ tem pedido, use esse pedido_id; "
            "se estiver LIVRE, chame abrir_pedido com comanda_id.\n"
            "3) buscar_catalogo pelos códigos (PAD-…) e chame adicionar_item_pedido "
            "uma vez por item (várias function calls no mesmo turno).\n"
            "Não peça confirmação. Não invente sucesso em texto — chame tools. Use UUIDs reais."
        )
        async for ev in _follow_mutations(follow_msg):
            yield ev

    def _comanda_num_from_context() -> int | None:
        blob = "\n".join([message or ""] + [h.get("text") or "" for h in history[-8:]])
        m = re.search(r"\bcomandas?\s*(?:n[ºo°\.]*\s*)?(\d+)\b", blob, re.I)
        if m:
            return int(m.group(1))
        m2 = re.search(r"\b(?:na|nº|n°)\s*comanda\s*(\d+)\b", blob, re.I)
        return int(m2.group(1)) if m2 else None

    def _pedido_id_from_outputs(comanda_num: int | None = None) -> str | None:
        for t in reversed(tool_outputs):
            if not t.get("ok"):
                continue
            if t["tool"] in {"abrir_pedido", "obter_pedido"}:
                pid = _extract_pedido_id(t.get("data"))
                if pid:
                    return pid
            if t["tool"] == "listar_pedidos" and isinstance(t.get("data"), list):
                for row in t["data"]:
                    if not isinstance(row, dict):
                        continue
                    if comanda_num is not None:
                        cn = row.get("comanda_numero")
                        try:
                            if int(cn) != int(comanda_num):
                                continue
                        except (TypeError, ValueError):
                            continue
                    pid = _extract_pedido_id(row)
                    if pid:
                        return pid
        return None

    def _comanda_id_from_outputs(comanda_num: int | None) -> str | None:
        if comanda_num is None:
            return None
        for t in reversed(tool_outputs):
            if t["tool"] != "listar_comandas" or not t.get("ok"):
                continue
            rows = t.get("data") if isinstance(t.get("data"), list) else []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                try:
                    if int(row.get("numero")) == int(comanda_num):
                        return _uuidish(str(row.get("id") or ""))
                except (TypeError, ValueError):
                    continue
        return None

    # Recuperação determinística: abrir pedido se comanda livre + incluir 1..N itens
    async def _ensure_add_item() -> AsyncIterator[dict[str, Any]]:
        if "adicionar_item_pedido" not in allowed_names:
            return
        if not wants_item:
            return

        line_items = _line_items_from_text(
            message,
            *[h.get("text") or "" for h in history[-8:]],
        )
        if not line_items:
            return

        added_ok = [
            t for t in tool_outputs if t["tool"] == "adicionar_item_pedido" and t.get("ok")
        ]
        added_skus = {(t.get("meta") or {}).get("sku") for t in added_ok if (t.get("meta") or {}).get("sku")}
        pending_items = [(sku, qty) for sku, qty in line_items if sku not in added_skus]
        if not pending_items and added_ok:
            return
        # Se o modelo já adicionou item(ns) neste turno e o pedido do usuário
        # só citava nome(s) — não SKU PAD-… — não recupera de novo (evita duplicar).
        if added_ok and pending_items:
            only_names = all(not re.fullmatch(r"[A-Za-z]{2,}-\d{3,}", sku, re.I) for sku, _ in pending_items)
            if only_names and len(added_ok) >= len(pending_items):
                return
            if only_names and len(line_items) == 1:
                return

        comanda_num = _comanda_num_from_context()
        pedido_id = _pedido_id_from_outputs(comanda_num)

        # Localizar pedido aberto da comanda (se houver)
        if not pedido_id and comanda_num is not None and "listar_pedidos" in allowed_names:
            yield {"event": "status", "data": {"text": "Verificando pedido da comanda…"}}
            async for ev in _exec_one(
                {
                    "name": "listar_pedidos",
                    "args": {"status": "aberto", "limite": 50, "conta_id": tenant_id},
                }
            ):
                yield ev
            pedido_id = _pedido_id_from_outputs(comanda_num)

        # Comanda livre → abrir pedido novo
        if not pedido_id and comanda_num is not None and "abrir_pedido" in allowed_names:
            comanda_id = _comanda_id_from_outputs(comanda_num)
            if not comanda_id and "listar_comandas" in allowed_names:
                yield {"event": "status", "data": {"text": f"Localizando comanda {comanda_num}…"}}
                async for ev in _exec_one(
                    {"name": "listar_comandas", "args": {"empresa_ids": empresa_ids}}
                ):
                    yield ev
                comanda_id = _comanda_id_from_outputs(comanda_num)
            if not comanda_id:
                tool_outputs.append(
                    {
                        "tool": "abrir_pedido",
                        "data": None,
                        "ok": False,
                        "message": f"Não achei a comanda {comanda_num} no escopo.",
                    }
                )
                return
            if not empresa_ids:
                tool_outputs.append(
                    {
                        "tool": "abrir_pedido",
                        "data": None,
                        "ok": False,
                        "message": "Selecione uma empresa no topo do app para abrir o pedido.",
                    }
                )
                return
            yield {"event": "status", "data": {"text": f"Abrindo pedido na comanda {comanda_num}…"}}
            async for ev in _exec_one(
                {
                    "name": "abrir_pedido",
                    "args": {
                        "empresa_id": empresa_ids[0],
                        "comanda_id": comanda_id,
                        "origem": "agente",
                    },
                }
            ):
                yield ev
            pedido_id = _pedido_id_from_outputs(comanda_num)
            # Se falhou porque já existe pedido (corrida), relistar
            if not pedido_id:
                async for ev in _exec_one(
                    {
                        "name": "listar_pedidos",
                        "args": {"status": "aberto", "limite": 50, "conta_id": tenant_id},
                    }
                ):
                    yield ev
                pedido_id = _pedido_id_from_outputs(comanda_num)

        if not pedido_id:
            tool_outputs.append(
                {
                    "tool": "adicionar_item_pedido",
                    "data": None,
                    "ok": False,
                    "message": (
                        "Não consegui abrir nem localizar um pedido"
                        + (f" na comanda {comanda_num}." if comanda_num else ".")
                    ),
                }
            )
            return

        # Resolver e incluir cada SKU / nome de produto
        for sku_hint, qty in pending_items:
            item_id = _pick_catalog_item_id(_catalog_rows_from_outputs(tool_outputs), sku_hint)
            if not item_id and empresa_ids and "buscar_catalogo" in allowed_names:
                yield {"event": "status", "data": {"text": f"Buscando {sku_hint} no catálogo…"}}
                async for ev in _exec_one(
                    {
                        "name": "buscar_catalogo",
                        "args": {"empresa_id": empresa_ids[0], "texto": sku_hint},
                    }
                ):
                    yield ev
                item_id = _pick_catalog_item_id(_catalog_rows_from_outputs(tool_outputs), sku_hint)
            if not item_id:
                tool_outputs.append(
                    {
                        "tool": "adicionar_item_pedido",
                        "data": None,
                        "ok": False,
                        "message": f"Não achei o produto {sku_hint} no catálogo.",
                        "meta": {"sku": sku_hint},
                    }
                )
                continue

            yield {
                "event": "status",
                "data": {"text": f"Incluindo {qty:g}× {sku_hint} no pedido…"},
            }
            before = len(tool_outputs)
            async for ev in _exec_one(
                {
                    "name": "adicionar_item_pedido",
                    "args": {
                        "pedido_id": pedido_id,
                        "item_id": item_id,
                        "quantidade": qty,
                    },
                }
            ):
                yield ev
            # marca SKU/nome no último output de add
            for t in tool_outputs[before:]:
                if t["tool"] == "adicionar_item_pedido":
                    t["meta"] = {**(t.get("meta") or {}), "sku": sku_hint, "quantidade": qty}

    if resolved_domain == "vendas" and (is_confirm or write_intent or wants_item):
        # 3ª rodada Gemini se ainda faltou adicionar após abrir
        tools_ok = {t["tool"] for t in tool_outputs if t.get("ok")}
        if (
            settings.gemini_configured
            and "abrir_pedido" in tools_ok
            and "adicionar_item_pedido" not in tools_ok
            and wants_item
        ):
            yield {"event": "status", "data": {"text": "Adicionando item ao pedido…"}}
            ped_out = next(t for t in tool_outputs if t["tool"] == "abrir_pedido" and t.get("ok"))
            cat_bits = [
                t
                for t in tool_outputs
                if t["tool"] in {"buscar_catalogo", "listar_catalogo"} and t.get("ok")
            ]
            round3 = (
                "O pedido já foi aberto. Chame APENAS adicionar_item_pedido "
                "com pedido_id e item_id (catálogo) corretos. "
                "Se ainda não tiver o item_id, chame buscar_catalogo com o nome do produto "
                "(ex.: café expresso) e em seguida adicionar_item_pedido.\n"
                f"abrir_pedido → {json.dumps(_compact_tool_payload('abrir_pedido', ped_out.get('data')), ensure_ascii=False, default=str)}\n"
            )
            if cat_bits:
                last_cat = cat_bits[-1]
                round3 += (
                    f"{last_cat['tool']} → "
                    + json.dumps(
                        _compact_tool_payload(last_cat["tool"], last_cat.get("data")),
                        ensure_ascii=False,
                        default=str,
                    )
                    + "\n"
                )
            round3 += "Não peça confirmação. Sem texto sem tool."
            async for ev in _follow_mutations(round3):
                yield ev

        async for ev in _ensure_add_item():
            yield ev

    # Narração final — só com base no que realmente rodou
    if tool_outputs or pending_cards:
        yield {"event": "status", "data": {"text": "Preparando resposta…"}}
        narrated, n_in, n_out = await _narrate_tool_results(
            system=bundle["system_prompt"],
            user_message=message,
            tool_outputs=tool_outputs,
            model_code=model_code,
            history=history,
        )
        inp += n_in
        out += n_out
        final = narrated.strip() if narrated else _truthful_fallback(
            tool_outputs, wants_item=wants_item
        )
        # Cinto de segurança: se pediu item e não adicionou, não deixe narrativa inventar
        added_ok = any(
            t["tool"] == "adicionar_item_pedido" and t.get("ok") for t in tool_outputs
        )
        if wants_item and not added_ok:
            final = _truthful_fallback(tool_outputs, wants_item=True)
        if final:
            for piece in _chunk_tokens(final):
                yield {"event": "token", "data": {"text": piece}}
    elif is_confirm and not wrote_ok:
        msg = (
            "Não consegui concluir essa confirmação agora — nada foi gravado neste passo. "
            "Pode repetir o pedido (comanda + código do produto) que eu tento de novo?"
        )
        for piece in _chunk_tokens(msg):
            yield {"event": "token", "data": {"text": piece}}
    elif text and not fn_calls and streamed_raw_text:
        pass  # já emitido
    elif not text and not tool_outputs and not pending_cards:
        yield {"event": "token", "data": {"text": "Não consegui produzir uma resposta útil neste turno."}}

    billing = None
    try:
        billing = await after_model_callback(
            access_token=access_token,
            session_id=sid,
            model_code=model_code,
            input_tokens=inp or 40,
            output_tokens=out or max(len(text) // 4, 20),
            agent_domain=resolved_domain,
            origem="chat",
            empresa_ids=empresa_ids,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("billing after: %s", exc)
        yield {"event": "error", "data": {"message": str(getattr(exc, "detail", exc))}}

    yield {
        "event": "done",
        "data": {
            "session_id": sid,
            "pending_actions": pending_cards,
            "billing": billing,
            "tools_run": [t["tool"] for t in tool_outputs],
            "domain": resolved_domain,
            "mutated": wrote_ok,
            "entities": [resolved_domain] if wrote_ok else [],
        },
    }
