"""Composition root settings. Environment-overridable, validated at startup."""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", extra="ignore")

    app_version: str = "0.0.1"
    log_level: str = "INFO"
    database_url: str = "postgresql+psycopg://civictrace:civictrace@localhost:5432/civictrace"
    redis_url: str = "redis://localhost:6379/0"
    s3_endpoint_url: str = "http://localhost:9000"
    oidc_issuer: str = "http://localhost:8080/realms/civictrace"
    oidc_client_id: str = "civictrace-web"


settings = Settings()
