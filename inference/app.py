"""
Runs the embedding model and the reranker for the demo backend, whose free host has too little CPU for them.
They are the same ONNX models the backend loads itself when this service is unavailable.
"""
import os
import secrets
import threading
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastembed import TextEmbedding
from fastembed.rerank.cross_encoder import TextCrossEncoder
from pydantic import BaseModel, Field

MODELS_DIR = Path(__file__).parent / "models"
MAX_TEXTS = 64
BATCH_SIZE = 1

embedding_model = TextEmbedding(
    "sentence-transformers/all-MiniLM-L6-v2", threads=1, specific_model_path=str(MODELS_DIR / "embedding")
)
reranker_model = TextCrossEncoder(
    "Xenova/ms-marco-MiniLM-L-6-v2", threads=1, specific_model_path=str(MODELS_DIR / "reranker")
)
# Requests run in worker threads; the tokenizers cannot be shared by concurrent calls
model_lock = threading.Lock()

bearer_scheme = HTTPBearer()


def require_token(credentials: Annotated[HTTPAuthorizationCredentials, Depends(bearer_scheme)]) -> None:
    if not secrets.compare_digest(credentials.credentials.encode(), os.environ["INFERENCE_TOKEN"].encode()):
        raise HTTPException(status_code=401, detail="Invalid token")


class EmbedRequest(BaseModel):
    texts: list[str] = Field(max_length=MAX_TEXTS)


class RerankRequest(BaseModel):
    query: str
    texts: list[str] = Field(max_length=MAX_TEXTS)


app = FastAPI(title="DocuBrain inference")


@app.get("/health")
def health():
    return {"status": "healthy"}


@app.post("/embed", dependencies=[Depends(require_token)])
def embed(request: EmbedRequest):
    with model_lock:
        return {"embeddings": [v.tolist() for v in embedding_model.embed(request.texts, batch_size=BATCH_SIZE)]}


@app.post("/rerank", dependencies=[Depends(require_token)])
def rerank(request: RerankRequest):
    with model_lock:
        scores = reranker_model.rerank(request.query, request.texts, batch_size=BATCH_SIZE)
        return {"scores": [float(score) for score in scores]}
