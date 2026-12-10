"""Typed application settings (replaces Django's settings.py)."""
from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # Load the repo-root .env; a local .env in the working directory wins.
        env_file=(REPO_ROOT / ".env", ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    DEBUG: bool = Field(
        default=True,
        validation_alias=AliasChoices("DEBUG", "DJANGO_DEBUG"),
    )
    DATABASE_URL: str = "sqlite+aiosqlite:///./db.sqlite3"
    MEDIA_ROOT: Path = Path("./media")

    # CORS_ORIGINS is the new name; CORS_ALLOWED_ORIGINS is kept for existing .env files.
    CORS_ORIGINS: str | None = None
    CORS_ALLOWED_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"
    CORS_ALLOW_ALL: bool = False

    GROQ_API_KEY: str = ""
    GROQ_MODEL: str = "llama-3.3-70b-versatile"
    GROQ_TIMEOUT_S: float = 20.0

    # AI provider: "groq" (default), "bedrock" (Converse API), "bedrock-agent"
    # (Bedrock Agent + Lambda tools), or "local-agent" (Groq tool-calling loop
    # over the same dispatch tools — hands-on demo without AWS).
    # Bedrock uses IAM credentials, no key.
    AI_PROVIDER: str = "groq"
    BEDROCK_MODEL_ID: str = "apac.amazon.nova-lite-v1:0"
    BEDROCK_AGENT_ID: str = ""
    BEDROCK_AGENT_ALIAS_ID: str = "TSTALIASID"

    MAX_IMAGE_MB: float = 10.0
    MAX_AUDIO_MB: float = 15.0
    MAX_VIDEO_MB: float = 50.0
    CHAT_RATELIMIT_PER_MIN: int = 30

    # Hardening controls (security layer, all deterministic and local).
    API_RATE_LIMIT_PER_MIN: int = 10
    MAX_VISION_IMAGE_MB: float = 5.0
    MAX_GUARD_HISTORY_MESSAGES: int = 6
    MAX_GUARD_CONTEXT_CHARS: int = 1200
    MAX_GUARD_CONTEXT_TOKENS: int = 600
    MAX_LLM_TOKENS: int = 400

    # Optional JSON-lines sink for structured security events (empty = stdout).
    SECURITY_AUDIT_LOG: str = ""

    # ML model paths (empty = unavailable, deterministic fallback)
    VISION_MODEL_PATH: str = ""
    VISION_CONF: float = 0.25
    VISION_IMGSZ: int = 960
    NLP_MODEL_PATH: str = ""
    ENABLE_ML_INFERENCE: bool = False

    # Phase 3 dispatch (AWS-native). "memory" keeps the whole flow runnable
    # locally and in tests; "dynamodb" turns on the conditional-write store.
    DISPATCH_BACKEND: str = "memory"
    JOBS_TABLE: str = "instant-mechanic-jobs"
    OFFERS_TABLE: str = "instant-mechanic-offers"
    MECHANICS_TABLE: str = "instant-mechanic-mechanics"
    OFFER_TIMER_QUEUE_URL: str = ""
    DISPATCH_SNS_TOPIC_ARN: str = ""
    DISPATCH_SIGNING_SECRET: str = ""
    DISPATCH_OFFER_TTL_SECONDS: int = 45
    DISPATCH_MAX_CANDIDATES: int = 5
    AWS_REGION: str = "ap-south-1"

    @property
    def cors_origins(self) -> list[str]:
        raw = self.CORS_ORIGINS or self.CORS_ALLOWED_ORIGINS
        return [origin.strip() for origin in raw.split(",") if origin.strip()]


settings = Settings()
