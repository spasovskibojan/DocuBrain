import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi import FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.body_limit import BodySizeLimitMiddleware
from app.core.config import settings
from app.core.database import engine
from app.core.redis_client import redis_client
from app.core.tracing import flush_traces
from app.services.keep_awake import keep_awake
from app.services.qdrant_service import qdrant_client
from app.api.auth import router as auth_router
from app.api.documents import router as documents_router
from app.api.query import router as query_router
from app.api.workflows import router as workflows_router

logger = logging.getLogger(__name__)

MIGRATION_LOCK_ID = 841_502


def _upgrade_to_head() -> None:
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parent / "alembic"))
    command.upgrade(config, "head")


async def run_migrations() -> None:
    # Advisory lock so parallel replicas don't migrate at the same time
    async with engine.connect() as conn:
        await conn.execute(text("SELECT pg_advisory_lock(:id)"), {"id": MIGRATION_LOCK_ID})
        try:
            await asyncio.to_thread(_upgrade_to_head)
        finally:
            await conn.execute(text("SELECT pg_advisory_unlock(:id)"), {"id": MIGRATION_LOCK_ID})


@asynccontextmanager
async def lifespan(app: FastAPI):
    await run_migrations()
    await redis_client.connect()
    print("Connected to Redis")
    keep_awake_task = (
        asyncio.create_task(keep_awake(settings.RENDER_EXTERNAL_URL)) if settings.RENDER_EXTERNAL_URL else None
    )
    yield
    if keep_awake_task:
        keep_awake_task.cancel()
    flush_traces()
    await redis_client.disconnect()
    print("Disconnected from Redis")


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    lifespan=lifespan,
)


@app.middleware("http")
async def report_unhandled_errors(request: Request, call_next):
    """Without this, an unexpected error has no CORS headers and the browser reports it as a network failure."""
    try:
        return await call_next(request)
    except Exception:
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse({"detail": "Something went wrong on the server. Please try again."}, status_code=500)


app.add_middleware(BodySizeLimitMiddleware)
# Added last, so its headers are also set on the responses above
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router, prefix="/api/auth", tags=["Authentication"])
app.include_router(documents_router, prefix="/api/documents", tags=["Documents"])
app.include_router(query_router, prefix="/api/query", tags=["AI Query"])
app.include_router(workflows_router, prefix="/api/workflows", tags=["Workflows"])

@app.get("/api/health", tags=["Health"])
async def health_check():
    """Health check endpoint to verify backend and Redis are running."""
    redis_healthy = await redis_client.ping()
    return {
        "status": "healthy",
        "redis_connected": redis_healthy,
        "version": settings.APP_VERSION,
    }


@app.get("/api/health/live", tags=["Health"])
async def liveness_check():
    """Liveness: touches no other service, so frequent checks do not use up their free quotas."""
    return {"status": "alive"}


async def _ping_postgres() -> None:
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))


async def _responds(check) -> bool:
    try:
        await asyncio.wait_for(check(), timeout=2)
        return True
    except Exception:
        return False


@app.get("/api/health/ready", tags=["Health"])
async def readiness_check(response: Response):
    """
    Readiness: 503 until Postgres and Qdrant respond, so no traffic is routed to a backend that cannot serve it.
    Redis is left out because the app keeps working without it.
    """
    postgres_ok, qdrant_ok = await asyncio.gather(
        _responds(_ping_postgres), _responds(lambda: qdrant_client.get_collections())
    )
    ready = postgres_ok and qdrant_ok
    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {
        "status": "ready" if ready else "unavailable",
        "postgres": postgres_ok,
        "qdrant": qdrant_ok,
    }
