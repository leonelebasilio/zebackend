from functools import lru_cache

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "local"
    frontend_url: str = "http://localhost:5173"
    api_prefix: str = "/api/v1"

    supabase_url: str = ""
    supabase_anon_key: str = ""
    supabase_service_role_key: str = ""
    supabase_jwt_secret: str = ""

    # Aceita GEMINI_API_KEY, GOOGLE_API_KEY ou GOOGLE_AI_API_KEY
    gemini_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_AI_API_KEY"),
    )
    # Padrão custo-benefício para agentes (lista Gemini 4).
    agente_modelo: str = "gemini-4-hydrogen"
    # Modelo Live (áudio bidirecional). Vazio = resolve via ai_models_catalog.
    gemini_live_model: str = Field(
        default="",
        validation_alias=AliasChoices("GEMINI_LIVE_MODEL", "GEMINI_LIVE_MODEL_CODE"),
    )
    live_idle_seconds: int = 90
    live_max_minutes: int = 15
    live_min_credits: int = 5
    credit_margin: float = 1.5
    default_turn_credits: int = 1

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"

    @property
    def gemini_configured(self) -> bool:
        key = (self.gemini_api_key or "").strip()
        return bool(key) and key.upper() not in {"CHANGE_ME", "YOUR_KEY", "NONE", "NULL"}


@lru_cache
def get_settings() -> Settings:
    return Settings()


def clear_settings_cache() -> None:
    get_settings.cache_clear()
