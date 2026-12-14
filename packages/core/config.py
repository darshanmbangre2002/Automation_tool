from __future__ import annotations

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    """Application settings loaded from environment variables and .env."""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    # Database (MySQL / MariaDB in XAMPP via PyMySQL)
    database_url: str = Field(default="", alias="DATABASE_URL")
    test_database_url: str = Field(default="", alias="TEST_DATABASE_URL")

    # Encryption key for Credential records (Fernet URL-safe base64 32-byte key)
    fernet_key: str = Field(default="", alias="FERNET_KEY")

    # LLM / Test design providers
    default_ai_provider: str = Field(default="rules", alias="DEFAULT_AI_PROVIDER")
    ollama_base_url: str = Field(default="http://127.0.0.1:11434", alias="OLLAMA_BASE_URL")
    ollama_model: str = Field(default="llama3.1", alias="OLLAMA_MODEL")
    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY")
    gemini_model: str = Field(default="gemini-1.5-flash", alias="GEMINI_MODEL")
    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY")
    openai_model: str = Field(default="gpt-4o-mini", alias="OPENAI_MODEL")

    # Server
    host: str = Field(default="127.0.0.1", alias="HOST")
    port: int = Field(default=8000, alias="PORT")

    # Logging & Storage
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    log_dir: Path = Field(default=BASE_DIR / "output" / "logs", alias="LOG_DIR")
    output_dir: Path = Field(default=BASE_DIR / "output", alias="OUTPUT_DIR")
    artifact_root: Path = Field(
        default=BASE_DIR / "output" / "runs", alias="ARTIFACT_ROOT"
    )

    # Crawler & Runner defaults
    default_crawl_depth: int = Field(default=2, alias="DEFAULT_CRAWL_DEPTH")
    default_max_pages: int = Field(default=10, alias="DEFAULT_MAX_PAGES")
    default_timeout_ms: int = Field(default=10000, alias="DEFAULT_TIMEOUT_MS")

    # Worker & Queue tuning
    worker_heartbeat_seconds: float = Field(
        default=5.0, alias="WORKER_HEARTBEAT_SECONDS"
    )
    worker_stale_seconds: float = Field(default=30.0, alias="WORKER_STALE_SECONDS")
    worker_poll_seconds: float = Field(default=1.0, alias="WORKER_POLL_SECONDS")

    # Safety allowlist for security payloads
    allowed_security_hosts: list[str] = Field(
        default_factory=lambda: [
            "localhost",
            "127.0.0.1",
            "demo.playwright.dev",
            "the-internet.herokuapp.com",
            "www.saucedemo.com",
        ]
    )


def load_settings(env_file: Path | str | None = None) -> Settings:
    """Load fresh Settings from environment variables and the target .env file."""
    if env_file is not None:
        return Settings(_env_file=str(env_file))  # type: ignore[call-arg]
    return Settings()
