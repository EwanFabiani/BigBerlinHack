import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

from app.secret_loader import inject_os_vault_secrets

_API_DIR = Path(__file__).resolve().parents[1]
_REPO_ROOT = Path(__file__).resolve().parents[2]


def _preload_nonempty_dotenv(dotenv_path: Path) -> None:
    """Populate os.environ from .env for non-empty values so user-pasted .env keys beat Keychain."""
    if not dotenv_path.is_file():
        return
    try:
        lines = dotenv_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        cleaned_key = key.strip()
        cleaned_val = val.strip()
        if len(cleaned_val) >= 2 and (
            (cleaned_val.startswith('"') and cleaned_val.endswith('"'))
            or (cleaned_val.startswith("'") and cleaned_val.endswith("'"))
        ):
            cleaned_val = cleaned_val[1:-1]
        if cleaned_key and cleaned_val:
            os.environ.setdefault(cleaned_key, cleaned_val)


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://brand_user:brand_dev_password_change_me@db:5432/brand_db"
    jwt_secret_key: str = "replace_with_a_strong_64_char_hex_secret_key_for_production_use"
    jwt_algorithm: str = "HS256"
    jwt_expire_seconds: int = 86400
    public_api_url: str = "http://localhost:8000"
    public_mcp_url: str = "http://localhost:8001/mcp"
    deepmind_key: str = ""
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3-flash-preview"
    gradium_api_key: str = ""
    gradium_voice_id: str = "YTpq7expH9539ERJ"
    gradium_region: str = "eu"
    vonage_api_key: str = ""
    vonage_api_secret: str = ""
    vonage_jwt: str = ""
    vonage_sms_from: str = "Vonage APIs"
    vonage_messages_url: str = "https://api.nexmo.com/v1/messages"
    vonage_demo_otp: str = "123456"
    vonage_sandbox_fallback: bool = True
    upload_dir: str = "/app/uploads"
    workspace_files_dir: str = ""

    model_config = SettingsConfigDict(
        env_file=(str(_REPO_ROOT / ".env"), str(_API_DIR / ".env"), ".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )


def update_local_env_vonage_keys(
    api_key: str,
    api_secret: str,
    sms_from: str = "Vonage APIs",
) -> None:
    """Update live env + git-ignored .env privately without restarting the server."""
    clean_key = api_key.strip()
    clean_secret = api_secret.strip()
    clean_from = (sms_from or "Vonage APIs").strip() or "Vonage APIs"

    os.environ["VONAGE_API_KEY"] = clean_key
    os.environ["VONAGE_API_SECRET"] = clean_secret
    os.environ["VONAGE_SMS_FROM"] = clean_from

    env_path = _REPO_ROOT / ".env"
    if not env_path.parent.exists():
        env_path = _API_DIR / ".env"

    updates = {
        "VONAGE_API_KEY": clean_key,
        "VONAGE_API_SECRET": clean_secret,
        "VONAGE_SMS_FROM": clean_from,
    }
    existing_lines = (
        env_path.read_text(encoding="utf-8", errors="ignore").splitlines()
        if env_path.is_file()
        else []
    )
    seen: set[str] = set()
    new_lines: list[str] = []
    for line in existing_lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            k = stripped.split("=", 1)[0].strip()
            if k in updates:
                new_lines.append(f"{k}={updates[k]}")
                seen.add(k)
                continue
        new_lines.append(line)
    for k, v in updates.items():
        if k not in seen:
            new_lines.append(f"{k}={v}")

    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    try:
        os.chmod(env_path, 0o600)
    except OSError:
        pass
    get_settings.cache_clear()


@lru_cache
def get_settings() -> Settings:
    _preload_nonempty_dotenv(_REPO_ROOT / ".env")
    _preload_nonempty_dotenv(_API_DIR / ".env")
    inject_os_vault_secrets()
    s = Settings()
    if s.gemini_api_key and not s.deepmind_key:
        s.deepmind_key = s.gemini_api_key
    return s
