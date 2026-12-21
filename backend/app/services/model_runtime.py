import gc
import os
import threading
from fastembed import TextEmbedding
from fastembed.rerank.cross_encoder import TextCrossEncoder

from app.core.config import settings

_EMBED_ALIASES = {
    "all-MiniLM-L6-v2": "sentence-transformers/all-MiniLM-L6-v2",
}
_RERANK_ALIASES = {
    "cross-encoder/ms-marco-MiniLM-L-6-v2": "Xenova/ms-marco-MiniLM-L-6-v2",
}
_CACHE_DIR = os.environ.get("FASTEMBED_CACHE_PATH")
_LOCAL_ONLY = os.environ.get("HF_HUB_OFFLINE") == "1"

# Keep at most one ONNX model resident in RAM at a time so the container stays well inside Render's 512 MB limit.
model_lock = threading.Lock()
_active_kind: str | None = None
_active_model = None


def _swap_model(kind: str, factory):
    global _active_kind, _active_model
    if _active_kind == kind and _active_model is not None:
        return _active_model
    _active_model = None
    _active_kind = None
    gc.collect()
    _active_model = factory()
    _active_kind = kind
    return _active_model


def get_embedding_model() -> TextEmbedding:
    name = _EMBED_ALIASES.get(settings.EMBEDDING_MODEL, settings.EMBEDDING_MODEL)
    return _swap_model(
        "embed",
        lambda: TextEmbedding(model_name=name, cache_dir=_CACHE_DIR, threads=1, local_files_only=_LOCAL_ONLY),
    )


def get_reranker_model() -> TextCrossEncoder:
    name = _RERANK_ALIASES.get(settings.RERANKER_MODEL, settings.RERANKER_MODEL)
    return _swap_model(
        "rerank",
        lambda: TextCrossEncoder(model_name=name, cache_dir=_CACHE_DIR, threads=1, local_files_only=_LOCAL_ONLY),
    )
