from typing import List

from app.services.inference_client import remote_rerank_scores
from app.services.model_runtime import INFERENCE_BATCH_SIZE, get_reranker_model, model_lock
from app.services.pdf_parser import with_document_title


def rerank_documents(query: str, documents: List[dict], top_k: int = 5) -> List[dict]:
    """
    Re-scores the retrieved documents by passing the (query, document) pair
    through a cross-encoder model.
    """
    if not documents:
        return []

    texts = [with_document_title(doc["payload"]["text"], doc["payload"].get("filename")) for doc in documents]

    scores = remote_rerank_scores(query, texts)
    if scores is None:
        with model_lock:
            model = get_reranker_model()
            scores = list(model.rerank(query, texts, batch_size=INFERENCE_BATCH_SIZE))

    for i, doc in enumerate(documents):
        doc["relevance_score"] = float(scores[i])

    documents.sort(key=lambda x: x["relevance_score"], reverse=True)

    return documents[:top_k]
