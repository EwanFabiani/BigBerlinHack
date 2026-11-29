from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

from app.secret_loader import inject_os_vault_secrets


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://brand_user:brand_dev_password_change_me@db:5432/brand_db"
    jwt_secret_key: str = "replace_with_a_strong_64_char_hex_secret_key_for_production_use"
    jwt_algorithm: str = "HS256"
    jwt_expire_seconds: int = 86400
    public_api_url: str = "http://localhost:8000"
    public_mcp_url: str = "http://localhost:8001/mcp"

    vonage_api_key: str = ""
    vonage_api_secret: str = ""
    vonage_jwt: str = ""
    vonage_brand_name: str = "BrandHome"
    vonage_demo_otp: str = "123456"
    vonage_sandbox_fallback: bool = True

    gemini_api_key: str = ""
    tavily_api_key: str = ""
    gradium_api_key: str = ""
    gradium_base_url: str = "https://eu.api.gradium.ai/api/"
    gradium_voice_id: str = ""
    gradium_sandbox_fallback: bool = True
    voice_interview_budget_sec: int = 300
    voice_protocol_path: str = ""
    voice_runs_dir: str = ""
    cors_origins: str = (
        "http://localhost:5173,http://127.0.0.1:5173,"
        "http://localhost:8000,http://127.0.0.1:8000"
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    inject_os_vault_secrets()
    return Settings()
