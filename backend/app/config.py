from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str
    secret_key: str
    google_client_id: str | None = None
    frontend_origins: str = (
        "http://127.0.0.1:5500,http://localhost:5500"
    )
    access_token_expire_minutes: int = 30
    # The login cookie is sent cross-site (GitHub Pages to Render), which needs
    # Secure + SameSite=None. Set false only for local development over plain
    # http, where the page and the API share a host name.
    auth_cookie_secure: bool = True
    redis_url: str = "redis://localhost:6379/0"
    # Every write clears the affected cache entries, so the TTL only bounds how
    # long a missed invalidation (e.g. Redis down during a write) can persist.
    cache_ttl_seconds: int = Field(default=1800, gt=0)
    rate_limit_enabled: bool = True
    # Number of proxies in front of the app that append to X-Forwarded-For.
    # The client IP is read that many entries from the right, because entries
    # further left are supplied by the client and can be forged.
    trusted_proxy_count: int = Field(default=1, ge=0, le=5)
    smtp_host: str | None = None
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from_email: str | None = None
    smtp_use_ssl: bool = False
    groq_api_key: str | None = None
    groq_model: str = "openai/gpt-oss-20b"
    ai_context_message_limit: int = Field(default=12, ge=2, le=40)
    # Gemini embeddings power semantic search over uploaded documents. Without
    # a key the assistant falls back to keyword matching.
    gemini_api_key: str | None = None
    gemini_embedding_model: str = "gemini-embedding-001"
    # Uploaded documents live in a private Supabase Storage bucket.
    supabase_url: str | None = None
    # Server-only key: a new "sb_secret_..." key or the legacy service_role key.
    supabase_secret_key: str | None = None
    supabase_storage_bucket: str = "subject-documents"
    # Local development only: store uploads in this folder when Supabase is
    # not configured (Docker Compose mounts a volume here).
    local_storage_dir: str | None = None
    max_upload_size_bytes: int = Field(default=15_728_640, gt=0)

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def allowed_origins(self) -> list[str]:
        """The frontend origins allowed to call the API with the login cookie."""
        return [
            origin.strip().rstrip("/")
            for origin in self.frontend_origins.split(",")
            if origin.strip()
        ]


settings = Settings()
