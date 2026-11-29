from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://brand_user:brand_dev_password_change_me@db:5432/brand_db"
    jwt_secret_key: str = "replace_with_a_strong_64_char_hex_secret_key_for_production_use"
    jwt_algorithm: str = "HS256"
    jwt_expire_seconds: int = 86400
    public_api_url: str = "http://localhost:8000"
    public_mcp_url: str = "http://localhost:8001/mcp"
    deepmind_key: str = ""
    gemini_model: str = "gemini-3-flash-preview"
    gradium_api_key: str = ""
    gradium_voice_id: str = "YTpq7expH9539ERJ"
    gradium_region: str = "eu"
    upload_dir: str = "/app/uploads"
    workspace_files_dir: str = ""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
