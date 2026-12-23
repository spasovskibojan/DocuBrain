import asyncio
import uuid
from typing import List

import httpx
from qdrant_client import AsyncQdrantClient
from qdrant_client.http import models
from qdrant_client.http.exceptions import UnexpectedResponse

from app.core.config import settings
from app.services.pdf_parser import with_document_title

REQUEST_TIMEOUT_SECONDS = 20
HTTP_CONFLICT = 409
# Qdrant closes idle connections after about 5 seconds; reusing one at that moment fails the request
CONNECTION_LIMITS = httpx.Limits(max_connections=100, keepalive_expiry=2)

# cloud_inference lets the Qdrant server compute the BM25 vectors from text
if settings.QDRANT_URL:
    qdrant_client = AsyncQdrantClient(url=settings.QDRANT_URL, api_key=settings.QDRANT_API_KEY, cloud_inference=True, timeout=REQUEST_TIMEOUT_SECONDS, limits=CONNECTION_LIMITS)
else:
    qdrant_client = AsyncQdrantClient(host=settings.QDRANT_HOST, port=settings.QDRANT_PORT, cloud_inference=True, timeout=REQUEST_TIMEOUT_SECONDS, limits=CONNECTION_LIMITS)

# Output size of all-MiniLM-L6-v2
VECTOR_SIZE = 384
DENSE_VECTOR = "dense"
SPARSE_VECTOR = "bm25"
BM25_MODEL = "qdrant/bm25"

# A collection reports that it exists before it can store points, so parallel first uploads take turns
_collection_lock = asyncio.Lock()


def bm25(text: str) -> models.Document:
    return models.Document(text=text, model=BM25_MODEL)


async def ensure_collection_exists(collection_name: str) -> None:
    """Creates a Qdrant collection for a specific user if it doesn't already exist."""
    async with _collection_lock:
        exists = await qdrant_client.collection_exists(collection_name)
        if not exists:
            try:
                await qdrant_client.create_collection(
                    collection_name=collection_name,
                    vectors_config={
                        DENSE_VECTOR: models.VectorParams(size=VECTOR_SIZE, distance=models.Distance.COSINE)
                    },
                    sparse_vectors_config={
                        SPARSE_VECTOR: models.SparseVectorParams(modifier=models.Modifier.IDF)
                    },
                )
            except UnexpectedResponse as e:
                # Another replica created it in the meantime
                if e.status_code != HTTP_CONFLICT:
                    raise
        # Also for an existing collection: creating the indexes may have failed the first time
        await ensure_payload_indexes(collection_name)


# Fields used in filters. Qdrant Cloud runs in strict mode and rejects filters on fields without an index.
PAYLOAD_INDEXES = {
    "document_id": models.PayloadSchemaType.KEYWORD,
    "chunk_index": models.PayloadSchemaType.INTEGER,
}


async def ensure_payload_indexes(collection_name: str) -> None:
    """Creating an index that already exists is a no-op, so this is safe to run on existing collections."""
    for field_name, field_schema in PAYLOAD_INDEXES.items():
        await qdrant_client.create_payload_index(
            collection_name=collection_name, field_name=field_name, field_schema=field_schema, wait=True
        )

UPSERT_BATCH_SIZE = 64


async def upsert_document_chunks(
    collection_name: str, 
    document_id: uuid.UUID, 
    chunks: List[str], 
    embeddings: List[List[float]],
    filename: str | None = None,
    page_numbers: List[int] | None = None
) -> None:
    """Inserts chunk vectors and their payload (metadata) into Qdrant."""
    
    await ensure_collection_exists(collection_name)
    
    points = []
    for i, (chunk, embedding) in enumerate(zip(chunks, embeddings)):
        point = models.PointStruct(
            id=str(uuid.uuid4()),
            vector={DENSE_VECTOR: embedding, SPARSE_VECTOR: bm25(with_document_title(chunk, filename))},
            payload={
                "document_id": str(document_id),
                "chunk_index": i,
                "filename": filename,
                "page_number": page_numbers[i] if page_numbers else 1,
                "text": chunk
            }
        )
        points.append(point)
        
    for start in range(0, len(points), UPSERT_BATCH_SIZE):
        await qdrant_client.upsert(
            collection_name=collection_name,
            points=points[start:start + UPSERT_BATCH_SIZE]
        )

async def delete_document_chunks(collection_name: str, document_id: uuid.UUID) -> None:
    """Deletes all chunks associated with a specific document from Qdrant."""
    exists = await qdrant_client.collection_exists(collection_name)
    if not exists:
        return
        
    await qdrant_client.delete(
        collection_name=collection_name,
        points_selector=models.FilterSelector(
            filter=models.Filter(
                must=[
                    models.FieldCondition(
                        key="document_id",
                        match=models.MatchValue(value=str(document_id))
                    )
                ]
            )
        )
    )


COPY_BATCH_SIZE = 256


async def copy_collection_points(
    source_collection: str, target_collection: str, document_id_map: dict[str, str]
) -> None:
    """
    Copies all points with their stored vectors into another collection, so nothing is embedded again.
    document_id_map maps source document ids to the ids of the copied documents.
    """
    await ensure_collection_exists(target_collection)

    offset = None
    while True:
        points, offset = await qdrant_client.scroll(
            collection_name=source_collection,
            limit=COPY_BATCH_SIZE,
            offset=offset,
            with_payload=True,
            with_vectors=True,
        )
        if points:
            await qdrant_client.upsert(
                collection_name=target_collection,
                points=[
                    models.PointStruct(
                        id=str(uuid.uuid4()),
                        vector=point.vector,
                        payload={**point.payload, "document_id": document_id_map[point.payload["document_id"]]},
                    )
                    for point in points
                ],
            )
        if offset is None:
            return


async def delete_collection(collection_name: str) -> None:
    if await qdrant_client.collection_exists(collection_name):
        await qdrant_client.delete_collection(collection_name)
