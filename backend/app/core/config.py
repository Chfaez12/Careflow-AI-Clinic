
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "CareFlow AI"
    environment: str = "development"

    database_url: str

    supabase_url: str
    supabase_publishable_key: str
    supabase_secret_key: SecretStr
    supabase_import_bucket: str = "careflow-patient-imports"
    super_admin_bootstrap_key: SecretStr | None = None

    supabase_jwks_url: str | None = None

    livekit_url: str | None = None
    livekit_api_key: str | None = None
    livekit_api_secret: SecretStr | None = None
    livekit_agent_deployment: str | None = None

    # Separate LiveKit project for the clinician-side transcription worker.
    scribe_livekit_url: str | None = None
    scribe_livekit_api_key: str | None = None
    scribe_livekit_api_secret: SecretStr | None = None
    scribe_livekit_agent_name: str = "careflow-doctor-scribe"
    scribe_livekit_agent_deployment: str | None = None
    scribe_ingest_token: SecretStr | None = None

    stripe_secret_key: SecretStr | None = None
    stripe_webhook_secret: SecretStr | None = None
    stripe_publishable_key: str | None = None
    stripe_price_monthly_id: str | None = None
    stripe_price_yearly_id: str | None = None

    # Logging (see app/core/logging.py)
    log_level: str = "INFO"
    log_format: str = "text"  # text | json
    log_file: str | None = None

    # API docs (/docs, /redoc, /openapi.json). Unset: on in development and tests,
    # off everywhere else. Set API_DOCS_ENABLED=true to force them on.
    api_docs_enabled: bool | None = None

    frontend_url: str = "http://localhost:3000"
    cors_origins: str = "http://localhost:3000"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def jwt_jwks_url(self) -> str:
        if self.supabase_jwks_url:
            return self.supabase_jwks_url

        return (
            f"{self.supabase_url.rstrip('/')}"
            "/auth/v1/.well-known/jwks.json"
        )

def get_settings() -> Settings:
    return Settings()


settings = get_settings()
