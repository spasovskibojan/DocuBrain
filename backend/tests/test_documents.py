import asyncio
import uuid
from types import SimpleNamespace

import groq
import httpx
import pytest
from langchain_core.messages import AIMessage
from qdrant_client.http.exceptions import UnexpectedResponse

from app.api import documents as documents_api
from app.api import workflows as workflows_api
from app.api import query as query_api
from app.core.config import settings
from app.core.database import engine
from app.core.redis_client import redis_client
from app.services import qdrant_service

pytestmark = pytest.mark.asyncio

PASSWORD = "Str0ngPassw0rd"


def _make_pdf(*page_texts: str) -> bytes:
    font_id = 3 + 2 * len(page_texts)
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(len(page_texts)))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(page_texts)} >>".encode(),
    ]
    for i, text in enumerate(page_texts):
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {4 + 2 * i} 0 R >>".encode()
        )
        objects.append(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    pdf = b"%PDF-1.4\n"
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(pdf)
    pdf += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    pdf += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    pdf += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    return pdf


@pytest.fixture
def fake_vector_store(monkeypatch):
    stored = {}

    def fake_embeddings(chunks):
        return [[0.0] * 384 for _ in chunks]

    async def fake_upsert(collection_name, document_id, chunks, embeddings, filename=None, page_numbers=None):
        stored[str(document_id)] = {
            "collection": collection_name,
            "chunks": chunks,
            "filename": filename,
            "page_numbers": page_numbers,
        }

    async def fake_delete(collection_name, document_id):
        stored.pop(str(document_id), None)

    monkeypatch.setattr(documents_api, "generate_embeddings", fake_embeddings)
    monkeypatch.setattr(documents_api, "upsert_document_chunks", fake_upsert)
    monkeypatch.setattr(documents_api, "delete_document_chunks", fake_delete)
    return stored


async def _auth_headers(client) -> dict:
    email = f"user_{uuid.uuid4().hex[:8]}@example.com"
    await client.post("/api/auth/register", json={"email": email, "password": PASSWORD})
    login = await client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


async def _upload(client, headers, name="invoice.pdf", text="Invoice total 1000 USD"):
    files = {"file": (name, _make_pdf(text), "application/pdf")}
    return await client.post("/api/documents/upload", files=files, headers=headers)


async def test_upload_stores_chunks_and_lists_document(client, fake_vector_store):
    headers = await _auth_headers(client)

    response = await _upload(client, headers)
    assert response.status_code == 200
    doc = response.json()
    assert doc["is_processed"] is True
    assert doc["chunk_count"] >= 1

    stored = fake_vector_store[doc["id"]]
    assert stored["filename"] == "invoice.pdf"
    assert "Invoice total 1000 USD" in " ".join(stored["chunks"])

    listing = await client.get("/api/documents/", headers=headers)
    assert [d["id"] for d in listing.json()["documents"]] == [doc["id"]]


async def test_upload_keeps_page_number_of_every_chunk(client, fake_vector_store):
    headers = await _auth_headers(client)
    files = {"file": ("contract.pdf", _make_pdf("First page terms", "Second page signatures"), "application/pdf")}

    response = await client.post("/api/documents/upload", files=files, headers=headers)
    assert response.status_code == 200
    doc = response.json()
    assert doc["page_count"] == 2

    stored = fake_vector_store[doc["id"]]
    pages = dict(zip(stored["chunks"], stored["page_numbers"]))
    assert pages == {"First page terms": 1, "Second page signatures": 2}


async def test_upload_rejects_non_pdf(client, fake_vector_store):
    headers = await _auth_headers(client)
    files = {"file": ("notes.txt", b"hello", "text/plain")}
    response = await client.post("/api/documents/upload", files=files, headers=headers)
    assert response.status_code == 400


async def test_upload_rejects_file_that_only_has_a_pdf_name(client, fake_vector_store):
    headers = await _auth_headers(client)
    files = {"file": ("fake.pdf", b"this is not a pdf", "application/pdf")}
    response = await client.post("/api/documents/upload", files=files, headers=headers)
    assert response.status_code == 400


async def test_upload_rejects_file_over_size_limit(client, fake_vector_store, monkeypatch):
    monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE_MB", 0)
    headers = await _auth_headers(client)
    response = await _upload(client, headers)
    assert response.status_code == 413


async def test_upload_without_extractable_text_is_rejected_and_not_stored(client, fake_vector_store):
    headers = await _auth_headers(client)
    response = await _upload(client, headers, text="")
    assert response.status_code == 422

    listing = await client.get("/api/documents/", headers=headers)
    assert listing.json()["documents"] == []


async def test_failed_processing_does_not_leak_internal_error(client, fake_vector_store, monkeypatch):
    def broken_embeddings(chunks):
        raise RuntimeError("secret internal detail")

    monkeypatch.setattr(documents_api, "generate_embeddings", broken_embeddings)
    headers = await _auth_headers(client)
    response = await _upload(client, headers)
    assert response.status_code == 500
    assert "secret internal detail" not in response.text


async def test_users_cannot_access_each_others_documents(client, fake_vector_store):
    owner = await _auth_headers(client)
    other = await _auth_headers(client)
    doc_id = (await _upload(client, owner)).json()["id"]

    listing = await client.get("/api/documents/", headers=other)
    assert listing.json()["documents"] == []

    delete = await client.delete(f"/api/documents/{doc_id}", headers=other)
    assert delete.status_code == 404

    extract = await client.post(f"/api/workflows/extract-invoice?document_id={doc_id}", headers=other)
    assert extract.status_code == 404

    assert doc_id in fake_vector_store


async def test_owner_can_delete_document(client, fake_vector_store):
    headers = await _auth_headers(client)
    doc_id = (await _upload(client, headers)).json()["id"]

    delete = await client.delete(f"/api/documents/{doc_id}", headers=headers)
    assert delete.status_code == 204
    assert doc_id not in fake_vector_store

    listing = await client.get("/api/documents/", headers=headers)
    assert listing.json()["documents"] == []


class FakeLLM:
    def __init__(self, *replies: str):
        self.replies = list(replies)
        self.calls = 0

    def bind(self, **kwargs):
        return self

    async def ainvoke(self, messages, config=None):
        self.calls += 1
        return AIMessage(content=self.replies.pop(0))


@pytest.fixture
def invoice_chunks(monkeypatch):
    captured = {}

    async def fake_scroll(collection_name, scroll_filter, limit, with_payload, with_vectors):
        captured["filter"] = scroll_filter
        points = [
            SimpleNamespace(payload={"chunk_index": 1, "text": "Total 1000 USD"}),
            SimpleNamespace(payload={"chunk_index": 0, "text": "Vendor Acme"}),
        ]
        return points, None

    monkeypatch.setattr(workflows_api.qdrant_client, "scroll", fake_scroll)
    return captured


async def _extract(client, fake_vector_store, monkeypatch, llm):
    monkeypatch.setattr(workflows_api, "llm", llm)
    headers = await _auth_headers(client)
    doc_id = (await _upload(client, headers)).json()["id"]
    return await client.post(f"/api/workflows/extract-invoice?document_id={doc_id}", headers=headers)


async def test_extract_invoice_returns_validated_fields(client, fake_vector_store, invoice_chunks, monkeypatch):
    llm = FakeLLM('{"vendor_name": "Acme", "invoice_date": "2026-04-10", "total_amount": 1000, "tax_amount": null}')

    response = await _extract(client, fake_vector_store, monkeypatch, llm)

    assert response.status_code == 200
    assert response.json() == {
        "vendor_name": "Acme",
        "invoice_date": "2026-04-10",
        "total_amount": "1000",
        "tax_amount": None,
    }
    assert invoice_chunks["filter"].must[1].key == "chunk_index"
    assert 0 in invoice_chunks["filter"].must[1].match.any


async def test_invoice_chunks_include_both_ends_of_long_document():
    assert workflows_api._chunk_indexes(40, 6, edges_only=True) == [0, 1, 2, 37, 38, 39]


async def test_brief_chunks_are_spread_over_whole_document():
    indexes = workflows_api._chunk_indexes(100, 4)
    assert indexes == [0, 25, 50, 75]


async def test_short_document_is_read_whole():
    assert workflows_api._chunk_indexes(3, 12) == [0, 1, 2]
    assert workflows_api._chunk_indexes(None, 5) == [0, 1, 2, 3, 4]


async def test_gaps_between_sampled_chunks_are_marked():
    points = [
        SimpleNamespace(payload={"chunk_index": 5, "text": "end"}),
        SimpleNamespace(payload={"chunk_index": 0, "text": "start"}),
        SimpleNamespace(payload={"chunk_index": 1, "text": "next"}),
    ]
    assert workflows_api._join_chunks(points) == "start\n\nnext\n\n[...]\n\nend"


async def test_overlap_between_neighbouring_chunks_is_not_repeated():
    overlap = "billed at $125.00 per hour during business hours."
    points = [
        SimpleNamespace(payload={"chunk_index": 0, "text": f"1.2 Work is {overlap}"}),
        SimpleNamespace(payload={"chunk_index": 1, "text": f"{overlap}\n2. Term"}),
    ]
    assert workflows_api._join_chunks(points) == f"1.2 Work is {overlap}\n\n2. Term"


async def test_upload_with_too_many_pages_is_rejected(client, fake_vector_store, monkeypatch):
    monkeypatch.setattr(settings, "MAX_DOCUMENT_PAGES", 1)
    headers = await _auth_headers(client)
    files = {"file": ("long.pdf", _make_pdf("one", "two"), "application/pdf")}
    response = await client.post("/api/documents/upload", files=files, headers=headers)
    assert response.status_code == 422
    assert "more than 1 pages" in response.json()["detail"]


async def test_upload_with_too_much_text_is_rejected(client, fake_vector_store, monkeypatch):
    monkeypatch.setattr(settings, "MAX_DOCUMENT_CHUNKS", 0)
    response = await _upload(client, await _auth_headers(client))
    assert response.status_code == 422


async def test_upload_with_a_too_long_name_is_rejected(client, fake_vector_store):
    response = await _upload(client, await _auth_headers(client), name="x" * 300 + ".pdf")
    assert response.status_code == 400


async def test_failed_upload_removes_the_stored_chunks(client, fake_vector_store, monkeypatch):
    async def fail_after_storing(collection_name, document_id, **kwargs):
        fake_vector_store[str(document_id)] = {}
        raise ConnectionError("lost after the first batch")

    monkeypatch.setattr(documents_api, "upsert_document_chunks", fail_after_storing)
    headers = await _auth_headers(client)
    assert (await _upload(client, headers)).status_code == 500
    assert fake_vector_store == {}
    assert (await client.get("/api/documents/", headers=headers)).json()["documents"] == []


async def test_uploads_are_rate_limited(client, fake_vector_store, monkeypatch):
    headers = await _auth_headers(client)

    async def over_limit(key, window_seconds):
        return settings.UPLOAD_RATE_LIMIT_REQUESTS + 1, 30

    monkeypatch.setattr(redis_client, "hit_rate_limit", over_limit)
    assert (await _upload(client, headers)).status_code == 429


async def test_users_cannot_use_each_others_documents_in_ai_endpoints(client, fake_vector_store):
    doc_id = (await _upload(client, await _auth_headers(client))).json()["id"]
    other = await _auth_headers(client)
    own_id = (await _upload(client, other)).json()["id"]

    responses = [
        await client.post("/api/query/ask", json={"question": "Total?", "document_id": doc_id}, headers=other),
        await client.post(f"/api/workflows/executive-brief?document_id={doc_id}", headers=other),
    ]
    assert [r.status_code for r in responses] == [404, 404]
    assert own_id != doc_id


async def test_extract_invoice_reports_a_used_up_quota(client, fake_vector_store, invoice_chunks, monkeypatch):
    class NoQuota(FakeLLM):
        async def ainvoke(self, messages, config=None):
            request = httpx.Request("POST", "http://groq")
            raise groq.RateLimitError("limit", response=httpx.Response(429, request=request), body=None)

    response = await _extract(client, fake_vector_store, monkeypatch, NoQuota())
    assert response.status_code == 429
    assert "quota" in response.json()["detail"]


async def test_extract_invoice_retries_after_invalid_output(client, fake_vector_store, invoice_chunks, monkeypatch):
    llm = FakeLLM(
        '{"vendor": "Acme"}',
        '{"vendor_name": "Acme", "invoice_date": null, "total_amount": "1000", "tax_amount": null}',
    )

    response = await _extract(client, fake_vector_store, monkeypatch, llm)

    assert response.status_code == 200
    assert response.json()["vendor_name"] == "Acme"
    assert llm.calls == 2


async def test_empty_brief_is_an_error_instead_of_a_blank_page(client, fake_vector_store, invoice_chunks, monkeypatch):
    monkeypatch.setattr(workflows_api, "llm", FakeLLM("", " "))
    headers = await _auth_headers(client)
    doc_id = (await _upload(client, headers)).json()["id"]

    response = await client.post(f"/api/workflows/executive-brief?document_id={doc_id}", headers=headers)

    assert response.status_code == 500
    assert response.json()["detail"] == "Failed to generate brief."


@pytest.mark.parametrize("status_code, is_stored", [(409, True), (500, False)])
async def test_only_a_collection_created_meanwhile_is_not_an_error(monkeypatch, status_code, is_stored):
    stored = []

    class FakeQdrant:
        async def collection_exists(self, name):
            return False

        async def create_collection(self, **kwargs):
            raise UnexpectedResponse(status_code, "failed", b"", httpx.Headers())

        async def create_payload_index(self, **kwargs):
            pass

        async def upsert(self, collection_name, points):
            stored.extend(points)

    monkeypatch.setattr(qdrant_service, "qdrant_client", FakeQdrant())
    upload = qdrant_service.upsert_document_chunks("user_docs", uuid.uuid4(), ["text"], [[0.0] * 384])
    if is_stored:
        await upload
    else:
        with pytest.raises(UnexpectedResponse):
            await upload
    assert bool(stored) == is_stored


async def test_extract_invoice_gives_up_after_repeated_invalid_output(client, fake_vector_store, invoice_chunks, monkeypatch):
    llm = FakeLLM("not json", "still not json")

    response = await _extract(client, fake_vector_store, monkeypatch, llm)

    assert response.status_code == 502
    assert llm.calls == 2


async def test_missing_payload_indexes_are_added_to_an_existing_collection(monkeypatch):
    indexed = []

    class FakeQdrant:
        async def collection_exists(self, name):
            return True

        async def create_payload_index(self, field_name, **kwargs):
            indexed.append(field_name)

    monkeypatch.setattr(qdrant_service, "qdrant_client", FakeQdrant())
    await qdrant_service.ensure_collection_exists("user_docs")
    assert indexed == ["document_id", "chunk_index"]


async def test_brief_of_a_long_document_says_that_only_a_part_was_read(
    client, fake_vector_store, invoice_chunks, monkeypatch
):
    headers = await _auth_headers(client)
    doc_id = (await _upload(client, headers)).json()["id"]

    async def is_partial(chunk_limit: int) -> bool:
        monkeypatch.setattr(workflows_api, "BRIEF_CHUNKS", chunk_limit)
        monkeypatch.setattr(workflows_api, "llm", FakeLLM("- one"))
        response = await client.post(f"/api/workflows/executive-brief?document_id={doc_id}", headers=headers)
        return response.json()["is_partial"]

    assert await is_partial(16) is False
    assert await is_partial(0) is True


async def test_too_large_invoice_is_not_sent_again(client, fake_vector_store, invoice_chunks, monkeypatch):
    class TooLarge(FakeLLM):
        async def ainvoke(self, messages, config=None):
            self.calls += 1
            request = httpx.Request("POST", "http://groq")
            raise groq.APIStatusError("too large", response=httpx.Response(413, request=request), body=None)

    llm = TooLarge()
    response = await _extract(client, fake_vector_store, monkeypatch, llm)
    assert response.status_code == 413
    assert llm.calls == 1


async def test_document_deleted_while_its_answer_is_written(client, fake_vector_store, monkeypatch):
    headers = await _auth_headers(client)
    doc_id = (await _upload(client, headers)).json()["id"]

    class DeletesTheDocument:
        async def ainvoke(self, state, config=None):
            await client.delete(f"/api/documents/{doc_id}", headers=headers)
            return {"answer": "It is 100.", "reranked_docs": []}

    monkeypatch.setattr(query_api, "rag_app", DeletesTheDocument())
    response = await client.post("/api/query/ask", json={"question": "Total?", "document_id": doc_id}, headers=headers)
    assert response.status_code == 404


async def test_waiting_questions_do_not_hold_database_connections(client, monkeypatch):
    headers = await _auth_headers(client)
    connections_in_use = []

    class SlowPipeline:
        async def ainvoke(self, state, config=None):
            await asyncio.sleep(0.2)
            connections_in_use.append(engine.pool.checkedout())
            return {"answer": "It is 100.", "reranked_docs": []}

    monkeypatch.setattr(query_api, "rag_app", SlowPipeline())
    responses = await asyncio.gather(*[
        client.post("/api/query/ask", json={"question": f"Total {i}?"}, headers=headers) for i in range(5)
    ])
    assert [r.status_code for r in responses] == [200] * 5
    assert connections_in_use[0] == 0


async def test_failed_upload_stays_deletable_while_its_chunks_cannot_be_removed(client, fake_vector_store, monkeypatch):
    async def unavailable(*args, **kwargs):
        raise ConnectionError("Qdrant is down")

    working_delete = documents_api.delete_document_chunks
    monkeypatch.setattr(documents_api, "upsert_document_chunks", unavailable)
    monkeypatch.setattr(documents_api, "delete_document_chunks", unavailable)
    headers = await _auth_headers(client)
    assert (await _upload(client, headers)).status_code == 500

    [document] = (await client.get("/api/documents/", headers=headers)).json()["documents"]
    assert document["is_processed"] is False

    monkeypatch.setattr(documents_api, "delete_document_chunks", working_delete)
    assert (await client.delete(f"/api/documents/{document['id']}", headers=headers)).status_code == 204
