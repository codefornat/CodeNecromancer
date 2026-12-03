from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field


class Settings(BaseSettings):
    app_version: str = "0.1.0"
    cors_origins: list[str] = ["http://localhost:5173"]
    log_level: str = "info"
    database_path: str = "data/projects.sqlite3"
    max_archive_files: int = Field(default=1000, gt=0)
    max_compressed_bytes: int = Field(default=10_000_000, gt=0)
    max_uncompressed_bytes: int = Field(default=50_000_000, gt=0)
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:3b"
    ollama_timeout_seconds: float = Field(default=60, gt=0, le=300)
    ollama_context_tokens: int = Field(default=4096, ge=1024, le=16384)
    planner_max_findings: int = Field(default=20, ge=1, le=50)

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
    )


settings = Settings()
