import asyncio
import logging
from datetime import datetime, timezone

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

PING_INTERVAL_SECONDS = 10 * 60
PING_TIMEOUT_SECONDS = 30


async def keep_awake(base_url: str) -> None:
    """Requests the service's own public URL so the host does not stop it for being idle."""
    last_full_check = None
    async with httpx.AsyncClient(base_url=base_url, timeout=PING_TIMEOUT_SECONDS) as client:
        while True:
            await asyncio.sleep(PING_INTERVAL_SECONDS)
            now = datetime.now(timezone.utc)
            if not settings.KEEP_AWAKE_START_HOUR <= now.hour < settings.KEEP_AWAKE_END_HOUR:
                continue

            # Qdrant Cloud suspends unused clusters, so it is reached once a day; more often would also keep
            # Neon running and use up its free compute hours
            path = "/api/health/live" if last_full_check == now.date() else "/api/health/ready"
            try:
                response = await client.get(path)
                response.raise_for_status()
                last_full_check = now.date()
            except httpx.HTTPError as e:
                logger.warning("Keep-awake request failed: %s", e)
