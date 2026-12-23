from fastapi import HTTPException, status
from fastapi.responses import JSONResponse

from app.core.config import settings

UPLOAD_PATH = "/api/documents/upload"
MAX_JSON_BODY_BYTES = 64 * 1024
# Form boundaries and headers around the uploaded file
UPLOAD_OVERHEAD_BYTES = 64 * 1024


def _limit_for(path: str) -> tuple[int, str]:
    if path == UPLOAD_PATH:
        limit = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024 + UPLOAD_OVERHEAD_BYTES
        return limit, f"File is larger than {settings.MAX_UPLOAD_SIZE_MB} MB."
    return MAX_JSON_BODY_BYTES, "The request is too large."


class BodySizeLimitMiddleware:
    """FastAPI reads the whole body into memory before it checks the token, so the size is limited here."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        limit, detail = _limit_for(scope["path"])
        declared = int(dict(scope["headers"]).get(b"content-length", 0))
        if declared > limit:
            response = JSONResponse({"detail": detail}, status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)
            await response(scope, receive, send)
            return

        received = 0

        async def limited_receive():
            # A chunked request declares no size
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail=detail)
            return message

        await self.app(scope, limited_receive, send)
