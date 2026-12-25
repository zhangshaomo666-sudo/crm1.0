from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    database_url: str = Field(min_length=1)
    host: str = Field(min_length=1)
    port: int = Field(ge=1, le=65535)
    app_name: str = "CRM Backend"
    demo_auth_enabled: bool = False
    crm_demo_user_id: str | None = None
    ai_role_switch_strict: bool = True
    demo_switch_pin: SecretStr = SecretStr("")
    demo_switch_ttl_minutes: int = Field(default=15, ge=1, le=60)
    ai_default_user_id: str = Field(default="sales_a", min_length=1, max_length=36)

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        from sqlalchemy.engine import make_url

        url = make_url(value)
        if url.get_backend_name() != "sqlite":
            raise ValueError("Phase 1 requires a SQLite DATABASE_URL")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
