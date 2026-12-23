from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "DocuBrain"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = False

    # No default on purpose: the app must not start with a key that is public in the repo
    SECRET_KEY: str
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24  # 24 hours

    DATABASE_URL: str = "postgresql+asyncpg://docubrain_user:docubrain_secret@localhost:5432/docubrain"
    SYNC_DATABASE_URL: str = "postgresql+psycopg2://docubrain_user:docubrain_secret@localhost:5432/docubrain"

    REDIS_URL: str = "redis://:redis_secret@localhost:6379/0"
    CACHE_TTL_SECONDS: int = 3600  # 1 hour
    RATE_LIMIT_REQUESTS: int = 10
    RATE_LIMIT_WINDOW_SECONDS: int = 60
    AUTH_RATE_LIMIT_REQUESTS: int = 10
    # AI requests across all users per day; None means no cap. Protects the LLM quota on a public demo.
    DAILY_AI_REQUEST_LIMIT: int | None = None

    MAX_UPLOAD_SIZE_MB: int = 20
    MAX_DOCUMENT_PAGES: int = 100
    MAX_DOCUMENT_CHUNKS: int = 500
    UPLOAD_RATE_LIMIT_REQUESTS: int = 5

    CORS_ORIGINS: list[str] = ["*"]
    REGISTRATION_ENABLED: bool = True

    # Public demo: each visitor gets a temporary guest account with a copy of this user's documents
    DEMO_TEMPLATE_EMAIL: str | None = None
    DEMO_GUEST_TTL_HOURS: int = 24
    DEMO_GUESTS_PER_DAY: int = 100
    # Shares of the free quotas one visitor can use. Offices and universities share an IP, so that one is higher.
    DEMO_GUESTS_PER_IP_PER_DAY: int = 20
    DEMO_GUEST_AI_REQUESTS_PER_DAY: int = 30
    DEMO_GUEST_UPLOADS_PER_DAY: int = 20

    # Set by Render. Its free plan stops a service after 15 idle minutes, and all free services of a workspace
    # share 750 hours a month, so the demo stays awake only between these hours (UTC)
    RENDER_EXTERNAL_URL: str | None = None
    KEEP_AWAKE_START_HOUR: int = 7
    KEEP_AWAKE_END_HOUR: int = 23

    # QDRANT_URL (with an API key) points to a hosted cluster and takes precedence over host and port
    QDRANT_URL: str | None = None
    QDRANT_API_KEY: str | None = None
    QDRANT_HOST: str = "localhost"
    QDRANT_PORT: int = 6333

    GROQ_API_KEY: str = ""
    GROQ_MODEL: str = "openai/gpt-oss-20b"
    GROQ_ANSWER_MODEL: str = "openai/gpt-oss-120b"
    # Answers with GROQ_MODEL when the answer model is out of quota or down; the eval turns it off
    GROQ_ANSWER_FALLBACK: bool = True
    EMBEDDING_MODEL: str = "all-MiniLM-L6-v2"
    RERANKER_MODEL: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"

    # Optional service that runs both models (see inference/); without it, or when it fails, they run in this process
    INFERENCE_URL: str | None = None
    INFERENCE_TOKEN: str = ""

    # all-MiniLM-L6-v2 truncates input at 256 tokens (~1000 characters)
    CHUNK_SIZE: int = 900
    CHUNK_OVERLAP: int = 150
    # False searches only dense vectors; used by the eval to measure what BM25 adds
    HYBRID_SEARCH: bool = True
    TOP_K_RETRIEVAL: int = 50
    # Comparing two contracts needs passages from both; with 5, one side was sometimes missing
    TOP_K_RERANK: int = 8
    RELEVANCE_THRESHOLD: float = -3.0
    MAX_QUERY_REWRITES: int = 1
    CHAT_HISTORY_TURNS: int = 3

    # Tracing is enabled only when both keys are set
    LANGFUSE_PUBLIC_KEY: str = ""
    LANGFUSE_SECRET_KEY: str = ""
    LANGFUSE_BASE_URL: str = "https://cloud.langfuse.com"
    LANGFUSE_ENVIRONMENT: str = "development"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


@lru_cache()
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
