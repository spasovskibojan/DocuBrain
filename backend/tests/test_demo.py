import uuid
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from sqlalchemy import select, update

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.redis_client import redis_client
from app.models.document import Document
from app.models.user import User
from app.services import demo as demo_service

pytestmark = pytest.mark.asyncio

PASSWORD = "Str0ngPassw0rd"
SAMPLE_FILES = ["contract.pdf", "invoice.pdf"]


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
