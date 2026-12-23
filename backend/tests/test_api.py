import asyncio
import uuid
from datetime import timedelta

import pytest

from app.core.body_limit import MAX_JSON_BODY_BYTES
from app.core.config import settings
from app.core.redis_client import redis_client
from app.core.security import create_access_token
from app.services.qdrant_service import qdrant_client

pytestmark = pytest.mark.asyncio

PASSWORD = "Str0ngPassw0rd"


def _new_email() -> str:
    return f"user_{uuid.uuid4().hex[:8]}@example.com"


async def _register(client, email: str, password: str = PASSWORD):
    return await client.post("/api/auth/register", json={"email": email, "password": password})


async def _login(client, email: str, password: str = PASSWORD):
    return await client.post("/api/auth/login", json={"email": email, "password": password})


async def test_health_check(client):
    response = await client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


async def test_register_and_login(client):
    email = _new_email()

    register = await _register(client, email)
    assert register.status_code == 201
    assert register.json()["email"] == email

    login = await _login(client, email)
    assert login.status_code == 200
    assert login.json()["access_token"]
    assert login.json()["user"]["email"] == email


async def test_register_rejects_duplicate_email(client):
    email = _new_email()
    await _register(client, email)

    response = await _register(client, email)
    assert response.status_code == 400


async def test_register_rejects_short_password(client):
    response = await _register(client, _new_email(), password="short")
    assert response.status_code == 422


async def test_login_returns_401_for_bad_credentials(client):
    email = _new_email()
    await _register(client, email)

    wrong_password = await _login(client, email, password="WrongPassw0rd")
    assert wrong_password.status_code == 401

    unknown_user = await _login(client, _new_email())
    assert unknown_user.status_code == 401


async def test_documents_require_auth(client):
    response = await client.get("/api/documents/")
    assert response.status_code == 403


async def test_invalid_token_is_rejected(client):
    response = await client.get("/api/documents/", headers={"Authorization": "Bearer not-a-real-token"})
    assert response.status_code == 401


async def test_expired_token_is_rejected(client):
    token = create_access_token(subject=str(uuid.uuid4()), expires_delta=timedelta(seconds=-1))
    response = await client.get("/api/documents/", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


async def test_large_body_is_rejected_before_authentication(client):
    declared = await client.post("/api/query/ask", content=b"x" * (MAX_JSON_BODY_BYTES + 1))
    assert declared.status_code == 413

    async def chunks():
        for _ in range(3):
            yield b"x" * (MAX_JSON_BODY_BYTES // 2)

    chunked = await client.post("/api/query/ask", content=chunks(), headers={"Content-Type": "application/json"})
    # FastAPI turns an error while reading the body into a 400
    assert chunked.status_code == 400


@pytest.mark.parametrize("question", ["", "   ", "\x00", "x" * 2001])
async def test_invalid_questions_are_rejected(client, question):
    email = _new_email()
    await _register(client, email)
    token = (await _login(client, email)).json()["access_token"]
    response = await client.post(
        "/api/query/ask", json={"question": question}, headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 422


async def test_unexpected_errors_keep_cors_headers(client, monkeypatch):
    async def broken():
        raise RuntimeError("secret internal detail")

    monkeypatch.setattr(redis_client, "ping", broken)
    response = await client.get("/api/health", headers={"Origin": "http://site"})
    assert response.status_code == 500
    assert "access-control-allow-origin" in response.headers
    assert "secret" not in response.text


async def test_forged_forwarded_header_does_not_change_the_limited_ip(client, monkeypatch):
    keys = []

    async def record(key, window_seconds):
        keys.append(key)
        return 1, window_seconds

    monkeypatch.setattr(redis_client, "hit_rate_limit", record)
    monkeypatch.setattr(settings, "RENDER_EXTERNAL_URL", "https://api.example")
    await client.post(
        "/api/auth/login",
        json={"email": _new_email(), "password": PASSWORD},
        headers={"X-Forwarded-For": "203.0.113.1", "CF-Connecting-IP": "198.51.100.7"},
    )
    assert keys == ["auth:198.51.100.7"]


async def test_new_user_has_empty_library(client):
    email = _new_email()
    await _register(client, email)
    token = (await _login(client, email)).json()["access_token"]

    response = await client.get("/api/documents/", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.json() == {"documents": [], "total": 0}


async def test_readiness_follows_qdrant_availability(client, monkeypatch):
    async def up():
        return None

    async def down():
        raise ConnectionError("qdrant is down")

    monkeypatch.setattr(qdrant_client, "get_collections", up)
    ready = await client.get("/api/health/ready")
    assert ready.status_code == 200
    assert ready.json() == {"status": "ready", "postgres": True, "qdrant": True}

    monkeypatch.setattr(qdrant_client, "get_collections", down)
    unavailable = await client.get("/api/health/ready")
    assert unavailable.status_code == 503
    assert unavailable.json()["qdrant"] is False


async def test_login_is_rate_limited(client, monkeypatch):
    async def over_limit(key, window_seconds):
        return settings.AUTH_RATE_LIMIT_REQUESTS + 1, 30

    monkeypatch.setattr(redis_client, "hit_rate_limit", over_limit)

    response = await _login(client, _new_email())
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "30"


async def test_email_case_does_not_matter(client):
    email = _new_email()
    await _register(client, email.upper())

    assert (await _login(client, email)).status_code == 200
    assert (await _login(client, email.upper())).status_code == 200
    assert (await _register(client, email.title())).status_code == 400


async def test_same_registration_sent_twice_creates_one_account(client):
    email = _new_email()
    responses = await asyncio.gather(*[_register(client, email) for _ in range(5)])
    assert sorted(r.status_code for r in responses) == [201, 400, 400, 400, 400]


async def test_too_long_company_name_is_rejected(client):
    user = {"email": _new_email(), "password": PASSWORD, "company_name": "x" * 256}
    assert (await client.post("/api/auth/register", json=user)).status_code == 422
