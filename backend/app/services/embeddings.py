from typing import List

from app.services.inference_client import remote_embeddings
from app.services.model_runtime import get_embedding_model, model_lock


def _embed_locally(text: str) -> List[float]:
    # Locked per text, so a question does not wait until a whole document is embedded
    with model_lock:
        return next(iter(get_embedding_model().embed([text]))).tolist()


def generate_embeddings(texts: List[str]) -> List[List[float]]:
    """Converts a list of text strings into vector embeddings."""
    embeddings = remote_embeddings(texts)
    if embeddings is not None:
        return embeddings

    return [_embed_locally(text) for text in texts]
