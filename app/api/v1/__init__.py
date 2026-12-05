from fastapi import APIRouter

from app.api.v1 import approvals, attachments, billing, chat, knowledge, schedules, voice, voice_live

api_router = APIRouter()
api_router.include_router(chat.router, prefix="/chat", tags=["chat"])
api_router.include_router(approvals.router, prefix="/approvals", tags=["approvals"])
api_router.include_router(billing.router, prefix="/billing", tags=["billing"])
api_router.include_router(knowledge.router, prefix="/knowledge", tags=["knowledge"])
api_router.include_router(schedules.router, prefix="/schedules", tags=["schedules"])
api_router.include_router(attachments.router, prefix="/attachments", tags=["attachments"])
api_router.include_router(voice.router, prefix="/voice", tags=["voice"])
api_router.include_router(voice_live.router, prefix="/voice", tags=["voice-live"])
