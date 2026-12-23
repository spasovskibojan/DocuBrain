from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.redis_client import redis_client
from app.core.security import decode_access_token
from app.core.waiting import format_wait
from app.models.user import User

bearer_scheme = HTTPBearer()


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(bearer_scheme)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> User:
    """
    FastAPI dependency that validates the JWT and returns the authenticated User.
    Inject this into any route that requires authentication.
    """
    user_id = decode_access_token(credentials.credentials)

    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    result = await db.execute(select(User).where(User.id == UUID(user_id)))
    user = result.scalar_one_or_none()

    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or deactivated",
        )

    return user


SECONDS_PER_DAY = 24 * 60 * 60


async def _enforce_limit(key: str, limit: int, window_seconds: int, detail: str) -> None:
    """
    Fixed-window limit. detail can use {limit} and {wait}.
    Fails open: if Redis is down, the request is allowed.
    """
    result = await redis_client.hit_rate_limit(key, window_seconds)
    if result is None:
        return

    count, retry_after = result
    if count > limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=detail.format(limit=limit, wait=format_wait(retry_after)),
            headers={"Retry-After": str(retry_after)},
        )


async def rate_limit(
    current_user: Annotated[User, Depends(get_current_user)],
) -> None:
    """Per-user limit for AI endpoints."""
    await _enforce_limit(
        current_user.id.hex, settings.RATE_LIMIT_REQUESTS, settings.RATE_LIMIT_WINDOW_SECONDS,
        "You can send {limit} AI requests per minute. Please try again in {wait}.",
    )


async def upload_rate_limit(
    current_user: Annotated[User, Depends(get_current_user)],
) -> None:
    await _enforce_limit(
        f"upload:{current_user.id.hex}", settings.UPLOAD_RATE_LIMIT_REQUESTS, settings.RATE_LIMIT_WINDOW_SECONDS,
        "You can upload {limit} documents per minute. Please try again in {wait}.",
    )
    if current_user.is_guest:
        await _enforce_limit(
            f"upload-day:{current_user.id.hex}", settings.DEMO_GUEST_UPLOADS_PER_DAY, SECONDS_PER_DAY,
            "A demo workspace can upload {limit} documents a day.",
        )


async def enforce_ai_quota(user: User) -> None:
    """
    Daily caps that protect the LLM quota of a public demo. Called right before the first LLM call, so invalid
    requests and prepared answers do not use them up.
    """
    if user.is_guest:
        await _enforce_limit(
            f"ai-day:{user.id.hex}", settings.DEMO_GUEST_AI_REQUESTS_PER_DAY, SECONDS_PER_DAY,
            "This demo workspace has used its {limit} AI requests for today. The sample questions still work.",
        )
    if settings.DAILY_AI_REQUEST_LIMIT is not None:
        await _enforce_limit(
            "global-ai", settings.DAILY_AI_REQUEST_LIMIT, SECONDS_PER_DAY,
            "The demo has used its AI quota for today. The sample questions still work, and new questions will "
            "work again in {wait}.",
        )


def client_ip(request: Request) -> str:
    # Render is behind Cloudflare, which overwrites this header; X-Forwarded-For can be set by the client
    if settings.RENDER_EXTERNAL_URL and "cf-connecting-ip" in request.headers:
        return request.headers["cf-connecting-ip"]
    return request.client.host if request.client else "unknown"


async def auth_rate_limit(request: Request) -> None:
    """Per-IP limit for login and registration, to slow down password guessing."""
    await _enforce_limit(
        f"auth:{client_ip(request)}", settings.AUTH_RATE_LIMIT_REQUESTS, settings.RATE_LIMIT_WINDOW_SECONDS,
        "Too many attempts. Try again in {wait}.",
    )


async def demo_guest_limit(request: Request) -> None:
    await _enforce_limit(
        f"demo-guests:{client_ip(request)}", settings.DEMO_GUESTS_PER_IP_PER_DAY, SECONDS_PER_DAY,
        "Too many demo workspaces were started from this network today. Please try again in {wait}.",
    )
    await _enforce_limit(
        "demo-guests", settings.DEMO_GUESTS_PER_DAY, SECONDS_PER_DAY,
        "The demo has reached its daily limit. Please try again in {wait}.",
    )
