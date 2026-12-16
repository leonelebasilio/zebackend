"""WebSocket Gemini Live + Google ADK (`runner.run_live`)."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from google.adk.agents import LiveRequestQueue
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from app.agents.callbacks.live_billing import check_tenant_credits, record_live_usage
from app.agents.ze_orchestrator.live_agent import build_ze_orchestrator_for_user
from app.core.adk_live_patch import apply_adk_live_audio_protocol_patch
from app.core.auth import verify_supabase_jwt
from app.core.config import get_settings
from app.core.live_session import LiveSessionGuard, build_live_run_config, watchdog_loop
from app.core.supabase_client import SupabaseUserClient

router = APIRouter()
logger = logging.getLogger(__name__)

APP_NAME = "ze_agente"
# SessionService compartilhado no processo (stateless multi-tenant via session_id).
_session_service = InMemorySessionService()


async def _salvar_transcript(
    access_token: str,
    session_id: str,
    role: str,
    text: str,
) -> None:
    if not text.strip():
        return
    client = SupabaseUserClient(access_token)
    try:
        await client.rpc(
            "agent_salvar_mensagem",
            {
                "p_session_id": session_id,
                "p_role": role,
                "p_content": text.strip(),
                "p_meta": {"channel": "voice_live"},
            },
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("salvar transcript live: %s", exc)


async def _ensure_chat_session(access_token: str, session_id: str | None, domain: str) -> str:
    client = SupabaseUserClient(access_token)
    if session_id:
        try:
            row = await client.rpc("agent_obter_sessao", {"p_id": session_id})
            if isinstance(row, dict) and row.get("id"):
                return str(row["id"])
        except Exception:  # noqa: BLE001
            pass
    row = await client.rpc("agent_criar_sessao", {"p_domain": domain or "vendas", "p_title": "Conversa ao vivo"})
    if isinstance(row, dict) and row.get("id"):
        return str(row["id"])
    return session_id or str(uuid4())


def _audio_mime_ok(mime: str | None) -> bool:
    if not mime:
        return False
    return mime.startswith("audio/pcm") or mime.startswith("audio/l16")


@router.websocket("/live")
async def voice_live_endpoint(websocket: WebSocket) -> None:
    apply_adk_live_audio_protocol_patch()
    await websocket.accept()
    settings = get_settings()
    live_queue: LiveRequestQueue | None = None
    guard = LiveSessionGuard.from_settings()
    watchdog_task: asyncio.Task | None = None
    user_ctx = None
    session_id = ""
    live_model_id = ""
    domain = "vendas"
    empresa_ids: list[str] = []
    pending_bus = None

    async def _close_soft(code: int = 1000, reason: str = "") -> None:
        nonlocal live_queue
        guard.closed = True
        if live_queue is not None:
            try:
                live_queue.close()
            except Exception:  # noqa: BLE001
                pass
        try:
            await websocket.close(code=code, reason=reason[:120] if reason else "")
        except Exception:  # noqa: BLE001
            pass

    async def _on_watchdog(reason: str) -> None:
        try:
            await websocket.send_json(
                {
                    "type": "error",
                    "code": reason,
                    "message": (
                        "Sessão encerrada por inatividade."
                        if reason == "idle_timeout"
                        else "Limite máximo da chamada ao vivo atingido."
                    ),
                }
            )
        except Exception:  # noqa: BLE001
            pass
        await _close_soft(code=4003 if reason == "idle_timeout" else 4004, reason=reason)

    try:
        # 1) Auth no primeiro frame
        try:
            init_raw = await asyncio.wait_for(websocket.receive_text(), timeout=10.0)
            init_msg = json.loads(init_raw)
        except Exception:  # noqa: BLE001
            await _close_soft(4001, "Invalid auth")
            return

        if init_msg.get("type") != "auth" or not init_msg.get("token"):
            await _close_soft(4001, "Unauthorized")
            return

        try:
            user_ctx = await verify_supabase_jwt(str(init_msg["token"]))
        except Exception:  # noqa: BLE001
            await _close_soft(4001, "Invalid auth")
            return

        if not user_ctx.tenant_id:
            await websocket.send_json(
                {"type": "error", "code": "no_tenant", "message": "Usuário sem conta/tenant."}
            )
            await _close_soft(4001, "No tenant")
            return

        if not settings.gemini_configured:
            await websocket.send_json(
                {
                    "type": "error",
                    "code": "gemini_not_configured",
                    "message": "GEMINI_API_KEY não configurada no backend.",
                }
            )
            await _close_soft(1013, "Gemini missing")
            return

        # 2) Créditos
        if not await check_tenant_credits(user_ctx.access_token, settings.live_min_credits):
            await websocket.send_json(
                {
                    "type": "credits_exhausted",
                    "message": "Saldo de créditos insuficiente para iniciar conversa por voz.",
                }
            )
            await _close_soft(4002, "credits")
            return

        domain = str(init_msg.get("domain") or "vendas")
        current_route = str(init_msg.get("current_route") or "/")
        empresa_ids = list(init_msg.get("empresa_ids") or user_ctx.empresa_ids or [])
        await websocket.send_json(
            {"type": "tool_status", "agent": domain, "message": "Conferindo sua conta…"}
        )
        session_id = await _ensure_chat_session(
            user_ctx.access_token, init_msg.get("session_id"), domain
        )
        if not empresa_ids:
            await websocket.send_json(
                {
                    "type": "error",
                    "code": "no_empresa",
                    "message": "Selecione uma empresa no topo do app para eu consultar pedidos e comandas.",
                }
            )
            await _close_soft(4005, "no_empresa")
            return

        # 3) Orquestrador ADK
        await websocket.send_json(
            {
                "type": "tool_status",
                "agent": domain,
                "message": "Preparando o Zé e as ferramentas…",
            }
        )
        bundle = await build_ze_orchestrator_for_user(
            user_ctx=user_ctx,
            mode="live",
            current_route=current_route,
            domain=domain,
            empresa_ids=empresa_ids,
            session_id=session_id,
        )
        live_model_id = bundle.live_model_id
        pending_bus = bundle.pending_bus

        runner = Runner(
            app_name=APP_NAME,
            agent=bundle.agent,
            session_service=_session_service,
            auto_create_session=True,
        )

        state = {
            "tenant_id": user_ctx.tenant_id,
            "user_id": user_ctx.user_id,
            "role": user_ctx.role,
            "access_token": user_ctx.access_token,
            "current_route": current_route,
            "channel": "voice_live",
            "empresa_ids": empresa_ids,
            "session_id": session_id,
        }
        # Garante sessão ADK com state
        existing = await _session_service.get_session(
            app_name=APP_NAME, user_id=user_ctx.user_id, session_id=session_id
        )
        if existing is None:
            await _session_service.create_session(
                app_name=APP_NAME,
                user_id=user_ctx.user_id,
                session_id=session_id,
                state=state,
            )
        else:
            # atualiza state mutável
            try:
                existing.state.update(state)
            except Exception:  # noqa: BLE001
                pass

        live_cfg = bundle.live_config or {}
        voice_name = str(live_cfg.get("voice_name") or "Aoede")
        run_config = build_live_run_config(voice_name=voice_name)
        live_queue = LiveRequestQueue()
        await websocket.send_json(
            {
                "type": "tool_status",
                "agent": domain,
                "message": "Abrindo o microfone…",
            }
        )
        await websocket.send_json(
            {
                "type": "ready",
                "session_id": session_id,
                "model": live_model_id,
                "tools": len(bundle.tool_names),
                "empresas": len(empresa_ids),
                "voice_name": voice_name,
                "character_name": live_cfg.get("character_name") or "Zé",
                "kickoff_text": bundle.kickoff_text,
                "language_code": live_cfg.get("language_code") or "pt-BR",
            }
        )
        guard.touch()
        watchdog_task = asyncio.create_task(watchdog_loop(guard, on_close=_on_watchdog))

        async def flush_pending() -> None:
            if pending_bus is None:
                return
            for ev in pending_bus.drain():
                try:
                    await websocket.send_json(ev)
                except Exception:  # noqa: BLE001
                    break

        async def upstream_task() -> None:
            assert live_queue is not None
            audio_chunks = 0
            audio_bytes = 0
            try:
                while not guard.closed:
                    message = await websocket.receive()
                    guard.touch()
                    if message.get("type") == "websocket.disconnect":
                        break
                    if message.get("bytes") is not None:
                        raw = message["bytes"]
                        audio_chunks += 1
                        audio_bytes += len(raw)
                        if audio_chunks == 1 or audio_chunks % 50 == 0:
                            logger.info(
                                "live upstream pcm chunks=%s bytes=%s last=%s model=%s",
                                audio_chunks,
                                audio_bytes,
                                len(raw),
                                live_model_id,
                            )
                        live_queue.send_realtime(
                            types.Blob(
                                data=raw,
                                mime_type="audio/pcm;rate=16000",
                            )
                        )
                    elif message.get("text"):
                        payload = json.loads(message["text"])
                        ptype = payload.get("type")
                        if ptype == "ping":
                            await websocket.send_json({"type": "pong"})
                        elif ptype == "end_turn":
                            await websocket.send_json(
                                {
                                    "type": "tool_status",
                                    "agent": domain,
                                    "message": "Processando o que você falou…",
                                }
                            )
                            try:
                                live_queue.send_activity_end()
                            except Exception:  # noqa: BLE001
                                try:
                                    live_queue.send_audio_stream_end()
                                except Exception:  # noqa: BLE001
                                    pass
                        elif ptype == "activity_start":
                            try:
                                live_queue.send_activity_start()
                            except Exception:  # noqa: BLE001
                                pass
                        elif ptype == "text" and payload.get("text"):
                            live_queue.send_content(
                                types.Content(
                                    role="user",
                                    parts=[types.Part.from_text(text=str(payload["text"]))],
                                )
                            )
                            await _salvar_transcript(
                                user_ctx.access_token, session_id, "user", str(payload["text"])
                            )
                        elif ptype == "attachment" and payload.get("path"):
                            from app.api.v1.attachments import download_attachment_for_tenant
                            from app.api.v1.knowledge import index_attachment_into_rag

                            att_path = str(payload.get("path") or "")
                            att_name = str(payload.get("filename") or "anexo")
                            att_mime = str(payload.get("mime") or "").lower()
                            att_prompt = str(payload.get("prompt") or "").strip()
                            save_rag = bool(payload.get("save_to_rag"))
                            await websocket.send_json(
                                {
                                    "type": "tool_status",
                                    "agent": domain,
                                    "message": f"Lendo anexo {att_name}…",
                                }
                            )
                            try:
                                content_bytes, detected_mime = await download_attachment_for_tenant(
                                    str(user_ctx.tenant_id or ""), att_path
                                )
                                final_mime = att_mime or detected_mime
                                rag_note = ""
                                if save_rag:
                                    rag_res = await index_attachment_into_rag(
                                        access_token=user_ctx.access_token,
                                        tenant_id=str(user_ctx.tenant_id or ""),
                                        path=att_path,
                                        title=att_name,
                                        domain=domain,
                                        filename=att_name,
                                        mime=final_mime,
                                    )
                                    rag_note = f" (Também indexado na base de conhecimento com {rag_res.get('chunks', 0)} trecho(s).)"
                                parts: list[Any] = []
                                if final_mime.startswith("image/") or final_mime == "application/pdf":
                                    parts.append(types.Part.from_bytes(data=content_bytes, mime_type=final_mime))
                                else:
                                    try:
                                        txt = content_bytes.decode("utf-8")[:12_000]
                                    except UnicodeDecodeError:
                                        txt = content_bytes.decode("latin-1", errors="ignore")[:12_000]
                                    parts.append(types.Part.from_text(text=f"Conteúdo de {att_name}:\n{txt}"))
                                instr = (
                                    att_prompt
                                    or f"Recebi o anexo «{att_name}». Analise o conteúdo e diga em voz curta como ajudar (ex.: propor cadastro de itens via salvar_item_catalogo se for cardápio)."
                                ) + rag_note
                                parts.append(types.Part.from_text(text=instr))
                                live_queue.send_content(types.Content(role="user", parts=parts))
                                await _salvar_transcript(
                                    user_ctx.access_token,
                                    session_id,
                                    "user",
                                    f"[Anexo na chamada: {att_name}] {att_prompt}".strip(),
                                )
                            except Exception as exc:  # noqa: BLE001
                                logger.warning("anexo live falhou: %s", exc)
                                await websocket.send_json(
                                    {
                                        "type": "error",
                                        "code": "attachment_error",
                                        "message": "Não consegui ler o anexo na chamada.",
                                    }
                                )
                    await flush_pending()
            except WebSocketDisconnect:
                pass
            except Exception as exc:  # noqa: BLE001
                logger.info("upstream live encerrado: %s", exc)
            finally:
                try:
                    live_queue.close()
                except Exception:  # noqa: BLE001
                    pass

        async def downstream_task() -> None:
            assert live_queue is not None and user_ctx is not None
            try:
                async for event in runner.run_live(
                    user_id=user_ctx.user_id,
                    session_id=session_id,
                    live_request_queue=live_queue,
                    run_config=run_config,
                ):
                    if guard.closed:
                        break

                    await flush_pending()

                    if getattr(event, "interrupted", False):
                        await websocket.send_json({"type": "interrupted"})
                        continue

                    usage = getattr(event, "usage_metadata", None)
                    if usage is not None:
                        has_balance = await record_live_usage(
                            access_token=user_ctx.access_token,
                            session_id=session_id,
                            model_id=live_model_id,
                            usage=usage,
                            empresa_ids=empresa_ids,
                            agent_domain=domain,
                        )
                        if not has_balance:
                            await websocket.send_json(
                                {
                                    "type": "credits_exhausted",
                                    "message": "Seus créditos acabaram.",
                                }
                            )
                            live_queue.close()
                            break

                    # Transcrições dedicadas do Live
                    in_tr = getattr(event, "input_transcription", None)
                    if in_tr is not None:
                        text = getattr(in_tr, "text", None) or ""
                        finished = bool(getattr(in_tr, "finished", None) or getattr(in_tr, "is_final", False))
                        if text:
                            await websocket.send_json(
                                {
                                    "type": "transcript",
                                    "role": "user",
                                    "text": text,
                                    "is_final": finished,
                                }
                            )
                            if finished:
                                await _salvar_transcript(
                                    user_ctx.access_token, session_id, "user", text
                                )

                    out_tr = getattr(event, "output_transcription", None)
                    if out_tr is not None:
                        text = getattr(out_tr, "text", None) or ""
                        finished = bool(
                            getattr(out_tr, "finished", None)
                            or getattr(event, "turn_complete", False)
                        )
                        if text:
                            await websocket.send_json(
                                {
                                    "type": "transcript",
                                    "role": "assistant",
                                    "text": text,
                                    "is_final": finished,
                                }
                            )
                            if finished:
                                await _salvar_transcript(
                                    user_ctx.access_token, session_id, "assistant", text
                                )

                    content = getattr(event, "content", None)
                    if content and getattr(content, "parts", None):
                        for part in content.parts:
                            inline = getattr(part, "inline_data", None)
                            if inline is not None and _audio_mime_ok(getattr(inline, "mime_type", None)):
                                data = getattr(inline, "data", None)
                                if data:
                                    await websocket.send_bytes(data)
                            elif getattr(part, "text", None):
                                # fallback texto se não houver output_transcription
                                await websocket.send_json(
                                    {
                                        "type": "transcript",
                                        "role": "assistant",
                                        "text": part.text,
                                        "is_final": bool(getattr(event, "turn_complete", False)),
                                    }
                                )
            except Exception as exc:  # noqa: BLE001
                logger.exception("downstream live: %s", exc)
                try:
                    await websocket.send_json(
                        {"type": "error", "code": "live_runtime", "message": str(exc)[:300]}
                    )
                except Exception:  # noqa: BLE001
                    pass

        await asyncio.gather(upstream_task(), downstream_task())
    finally:
        guard.closed = True
        if watchdog_task:
            watchdog_task.cancel()
        if live_queue is not None:
            try:
                live_queue.close()
            except Exception:  # noqa: BLE001
                pass
