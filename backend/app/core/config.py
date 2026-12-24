from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url


class DatabaseSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[3] / ".env",
        env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True,
    )
    database_url: SecretStr
    migration_database_url: SecretStr | None = None

    def url(self, *, migration: bool = False) -> URL:
        value = self.migration_database_url if migration else None
        url = make_url((value or self.database_url).get_secret_value())
        if url.get_backend_name() != "postgresql":
            raise ValueError("PostgreSQL required")
        if migration and "-pooler." in (url.host or ""):
            raise ValueError("Set MIGRATION_DATABASE_URL to the direct Neon endpoint")
        return url.set(drivername="postgresql+psycopg")


class Settings(DatabaseSettings):
    app_name: str = "TWIGGY-GENIE"
    jwt_secret: SecretStr
    gemini_api_key: SecretStr | None = None
    gemini_model: str | None = None
    agent_request_timeout: float = Field(default=20, gt=0, le=120)
    agent_turn_timeout: float = Field(default=60, gt=0, le=180)
    agent_max_iterations: int = Field(default=5, ge=1, le=10)
    agent_max_tools: int = Field(default=8, ge=1, le=20)
    agent_rpm: int = Field(default=12, ge=1, le=12)
    token_minutes: int = Field(default=60, gt=0, le=1440)
    signup_rpm: int = Field(default=0, ge=0, le=1000)
    login_rpm: int = Field(default=0, ge=0, le=1000)
    eval_token_rpm: int = Field(default=0, ge=0, le=1000)
    chat_user_rpm: int = Field(default=0, ge=0, le=1000)

    mcp_allowed_hosts: list[str] = ["127.0.0.1:8000", "localhost:8000"]
    mcp_allowed_origins: list[str] = ["http://127.0.0.1:8000", "http://localhost:8000"]

    @field_validator("mcp_allowed_hosts", "mcp_allowed_origins")
    @classmethod
    def exact_entries(cls, entries: list[str]) -> list[str]:
        if any(not item.strip() or "*" in item or item.lower() == "null" for item in entries):
            raise ValueError("MCP requires explicit host and origin values")
        return entries

    @field_validator("jwt_secret")
    @classmethod
    def check_secret(cls, value: SecretStr) -> SecretStr:
        secret = value.get_secret_value().strip()
        if len(secret) < 32 or len(set(secret)) < 10:
            raise ValueError("Generate JWT_SECRET with secrets.token_urlsafe(32)")
        return value
