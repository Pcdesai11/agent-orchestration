import os
from functools import lru_cache
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    openai_api_key: str = ""
    anthropic_api_key: str = ""
    llm_mode: str = "auto"
    openai_model: str = "gpt-4.1-mini"
    anthropic_model: str = "claude-sonnet-4-5"

    database_url: str = "postgresql+psycopg://orchestrator:orchestrator@localhost:5432/orchestrator"
    redis_url: str = "redis://localhost:6379/0"

    chroma_mode: str = "embedded"
    chroma_path: str = "./data/chroma"
    chroma_host: str = "localhost"
    chroma_port: int = 8001

    celery_eager: bool = False
    storage_dir: str = "./data"
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    public_api_url: str = "http://localhost:8000"

    confidence_threshold: float = 0.62
    max_specialist_steps: int = 8

    @model_validator(mode="after")
    def apply_vercel_defaults(self) -> "Settings":
        # Serverless instances have no Postgres, Redis, or writable project directory.
        # Keep explicit non-local settings so a claimed project can point at hosted services.
        if not os.getenv("VERCEL"):
            return self
        if "localhost" in self.database_url:
            self.database_url = "sqlite:////tmp/northline.db"
        if self.storage_dir in {"./data", "data"}:
            self.storage_dir = "/tmp/northline"
        if self.chroma_path.startswith("./data") or self.chroma_path.startswith("data/"):
            self.chroma_path = "/tmp/northline/vectors"
            self.chroma_mode = "local"
        self.celery_eager = True
        return self

    @property
    def data_dir(self) -> Path:
        path = Path(self.storage_dir)
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def uses_postgres(self) -> bool:
        return self.database_url.startswith("postgresql")

    def resolved_llm_mode(self) -> str:
        mode = self.llm_mode.strip().lower()
        if mode == "fake":
            return "fake"
        has_key = bool(self.openai_api_key or self.anthropic_api_key)
        if mode == "live":
            if not has_key:
                raise RuntimeError("LLM_MODE=live requires OPENAI_API_KEY or ANTHROPIC_API_KEY")
            return "live"
        return "live" if has_key else "fake"


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reset_settings() -> None:
    get_settings.cache_clear()
