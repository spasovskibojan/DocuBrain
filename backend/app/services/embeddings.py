from typing import List

from app.services.model_runtime import INFERENCE_BATCH_SIZE, get_embedding_model, model_lock


def generate_embeddings(texts: List[str]) -> List[List[float]]:
    """Converts a list of text strings into vector embeddings."""
    with model_lock:
        model = get_embedding_model()
        return [vec.tolist() for vec in model.embed(texts, batch_size=INFERENCE_BATCH_SIZE)]
