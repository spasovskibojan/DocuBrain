import logging
import time

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

# Must not exceed MAX_TEXTS in inference/app.py
TEXTS_PER_REQUEST = 64
TIMEOUT_SECONDS = 30
# After a failure the local models are used for this long, so an outage does not add a timeout to every call
COOLDOWN_SECONDS = 60

_unavailable_until = 0.0


def _request(path: str, result_key: str, texts: list[str], extra: dict) -> list | None:
    """Returns one result per text, or None when the caller has to run the model itself."""
    global _unavailable_until
    if not settings.INFERENCE_URL or time.monotonic() < _unavailable_until:
        return None

    results = []
    try:
        with httpx.Client(
            base_url=settings.INFERENCE_URL,
            headers={"Authorization": f"Bearer {settings.INFERENCE_TOKEN}"},
            timeout=TIMEOUT_SECONDS,
        ) as client:
            for start in range(0, len(texts), TEXTS_PER_REQUEST):
                response = client.post(path, json={"texts": texts[start:start + TEXTS_PER_REQUEST], **extra})
                response.raise_for_status()
                results.extend(response.json()[result_key])
    except (httpx.HTTPError, ValueError, KeyError) as e:
        logger.warning("Inference service failed, using the local model: %r", e)
        _unavailable_until = time.monotonic() + COOLDOWN_SECONDS
        return None

    if len(results) != len(texts):
        logger.warning("Inference service returned %d results for %d texts", len(results), len(texts))
        return None
    return results


def remote_embeddings(texts: list[str]) -> list[list[float]] | None:
    return _request("/embed", "embeddings", texts, {})


def remote_rerank_scores(query: str, texts: list[str]) -> list[float] | None:
    return _request("/rerank", "scores", texts, {"query": query})
