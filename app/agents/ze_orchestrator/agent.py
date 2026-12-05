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

    if re.search(r"\b(clientes?)\b", lower):
        return {"name": "listar_clientes", "args": {"texto": None}}

    return None


def _compact_tool_payload(name: str, data: Any) -> Any:
    """Reduz payload para o modelo narrar sem despejar JSON bruto no usuário."""
    if name == "listar_pedidos" and isinstance(data, list):
        return {
            "quantidade": len(data),
            "pedidos": [
                {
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
    if isinstance(data, list):
        return {"quantidade": len(data), "amostra": data[:15]}
    return data


def _summarize_tool(name: str, data: Any) -> str:
    """Fallback local em linguagem natural (se a narração Gemini falhar)."""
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


async def _call_gemini(
    system: str,
    user_message: str,
    tools: list[dict],
    *,
    model_code: str | None = None,
    audio_bytes: bytes | None = None,
    audio_mime: str | None = None,
    history: list[dict[str, str]] | None = None,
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
            contents.append(
                types.Content(
                    role="user",
                    parts=[
                        types.Part.from_bytes(data=audio_bytes, mime_type=audio_mime or "audio/webm"),
                        types.Part.from_text(text=hint),
                    ],
                )
            )
            timeout_s = 55
        else:
            contents.append(
                types.Content(role="user", parts=[types.Part.from_text(text=user_message)])
            )
            timeout_s = 35 if history else 25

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
        {"tool": t["tool"], "resultado": _compact_tool_payload(t["tool"], t.get("data"))}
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
        "Você já consultou/alterou o sistema. Segue o resultado das tools (JSON compacto):\n"
        f"{json.dumps(compact, ensure_ascii=False, default=str)}\n\n"
        "Responda em português do Brasil, em linguagem natural, objetiva e amigável, "
        "para o usuário final do balcão. "
        "NÃO devolva JSON. NÃO invente dados. "
        "Se for contagem, diga o número com clareza; se listar, use bullets curtos "
        "(número do pedido, valor, cliente). "
        "Se executou abertura/alteração de pedido, confirme o que foi feito (sem pedir aprovação)."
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
) -> AsyncIterator[dict[str, Any]]:
    """Gera eventos SSE: status | token | pending_action | done | error."""
    settings = get_settings()
    sid = session_id or str(uuid4())
    yield {"event": "session", "data": {"session_id": sid}}
    yield {"event": "status", "data": {"text": "Ouvindo áudio…" if audio_bytes else "Pensando…"}}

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

    if settings.gemini_configured:
        text, inp, out, fn_calls = await _call_gemini(
            bundle["system_prompt"],
            message,
            tools,
            model_code=model_code,
            audio_bytes=audio_bytes,
            audio_mime=audio_mime,
            history=history,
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

    # Resposta direta do modelo (sem tools) — já em linguagem natural
    if text and not fn_calls:
        for piece in _chunk_tokens(text):
            yield {"event": "token", "data": {"text": piece}}

    pending_cards: list[dict[str, Any]] = []
    tool_outputs: list[dict[str, Any]] = []
    wrote = False

    async def _exec_one(call: dict) -> AsyncIterator[dict[str, Any]]:
        nonlocal wrote
        name = call.get("name")
        args = dict(call.get("args") or {})
        if name not in allowed_names:
            yield {"event": "error", "data": {"message": f"Tool não permitida para o papel: {name}"}}
            return
        args.setdefault("conta_id", tenant_id)
        if not args.get("empresa_ids"):
            args["empresa_ids"] = empresa_ids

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
                )
        except Exception as exc:  # noqa: BLE001
            logger.exception("tool %s falhou", name)
            msg = str(getattr(exc, "detail", exc))
            yield {"event": "error", "data": {"message": f"Falha em {name}: {msg}"}}
            yield {"event": "token", "data": {"text": f"Não consegui executar {name}: {msg}\n"}}
            return

        if name in write_tool_names:
            wrote = True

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

        tool_outputs.append(
            {"tool": name, "data": result.data, "ok": result.ok, "message": result.message}
        )
        yield {
            "event": "tool_result",
            "data": {
                "tool": name,
                "ok": result.ok,
                "summary": _summarize_tool(name, result.data)
                if result.ok
                else (result.message or "falha"),
                "count": len(result.data) if isinstance(result.data, list) else None,
            },
        }

    for call in fn_calls:
        async for ev in _exec_one(call):
            yield ev

    # 2ª rodada: após leituras (ex.: “sim” / “adicione na comanda”), mutações com IDs reais
    write_intent = bool(
        re.search(
            r"\b(adicion|abra|abrir|coloque|lan[cç]a|cancele|cancelar|mescl|transf|"
            r"desconto|pague|pagar|conclu|registre|defina|vincule)\w*\b",
            message or "",
            re.I,
        )
    )
    need_followup = (
        settings.gemini_configured
        and tool_outputs
        and not wrote
        and not pending_cards
        and (is_confirm or write_intent)
        and not audio_bytes
    )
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
        follow_msg = (
            f"Mensagem do usuário: {message}\n\n"
            "Resultado das tools já executadas neste turno (JSON):\n"
            f"{json.dumps(compact, ensure_ascii=False, default=str)}\n\n"
            "Com esses dados, execute AGORA as mutações necessárias. "
            "Se a intenção for abrir pedido E adicionar item, chame "
            "abrir_pedido e adicionar_item_pedido juntos (várias function calls). "
            "Para adicionar_item_pedido use o pedido_id retornado por abrir_pedido "
            "(se ainda não abriu, abra primeiro) e o id do item do catálogo. "
            "Use UUIDs reais do JSON. Não peça confirmação. Sem Central para criar/alterar."
        )

        async def _follow_mutations(prompt: str) -> None:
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
                text = t_f
            if not calls_f:
                return
            already = {t["tool"] for t in tool_outputs}
            new_calls = [
                c
                for c in calls_f
                if c.get("name") in write_tool_names or c.get("name") not in already
            ]
            # Preferir mutações se o modelo misturar com leituras
            writes = [c for c in new_calls if c.get("name") in write_tool_names]
            for call in writes or new_calls:
                async for ev in _exec_one(call):
                    yield ev

        async for ev in _follow_mutations(follow_msg):
            yield ev

        # 3ª rodada: pediu item e o pedido abriu sem adicionar_item
        tools_done = {t["tool"] for t in tool_outputs}
        if (
            "abrir_pedido" in tools_done
            and "adicionar_item_pedido" not in tools_done
            and any(t["tool"] == "buscar_catalogo" for t in tool_outputs)
        ):
            yield {"event": "status", "data": {"text": "Adicionando item ao pedido…"}}
            ped_out = next(t for t in tool_outputs if t["tool"] == "abrir_pedido")
            cat_out = next(t for t in tool_outputs if t["tool"] == "buscar_catalogo")
            round3 = (
                "O pedido já foi aberto. Agora chame APENAS adicionar_item_pedido "
                "com pedido_id e item_id (catalogo) corretos.\n"
                f"abrir_pedido → {json.dumps(_compact_tool_payload('abrir_pedido', ped_out.get('data')), ensure_ascii=False, default=str)}\n"
                f"buscar_catalogo → {json.dumps(_compact_tool_payload('buscar_catalogo', cat_out.get('data')), ensure_ascii=False, default=str)}\n"
                "Quantidade 1. Não peça confirmação."
            )
            async for ev in _follow_mutations(round3):
                yield ev

    # Narração final em linguagem natural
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
        final = narrated.strip() if narrated else "\n".join(
            _summarize_tool(t["tool"], t.get("data")) for t in tool_outputs
        )
        if final:
            for piece in _chunk_tokens(final):
                yield {"event": "token", "data": {"text": piece}}
    elif text and not fn_calls:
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
        },
    }
