import os
import threading
from functools import lru_cache

from fastembed import TextEmbedding
from fastembed.rerank.cross_encoder import TextCrossEncoder

from app.core.config import settings

# ONNX exports of the same weights; retrieval results are identical to sentence-transformers
_EMBED_ALIASES = {
    "all-MiniLM-L6-v2": "sentence-transformers/all-MiniLM-L6-v2",
}
_RERANK_ALIASES = {
    "cross-encoder/ms-marco-MiniLM-L-6-v2": "Xenova/ms-marco-MiniLM-L-6-v2",
}
_CACHE_DIR = os.environ.get("FASTEMBED_CACHE_PATH")
_LOCAL_ONLY = os.environ.get("HF_HUB_OFFLINE") == "1"

# One text and one inference at a time keep peak memory under Render's 512 MB limit
INFERENCE_BATCH_SIZE = 1
model_lock = threading.Lock()


@lru_cache(maxsize=1)
def get_embedding_model() -> TextEmbedding:
    name = _EMBED_ALIASES.get(settings.EMBEDDING_MODEL, settings.EMBEDDING_MODEL)
    return TextEmbedding(model_name=name, cache_dir=_CACHE_DIR, threads=1, local_files_only=_LOCAL_ONLY)


@lru_cache(maxsize=1)
def get_reranker_model() -> TextCrossEncoder:
    name = _RERANK_ALIASES.get(settings.RERANKER_MODEL, settings.RERANKER_MODEL)
    return TextCrossEncoder(model_name=name, cache_dir=_CACHE_DIR, threads=1, local_files_only=_LOCAL_ONLY)
