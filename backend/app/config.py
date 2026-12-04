from typing import Literal

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


def _env(name: str, **kwargs):
    # Read NECROMANCER_<NAME> from the environment/.env, or the field name
    # when constructing Settings(...) directly (tests).
    return Field(
        validation_alias=AliasChoices(f"NECROMANCER_{name}", name.lower()), **kwargs
    )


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

    # Resurrection Workshop (Phase 4A). Env vars use the NECROMANCER_ prefix.
    # Any deployment mode other than local/public fails validation at startup.
    deployment_mode: Literal["local", "public"] = _env("DEPLOYMENT_MODE", default="local")
    # Never logged or echoed; SecretStr masks it in repr().
    session_secret: SecretStr | None = _env("SESSION_SECRET", default=None)
    workspace_dir: str = _env("WORKSPACE_DIR", default="data/workspaces")
    workspace_max_bytes: int = _env("WORKSPACE_MAX_BYTES", default=52_428_800, gt=0)
    workspace_max_files: int = _env("WORKSPACE_MAX_FILES", default=2000, gt=0)
    global_storage_bytes: int = _env("GLOBAL_STORAGE_BYTES", default=1_073_741_824, gt=0)
    max_workspaces: int = _env("MAX_WORKSPACES", default=100, gt=0)
    max_request_bytes: int = _env("MAX_REQUEST_BYTES", default=52_428_800, gt=0)
    # None = mode default (86400 s in public mode, disabled in local mode). 0 disables.
    workspace_ttl_seconds: int | None = _env("WORKSPACE_TTL_SECONDS", default=None, ge=0)
    lease_timeout_seconds: int = _env("LEASE_TIMEOUT_SECONDS", default=60, gt=0)
    workspace_cleanup_interval_seconds: int = _env("CLEANUP_INTERVAL_SECONDS", default=900, gt=0)
    max_path_length: int = _env("MAX_PATH_LENGTH", default=240, gt=0)
    session_max_projects: int = _env("SESSION_MAX_PROJECTS", default=5, gt=0)
    session_max_workspaces: int = _env("SESSION_MAX_WORKSPACES", default=3, gt=0)
    session_max_bytes: int = _env("SESSION_MAX_BYTES", default=104_857_600, gt=0)
    rate_limit_uploads_per_hour: int = _env("RATE_LIMIT_UPLOADS", default=10, gt=0)
    rate_limit_ai_per_hour: int = _env("RATE_LIMIT_AI", default=20, gt=0)
    rate_limit_exports_per_hour: int = _env("RATE_LIMIT_EXPORTS", default=10, gt=0)
    # Allowed origins for CORS and CSRF reuse the existing cors_origins setting.
    # None = mode default (enabled in local mode, disabled in public mode). An explicit value wins.
    public_uploads_enabled: bool | None = _env("PUBLIC_UPLOADS_ENABLED", default=None)

    @property
    def uploads_enabled(self) -> bool:
        """Whether routes accepting user-supplied archives are enabled."""
        if self.public_uploads_enabled is not None:
            return self.public_uploads_enabled
        return self.deployment_mode == "local"

    @property
    def effective_workspace_ttl_seconds(self) -> int | None:
        """TTL in seconds, or None when expiry is disabled."""
        ttl = self.workspace_ttl_seconds
        if ttl is None:
            return 86_400 if self.deployment_mode == "public" else None
        return ttl or None

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        populate_by_name=True,
    )


settings = Settings()
