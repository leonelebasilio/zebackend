from fastapi import APIRouter

from app.api.v1 import approvals, billing, chat, knowledge, schedules

api_router = APIRouter()
api_router.include_router(chat.router, prefix="/chat", tags=["chat"])
api_router.include_router(approvals.router, prefix="/approvals", tags=["approvals"])
api_router.include_router(billing.router, prefix="/billing", tags=["billing"])
api_router.include_router(knowledge.router, prefix="/knowledge", tags=["knowledge"])
api_router.include_router(schedules.router, prefix="/schedules", tags=["schedules"])
