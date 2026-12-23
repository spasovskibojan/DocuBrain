import asyncio
import logging
import secrets
import uuid
from collections import Counter
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import hash_password
from app.models.document import Document
from app.models.query_history import QueryHistory
from app.models.user import GUEST_EMAIL_DOMAIN, User
from app.services.qdrant_service import copy_collection_points, delete_collection

logger = logging.getLogger(__name__)


class DemoUnavailableError(Exception):
    pass


def collection_for(user_id: uuid.UUID) -> str:
    return f"user_{user_id.hex}_docs"


async def get_template_user(db: AsyncSession) -> User:
    if not settings.DEMO_TEMPLATE_EMAIL:
        raise DemoUnavailableError("The demo is not enabled on this server.")

    result = await db.execute(select(User).where(User.email == settings.DEMO_TEMPLATE_EMAIL))
    template = result.scalar_one_or_none()
    if template is None:
        raise DemoUnavailableError("The demo documents have not been loaded yet.")
    return template


def _library(documents: Sequence[Document]) -> Counter:
    # The size tells a sample from a different file uploaded under the same name
    return Counter((document.filename, document.file_size_bytes) for document in documents)


async def get_sample_answers(db: AsyncSession, user: User) -> dict[str, dict]:
    """
    Answers the pipeline already gave to the template user, keyed by question. They hold only while the guest has
    exactly the template's documents, so a guest who uploads or deletes one gets none.
    """
    if not settings.DEMO_TEMPLATE_EMAIL or not user.is_guest:
        return {}

    template_id = await db.scalar(select(User.id).where(User.email == settings.DEMO_TEMPLATE_EMAIL))
    template_documents = (await db.scalars(select(Document).where(Document.user_id == template_id))).all()
    guest_documents = (await db.scalars(select(Document).where(Document.user_id == user.id))).all()
    if _library(template_documents) != _library(guest_documents):
        return {}

    ids_by_name = {document.filename: str(document.id) for document in guest_documents}
    history = await db.scalars(
        select(QueryHistory).where(QueryHistory.user_id == template_id).order_by(QueryHistory.created_at)
    )
    return {
        row.question: {
            "answer": row.answer,
            "sources": [{**s, "document_id": ids_by_name[s["document_name"]]} for s in row.source_chunks or []],
        }
        for row in history.all()
    }


async def delete_expired_guests(db: AsyncSession) -> None:
    """Removes guest accounts older than the TTL; their documents and history go with them by cascade."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=settings.DEMO_GUEST_TTL_HOURS)
    result = await db.execute(
        select(User)
        .where(User.email.like(f"%@{GUEST_EMAIL_DOMAIN}"))
        .where(User.created_at < cutoff)
    )
    for guest in result.scalars().all():
        await delete_collection(collection_for(guest.id))
        await db.delete(guest)
    await db.commit()


async def create_guest(db: AsyncSession) -> User:
    """Creates a temporary user that owns a copy of the template user's documents and vectors."""
    # Read before the cleanup, because a rollback there unloads the template object
    template_id = (await get_template_user(db)).id
    try:
        await delete_expired_guests(db)
    except Exception:
        # A failed cleanup must not block the visitor; the next guest retries it
        logger.exception("Deleting expired demo guests failed")
        await db.rollback()

    guest = User(
        email=f"guest-{uuid.uuid4().hex[:12]}@{GUEST_EMAIL_DOMAIN}",
        hashed_password=await asyncio.to_thread(hash_password, secrets.token_urlsafe(32)),
        company_name="Demo guest",
    )
    db.add(guest)
    await db.flush()

    template_documents = await db.execute(select(Document).where(Document.user_id == template_id))
    guest_collection = collection_for(guest.id)
    document_id_map = {}
    for source in template_documents.scalars().all():
        copy = Document(
            id=uuid.uuid4(),
            user_id=guest.id,
            filename=source.filename,
            file_size_bytes=source.file_size_bytes,
            page_count=source.page_count,
            chunk_count=source.chunk_count,
            qdrant_collection=guest_collection,
            is_processed=source.is_processed,
        )
        db.add(copy)
        document_id_map[str(source.id)] = str(copy.id)

    try:
        await copy_collection_points(collection_for(template_id), guest_collection, document_id_map)
    except Exception:
        await db.rollback()
        await delete_collection(guest_collection)
        raise

    await db.commit()
    await db.refresh(guest)
    return guest
