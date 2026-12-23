import asyncio
import logging
import uuid
from typing import Annotated, List

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import get_current_user, upload_rate_limit
from app.core.redis_client import redis_client
from app.core.text import storable_text
from app.models.document import Document
from app.models.user import User
from app.schemas.document import DocumentResponse, DocumentListResponse
from app.services.embeddings import generate_embeddings
from app.services.pdf_parser import TooManyPagesError, chunk_pages, with_document_title
from app.services.pdf_sandbox import UnreadablePdfError, read_pdf
from app.services.qdrant_service import upsert_document_chunks, delete_document_chunks

logger = logging.getLogger(__name__)

router = APIRouter()

MAX_FILENAME_LENGTH = 255


async def _discard_failed_upload(db: AsyncSession, document_id: uuid.UUID, collection_name: str) -> None:
    """Removes any stored chunks and the row. The user may have deleted the document while it was processed."""
    await db.rollback()
    try:
        await delete_document_chunks(collection_name, document_id)
    except Exception:
        # Answers could still cite the stored chunks, so the document stays in the library for the user to delete
        logger.exception("Deleting the chunks of failed upload %s failed", document_id)
        return
    await db.execute(delete(Document).where(Document.id == document_id))
    await db.commit()


@router.post("/upload", response_model=DocumentResponse, dependencies=[Depends(upload_rate_limit)])
async def upload_document(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    file: UploadFile = File(...)
):
    """
    Uploads a PDF, extracts text, chunks it, embeds it, and stores it in Qdrant.
    """
    filename = storable_text(file.filename)
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported.")

    if len(filename) > MAX_FILENAME_LENGTH:
        raise HTTPException(status_code=400, detail="The file name is too long.")

    if (file.size or 0) > settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File is larger than {settings.MAX_UPLOAD_SIZE_MB} MB.",
        )

    file_bytes = await file.read()
    file_size = len(file_bytes)

    if b"%PDF-" not in file_bytes[:1024]:
        raise HTTPException(status_code=400, detail="The file is not a valid PDF.")

    collection_name = f"user_{current_user.id.hex}_docs"
    
    db_document = Document(
        user_id=current_user.id,
        filename=filename,
        file_size_bytes=file_size,
        qdrant_collection=collection_name,
        is_processed=False
    )
    db.add(db_document)
    await db.commit()
    document_id = db_document.id

    try:
        try:
            pages = await asyncio.to_thread(read_pdf, file_bytes)
        except TooManyPagesError:
            raise HTTPException(
                status_code=422, detail=f"The PDF has more than {settings.MAX_DOCUMENT_PAGES} pages."
            )
        except UnreadablePdfError:
            raise HTTPException(status_code=422, detail="The PDF could not be read. It may be damaged or too complex.")

        chunks, page_numbers = await asyncio.to_thread(chunk_pages, pages)

        if not chunks:
            raise HTTPException(
                status_code=422,
                detail="No text could be extracted from this PDF. Scanned documents are not supported.",
            )

        if len(chunks) > settings.MAX_DOCUMENT_CHUNKS:
            raise HTTPException(status_code=422, detail="The PDF contains too much text. Please upload a shorter one.")

        embeddings = await asyncio.to_thread(
            generate_embeddings, [with_document_title(c, filename) for c in chunks]
        )

        await upsert_document_chunks(
            collection_name=collection_name,
            document_id=document_id,
            chunks=chunks,
            embeddings=embeddings,
            filename=db_document.filename,
            page_numbers=page_numbers
        )

        db_document.page_count = len(pages)
        db_document.chunk_count = len(chunks)
        db_document.is_processed = True
        await db.commit()
        await db.refresh(db_document)

    except Exception as e:
        await _discard_failed_upload(db, document_id, collection_name)
        if isinstance(e, HTTPException):
            raise
        logger.exception("Failed to process document %s", filename)
        raise HTTPException(status_code=500, detail="Failed to process document.")

    await redis_client.invalidate_user_cache(current_user.id.hex)
    return db_document


@router.get("/", response_model=DocumentListResponse)
async def list_documents(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)]
):
    """List all documents uploaded by the current user."""
    result = await db.execute(
        select(Document)
        .where(Document.user_id == current_user.id)
        .order_by(Document.uploaded_at.desc())
    )
    docs = result.scalars().all()
    
    return {
        "documents": docs,
        "total": len(docs)
    }

@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)]
):
    """Delete a document and its vectors."""
    result = await db.execute(
        select(Document)
        .where(Document.id == document_id)
        .where(Document.user_id == current_user.id)
    )
    doc = result.scalar_one_or_none()
    
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
        
    if doc.qdrant_collection:
        await delete_document_chunks(doc.qdrant_collection, doc.id)
        
    await db.delete(doc)
    await db.commit()
    await redis_client.invalidate_user_cache(current_user.id.hex)
    return None
