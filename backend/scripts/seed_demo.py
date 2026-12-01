"""
Loads the sample PDFs into the demo template account that every demo guest copies.

    python -m scripts.seed_demo /path/to/samples

Files the template already has are skipped, so the script can be run again after adding samples.
"""
import asyncio
import io
import secrets
import sys
from pathlib import Path

from fastapi import UploadFile
from sqlalchemy import select

from app.api.documents import upload_document
from app.core.config import settings
from app.core.database import AsyncSessionLocal, engine
from app.core.redis_client import redis_client
from app.core.security import hash_password
from app.models.document import Document
from app.models.user import User
from main import run_migrations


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


async def seed(samples_dir: Path) -> None:
    await run_migrations()
    await redis_client.connect()
    try:
        async with AsyncSessionLocal() as db:
            template = await get_or_create_template(db)
            existing = await db.execute(select(Document.filename).where(Document.user_id == template.id))
            loaded = set(existing.scalars().all())

            for pdf in sorted(samples_dir.glob("*.pdf")):
                if pdf.name in loaded:
                    print(f"skip   {pdf.name}")
                    continue
                data = pdf.read_bytes()
                upload = UploadFile(file=io.BytesIO(data), filename=pdf.name, size=len(data))
                document = await upload_document(current_user=template, db=db, file=upload)
                print(f"loaded {pdf.name}: {document.chunk_count} chunks")
    finally:
        await redis_client.disconnect()
        await engine.dispose()


def main() -> None:
    if not settings.DEMO_TEMPLATE_EMAIL:
        sys.exit("Set DEMO_TEMPLATE_EMAIL first.")
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    asyncio.run(seed(Path(sys.argv[1])))


if __name__ == "__main__":
    main()
