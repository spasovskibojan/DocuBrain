"""
Loads the sample PDFs into the demo template account that every demo guest copies, and runs the sample questions
through the real pipeline so guests get those answers instantly.

    python -m scripts.seed_demo /path/to/samples [--refresh-answers]

Files and questions the template already has are skipped; --refresh-answers asks the sample questions again.
Files whose vectors were lost with the Qdrant cluster are loaded again. Loading a new file drops the prepared answers, because
they no longer match the library, and prepares them again.
"""
import argparse
import asyncio
import io
import secrets
import sys
from pathlib import Path

from fastapi import UploadFile
from sqlalchemy import delete, select

from app.api.documents import upload_document
from app.api.query import ask_question
from app.core.config import settings
from app.core.database import AsyncSessionLocal, engine
from app.core.redis_client import redis_client
from app.core.security import hash_password
from app.models.document import Document
from app.models.query_history import QueryHistory
from app.models.user import User
from app.schemas.query import QueryRequest
from app.services.demo import collection_for, create_guest
from app.services.qdrant_service import delete_collection, qdrant_client
from main import run_migrations


SEED_EMAIL_DOMAIN = "seed.docubrain.example"

SAMPLE_QUESTIONS = [
    "How did the monthly fee change between the 2025 and 2026 Summit agreements?",
    "Which of our invoices has the largest total, and how much is it?",
    "What caused the after-hours incident on June 8, 2026?",
    "What was Lumen Analytics' revenue in 2025?",
    "What is the CEO's salary at Lumen Analytics?",
]


async def get_or_create_template(db) -> User:
    result = await db.execute(select(User).where(User.email == settings.DEMO_TEMPLATE_EMAIL))
    template = result.scalar_one_or_none()
    if template:
        return template

    # Nobody logs in as the template, so its password is never stored anywhere
    template = User(
        email=settings.DEMO_TEMPLATE_EMAIL,
        hashed_password=hash_password(secrets.token_urlsafe(32)),
        company_name="DocuBrain demo",
    )
    db.add(template)
    await db.commit()
    await db.refresh(template)
    return template


async def prepare_answers(db, template: User, refresh: bool) -> None:
    answered = set(await db.scalars(select(QueryHistory.question).where(QueryHistory.user_id == template.id)))
    missing = [question for question in SAMPLE_QUESTIONS if refresh or question not in answered]
    if not missing:
        return

    guest = await create_guest(db)
    guest_collection = collection_for(guest.id)
    # A guest would get the prepared answer that is being replaced
    guest.email = f"seed-{guest.id.hex}@{SEED_EMAIL_DOMAIN}"
    await db.commit()
    try:
        for question in missing:
            response = await ask_question(request=QueryRequest(question=question), current_user=guest, db=db)
            # Removed only now, so a failed request keeps the old answer
            await db.execute(
                delete(QueryHistory)
                .where(QueryHistory.user_id == template.id)
                .where(QueryHistory.question == question)
            )
            # Moving the row also leaves the guest without history, so the next question is not read as a follow-up
            row = await db.get(QueryHistory, response.query_id)
            row.user_id = template.id
            await db.commit()
            print(f"answered {question}\n         {response.answer}")
    finally:
        await db.rollback()
        await delete_collection(guest_collection)
        await db.delete(guest)
        await db.commit()


async def seed(samples_dir: Path, refresh_answers: bool) -> None:
    await run_migrations()
    await redis_client.connect()
    try:
        async with AsyncSessionLocal() as db:
            template = await get_or_create_template(db)
            if not await qdrant_client.collection_exists(collection_for(template.id)):
                await db.execute(delete(Document).where(Document.user_id == template.id))
            existing = await db.execute(select(Document.filename).where(Document.user_id == template.id))
            loaded = set(existing.scalars().all())

            for pdf in sorted(samples_dir.glob("*.pdf")):
                if pdf.name in loaded:
                    print(f"skip   {pdf.name}")
                    continue
                data = pdf.read_bytes()
                upload = UploadFile(file=io.BytesIO(data), filename=pdf.name, size=len(data))
                await db.execute(delete(QueryHistory).where(QueryHistory.user_id == template.id))
                document = await upload_document(current_user=template, db=db, file=upload)
                print(f"loaded {pdf.name}: {document.chunk_count} chunks")

            await prepare_answers(db, template, refresh_answers)
    finally:
        await redis_client.disconnect()
        await engine.dispose()


def main() -> None:
    if not settings.DEMO_TEMPLATE_EMAIL:
        sys.exit("Set DEMO_TEMPLATE_EMAIL first.")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("samples_dir", type=Path)
    parser.add_argument("--refresh-answers", action="store_true")
    args = parser.parse_args()
    # Every visitor sees these answers, so they come only from the main model
    settings.GROQ_ANSWER_FALLBACK = False
    asyncio.run(seed(args.samples_dir, args.refresh_answers))


if __name__ == "__main__":
    main()
