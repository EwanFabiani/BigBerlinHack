"""Typed application settings loaded from environment / .env."""

import tempfile
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_DIR.parents[2]


class Settings(BaseSettings):
    """Configuration for the vendored brandpipe pipeline."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    gemini_api_key: str = ""
    gemini_text_model: str = "gemini-2.5-flash"
    gemini_image_model: str = "imagen-3.0-generate-002"
    max_input_tokens: int = 10000
    project_root: Path = Field(default=PROJECT_ROOT)

    @property
    def data_dir(self) -> Path:
        return PACKAGE_DIR / "data"

    @property
    def runs_dir(self) -> Path:
        return Path(tempfile.gettempdir()) / "brandpipe_runs"
