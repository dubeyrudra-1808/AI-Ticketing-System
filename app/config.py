from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SLA_DEFAULTS = {"urgent": 4, "high": 8, "medium": 24, "low": 72}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    mongodb_url: str = "mongodb://localhost:27017/ai_ticket_system"

    secret_key: str = ""
    algorithm: Literal["HS256", "HS384", "HS512"] = "HS256"
    access_token_expire_minutes: int = 480

    # Empty key = the built-in local model does the triage.
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"

    smtp_host: str = "smtp.mailtrap.io"
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    from_email: str = "noreply@example.com"

    app_name: str = "AI Ticket System"
    public_url: str = "http://localhost:8080"  # the web app, for links in emails
    debug: bool = False
    demo_mode: bool = False
    run_worker: bool = True
    cors_origins: str = "*"

    auto_target: float = 0.8
    min_band_samples: int = 15
    audit_rate: float = 0.1
    sla_hours: dict[str, int] = SLA_DEFAULTS
    triage_max_attempts: int = 3
    triage_lease_seconds: int = 90

    @field_validator("sla_hours")
    @classmethod
    def fill_missing_priorities(cls, value: dict[str, int]) -> dict[str, int]:
        return SLA_DEFAULTS | value


settings = Settings()
