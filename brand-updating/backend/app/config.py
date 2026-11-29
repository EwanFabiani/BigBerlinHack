from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

from app.secret_loader import inject_os_vault_secrets


class Settings(BaseSettings):
    """Runtime settings for the Brand Updating service.

    Note: Brand identity (brand_name, canonical domains, social handles) is NOT
    configured here; it is fetched centrally via BrandSyncAdapter.fetch_brand_context().
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    brand_api_url: str = ""
    brand_api_token: str = ""
    tavily_api_key: str = ""
    gemini_api_key: str = ""
    gemini_model: str = "gemini-flash-latest"
    openai_api_key: str = ""
    mock_external_apis: str = "auto"

    cycle_interval_minutes: int = 15
    cycle_scheduler_enabled: bool = True
    ingest_webhook_secret: str = ""
    simulator_enabled: bool | None = None
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8000,http://localhost:8002"

    imap_host: str = ""
    imap_port: int = 993
    imap_user: str = ""
    imap_password: str = ""
    imap_folder: str = "INBOX"

    database_path: str = "brand_updating.db"

    @property
    def use_mock_tavily(self) -> bool:
        mode = self.mock_external_apis.strip().lower()
        if mode == "true":
            return True
        if mode == "false":
            return False
        return not bool(self.tavily_api_key.strip())

    @property
    def use_mock_llm(self) -> bool:
        mode = self.mock_external_apis.strip().lower()
        if mode == "true":
            return True
        if mode == "false":
            return False
        return not bool(self.gemini_api_key.strip() or self.openai_api_key.strip())

    @property
    def is_simulator_enabled(self) -> bool:
        if self.simulator_enabled is not None:
            return self.simulator_enabled
        return not (
            self.ingest_webhook_secret.strip()
            and not (self.use_mock_tavily and self.use_mock_llm)
        )

    @property
    def resolved_db_path(self) -> Path:
        return Path(self.database_path)


def get_settings() -> Settings:
    inject_os_vault_secrets()
    return Settings()
