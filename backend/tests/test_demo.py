import uuid
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from sqlalchemy import select, update

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.redis_client import redis_client
from app.models.document import Document
from app.models.query_history import QueryHistory
from app.models.user import User
from app.services import demo as demo_service

pytestmark = pytest.mark.asyncio

PASSWORD = "Str0ngPassw0rd"
SAMPLE_FILES = ["contract.pdf", "invoice.pdf"]
SAMPLE_QUESTION = "What is the total?"


@pytest.fixture
def fake_qdrant(monkeypatch):
    calls = {"copied": [], "deleted": []}

    async def fake_copy(source_collection, target_collection, document_id_map):
        calls["copied"].append((source_collection, target_collection, document_id_map))

    async def fake_delete(collection_name):
        calls["deleted"].append(collection_name)

    monkeypatch.setattr(demo_service, "copy_collection_points", fake_copy)
    monkeypatch.setattr(demo_service, "delete_collection", fake_delete)
    return calls


@pytest_asyncio.fixture
async def template(monkeypatch):
    email = f"template_{uuid.uuid4().hex[:8]}@example.com"
    monkeypatch.setattr(settings, "DEMO_TEMPLATE_EMAIL", email)

    async with AsyncSessionLocal() as db:
        user = User(email=email, hashed_password="unused")
        db.add(user)
        await db.flush()
        for filename in SAMPLE_FILES:
            db.add(Document(
                user_id=user.id,
                filename=filename,
                qdrant_collection=demo_service.collection_for(user.id),
                is_processed=True,
            ))
        await db.commit()
        return user


async def _start_demo(client):
    return await client.post("/api/auth/demo")


async def test_demo_is_unavailable_without_template(client, monkeypatch):
    monkeypatch.setattr(settings, "DEMO_TEMPLATE_EMAIL", None)

    response = await _start_demo(client)
    assert response.status_code == 503


async def test_demo_guest_gets_copy_of_template_documents(client, template, fake_qdrant):
    response = await _start_demo(client)
    assert response.status_code == 200
    token = response.json()["access_token"]
    guest_id = uuid.UUID(response.json()["user"]["id"])

    library = await client.get("/api/documents/", headers={"Authorization": f"Bearer {token}"})
    assert sorted(d["filename"] for d in library.json()["documents"]) == SAMPLE_FILES

    source, target, id_map = fake_qdrant["copied"][0]
    assert source == demo_service.collection_for(template.id)
    assert target == demo_service.collection_for(guest_id)
    assert set(id_map.values()) == {d["id"] for d in library.json()["documents"]}


async def _add_sample_answer(template):
    async with AsyncSessionLocal() as db:
        db.add(QueryHistory(
            user_id=template.id,
            question=SAMPLE_QUESTION,
            answer="It is 100 [1].",
            source_chunks=[{
                "document_id": str(uuid.uuid4()), "document_name": "invoice.pdf", "page_number": 1,
                "chunk_text": "Total 100", "relevance_score": 5.0,
            }],
        ))
        await db.commit()


async def test_guest_gets_prepared_answer_with_own_document_ids(client, template, fake_qdrant):
    await _add_sample_answer(template)
    token = (await _start_demo(client)).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    samples = await client.get("/api/query/samples", headers=headers)
    assert samples.json() == [SAMPLE_QUESTION]

    response = await client.post("/api/query/ask", json={"question": SAMPLE_QUESTION}, headers=headers)
    assert response.status_code == 200
    assert response.json()["answer"] == "It is 100 [1]."
    assert response.json()["from_cache"] is True
    library = (await client.get("/api/documents/", headers=headers)).json()["documents"]
    invoice_id = next(d["id"] for d in library if d["filename"] == "invoice.pdf")
    assert response.json()["sources"][0]["document_id"] == invoice_id


async def test_prepared_answers_stop_when_guest_library_changes(client, template, fake_qdrant):
    await _add_sample_answer(template)
    guest = (await _start_demo(client)).json()
    async with AsyncSessionLocal() as db:
        db.add(Document(user_id=uuid.UUID(guest["user"]["id"]), filename="new.pdf", qdrant_collection="x"))
        await db.commit()

    samples = await client.get("/api/query/samples", headers={"Authorization": f"Bearer {guest['access_token']}"})
    assert samples.json() == []


async def test_expired_guests_are_deleted_with_their_vectors(client, template, fake_qdrant):
    first_guest_id = uuid.UUID((await _start_demo(client)).json()["user"]["id"])
    expired = datetime.now(timezone.utc) - timedelta(hours=settings.DEMO_GUEST_TTL_HOURS + 1)
    async with AsyncSessionLocal() as db:
        await db.execute(update(User).where(User.id == first_guest_id).values(created_at=expired))
        await db.commit()

    await _start_demo(client)

    assert demo_service.collection_for(first_guest_id) in fake_qdrant["deleted"]
    async with AsyncSessionLocal() as db:
        assert await db.scalar(select(User).where(User.id == first_guest_id)) is None


async def test_failed_cleanup_does_not_block_a_new_guest(client, template, fake_qdrant, monkeypatch):
    async def cleanup_fails(db):
        raise ConnectionError("qdrant timeout")

    monkeypatch.setattr(demo_service, "delete_expired_guests", cleanup_fails)
    assert (await _start_demo(client)).status_code == 200


async def test_prepared_answers_do_not_use_the_ai_quota(client, template, fake_qdrant, monkeypatch):
    await _add_sample_answer(template)
    token = (await _start_demo(client)).json()["access_token"]
    monkeypatch.setattr(settings, "DAILY_AI_REQUEST_LIMIT", 100)

    async def daily_caps_reached(key, window_seconds):
        return (101, 3600) if "ai" in key else (1, window_seconds)

    monkeypatch.setattr(redis_client, "hit_rate_limit", daily_caps_reached)
    response = await client.post(
        "/api/query/ask", json={"question": SAMPLE_QUESTION}, headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200


async def test_one_guest_cannot_use_the_whole_quota(client, template, fake_qdrant, monkeypatch):
    token = (await _start_demo(client)).json()["access_token"]

    async def guest_cap_reached(key, window_seconds):
        return (31, 3600) if key.startswith("ai-day:") else (1, window_seconds)

    monkeypatch.setattr(redis_client, "hit_rate_limit", guest_cap_reached)
    response = await client.post(
        "/api/query/ask", json={"question": "Other?"}, headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 429
    assert "workspace" in response.json()["detail"]


async def test_registration_can_be_disabled(client, monkeypatch):
    monkeypatch.setattr(settings, "REGISTRATION_ENABLED", False)

    response = await client.post(
        "/api/auth/register", json={"email": f"user_{uuid.uuid4().hex[:8]}@example.com", "password": PASSWORD}
    )
    assert response.status_code == 403


async def test_daily_ai_limit_blocks_requests_over_the_cap(client, template, fake_qdrant, monkeypatch):
    token = (await _start_demo(client)).json()["access_token"]
    monkeypatch.setattr(settings, "DAILY_AI_REQUEST_LIMIT", 100)

    async def global_cap_reached(key, window_seconds):
        return (101, 3600) if key == "global-ai" else (1, window_seconds)

    monkeypatch.setattr(redis_client, "hit_rate_limit", global_cap_reached)

    response = await client.post(
        "/api/query/ask", json={"question": "What is the total?"}, headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 429
    assert "quota" in response.json()["detail"]


async def test_changed_file_with_a_sample_name_gets_no_prepared_answer(client, template, fake_qdrant):
    await _add_sample_answer(template)
    guest = (await _start_demo(client)).json()
    headers = {"Authorization": f"Bearer {guest['access_token']}"}
    assert (await client.get("/api/query/samples", headers=headers)).json() == [SAMPLE_QUESTION]

    async with AsyncSessionLocal() as db:
        await db.execute(
            update(Document)
            .where(Document.user_id == uuid.UUID(guest["user"]["id"]))
            .where(Document.filename == SAMPLE_FILES[0])
            .values(file_size_bytes=12345)
        )
        await db.commit()

    assert (await client.get("/api/query/samples", headers=headers)).json() == []
