import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.api import query as query_api
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.models.query_history import QueryHistory
from app.models.user import User
from app.services import demo as demo_service
from scripts import seed_demo

pytestmark = pytest.mark.asyncio

QUESTION = "What is the total?"
OLD_ANSWER = "It is 100 [2]."
NEW_ANSWER = "It is 100 [1]."


class FakePipeline:
    def __init__(self, error=None):
        self.error = error

    async def ainvoke(self, state, config=None):
        if self.error:
            raise self.error
        return {"answer": NEW_ANSWER, "reranked_docs": []}


async def _refresh(monkeypatch, pipeline):
    """Refreshes the only sample answer of a new template and returns the answers the template has afterwards."""
    async def no_qdrant(*args):
        return None

    email = f"template_{uuid.uuid4().hex[:8]}@example.com"
    monkeypatch.setattr(settings, "DEMO_TEMPLATE_EMAIL", email)
    monkeypatch.setattr(demo_service, "copy_collection_points", no_qdrant)
    monkeypatch.setattr(demo_service, "delete_collection", no_qdrant)
    monkeypatch.setattr(seed_demo, "delete_collection", no_qdrant)
    monkeypatch.setattr(seed_demo, "SAMPLE_QUESTIONS", [QUESTION])
    monkeypatch.setattr(query_api, "rag_app", pipeline)

    async with AsyncSessionLocal() as db:
        template = User(email=email, hashed_password="unused")
        db.add(template)
        await db.flush()
        template_id = template.id
        db.add(QueryHistory(user_id=template_id, question=QUESTION, answer=OLD_ANSWER, source_chunks=[]))
        await db.commit()
        try:
            await seed_demo.prepare_answers(db, template, refresh=True)
        except HTTPException:
            assert pipeline.error

    async with AsyncSessionLocal() as db:
        return (await db.scalars(select(QueryHistory.answer).where(QueryHistory.user_id == template_id))).all()


async def test_refresh_generates_a_new_answer(client, monkeypatch):
    assert await _refresh(monkeypatch, FakePipeline()) == [NEW_ANSWER]


async def test_failed_refresh_keeps_the_old_answer(client, monkeypatch):
    assert await _refresh(monkeypatch, FakePipeline(RuntimeError("quota"))) == [OLD_ANSWER]
