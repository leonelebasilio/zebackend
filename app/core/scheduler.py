"""Worker de agendamentos (Etapa 4)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from app.core.config import get_settings
from app.core.supabase_client import SupabaseServiceClient

logger = logging.getLogger(__name__)

_worker_task: asyncio.Task[None] | None = None


async def process_due_schedules(limit: int = 20) -> dict[str, Any]:
    """Processa ações vencidas via RPC service_role."""
    settings = get_settings()
    if not (settings.supabase_service_role_key or "").strip():
        logger.warning("scheduler: SUPABASE_SERVICE_ROLE_KEY ausente — skip")
        return {"processed": 0, "items": [], "skipped": "no_service_role"}

    client = SupabaseServiceClient()
    result = await client.rpc("agent_process_due_schedules", {"p_limit": limit})
    if isinstance(result, dict):
        processed = int(result.get("processed") or 0)
        if processed:
            logger.info("scheduler: processados %s agendamento(s)", processed)
        return result
    return {"processed": 0, "items": [], "raw": result}


async def _loop(interval_seconds: float = 30.0) -> None:
    while True:
        try:
            await process_due_schedules()
        except Exception:  # noqa: BLE001
            logger.exception("scheduler: falha no ciclo")
        await asyncio.sleep(interval_seconds)


def start_scheduler_worker() -> None:
    global _worker_task
    if _worker_task and not _worker_task.done():
        return
    _worker_task = asyncio.create_task(_loop(), name="ze-schedules-worker")
    logger.info("scheduler: worker iniciado (30s)")


async def stop_scheduler_worker() -> None:
    global _worker_task
    if _worker_task and not _worker_task.done():
        _worker_task.cancel()
        try:
            await _worker_task
        except asyncio.CancelledError:
            pass
    _worker_task = None
