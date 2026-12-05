from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import api_router
from app.core.config import clear_settings_cache, get_settings
from app.core.scheduler import start_scheduler_worker, stop_scheduler_worker


@asynccontextmanager
async def lifespan(_app: FastAPI):
    clear_settings_cache()
    try:
        from app.core.adk_live_patch import apply_adk_live_audio_protocol_patch

        apply_adk_live_audio_protocol_patch()
    except Exception:  # noqa: BLE001
        pass
    start_scheduler_worker()
    try:
        yield
    finally:
        await stop_scheduler_worker()


def create_app() -> FastAPI:
    clear_settings_cache()
    settings = get_settings()
    app = FastAPI(
        title="Zé Agente Backend",
        version="0.1.0",
        lifespan=lifespan,
    )
    origins = {settings.frontend_url.rstrip("/"), "http://localhost:5173", "http://127.0.0.1:5173"}
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    async def health():
        s = get_settings()
        return {
            "ok": True,
            "env": s.app_env,
            "gemini_configured": s.gemini_configured,
            "agente_modelo": s.agente_modelo,
        }

    app.include_router(api_router, prefix=settings.api_prefix)
    return app


app = create_app()
