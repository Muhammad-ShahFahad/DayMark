"""A course's documents: list, upload, edit, read, download, and delete."""

import logging
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote
from xml.etree import ElementTree

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from pypdf.errors import PdfReadError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app import storage
from app.cache import invalidate_user_cache
from app.config import settings
from app.database import get_db
from app.dependencies import get_current_user
from app.library.access import get_owned_document, get_owned_subject
from app.library.cleanup import delete_document_reactions, remove_stored_files
from app.library.processing import (
    SUPPORTED_TYPES,
    TEXT_EXTENSIONS,
    clean_filename,
    embed_chunks,
    extract_document_text,
    split_text_into_chunks,
    validate_file_signature,
)
from app.models import SubjectDocument, SubjectDocumentChunk, User
from app.rate_limit import HOUR, limit_by_user
from app.schemas import (
    DocumentCategory,
    SubjectDocumentResponse,
    SubjectDocumentUpdate,
)

router = APIRouter()
logger = logging.getLogger(__name__)

MAX_FILES_PER_UPLOAD = 8
# The whole batch may be at most this many times the per-file limit.
MAX_UPLOAD_BATCH_BYTES = 4
DOCUMENT_CATEGORIES = {
    "lecture_notes",
    "previous_exam_papers",
    "assignments",
    "books_references",
    "other_materials",
}


def storage_unavailable(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=detail,
    )


@router.get(
    "/{subject_id}/documents",
    response_model=list[SubjectDocumentResponse],
)
def list_documents(
    subject_id: int,
    archived: str = Query(default="active", pattern="^(active|archived|all)$"),
    category: DocumentCategory | None = None,
    search: str = Query(default="", max_length=200),
    sort_by: str = Query(default="date", pattern="^(date|name)$"),
    sort_order: str = Query(default="desc", pattern="^(asc|desc)$"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    get_owned_subject(db, subject_id, current_user.id)
    query = select(SubjectDocument).where(
        SubjectDocument.subject_id == subject_id,
        SubjectDocument.owner_id == current_user.id,
    )
    if archived != "all":
        query = query.where(SubjectDocument.is_archived == (archived == "archived"))
    if category is not None:
        query = query.where(SubjectDocument.category == category)
    if search.strip():
        term = f"%{search.strip()}%"
        query = query.where(
            SubjectDocument.title.ilike(term)
            | SubjectDocument.description.ilike(term)
            | SubjectDocument.original_filename.ilike(term)
        )

    order_column = (
        SubjectDocument.title if sort_by == "name" else SubjectDocument.uploaded_at
    )
    query = query.order_by(
        order_column.asc() if sort_order == "asc" else order_column.desc()
    )
    return db.scalars(query).all()


@router.post(
    "/{subject_id}/documents",
    response_model=list[SubjectDocumentResponse],
    status_code=status.HTTP_201_CREATED,
    # Uploads are parsed on the server, which is CPU- and memory-heavy.
    dependencies=[Depends(limit_by_user("library-upload", 30, HOUR))],
)
def upload_documents(
    subject_id: int,
    files: list[UploadFile] = File(...),
    category: DocumentCategory = Form(default="other_materials"),
    folder: str | None = Form(default=None, max_length=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    subject = get_owned_subject(db, subject_id, current_user.id)
    if not storage.is_configured():
        raise storage_unavailable("Document storage is not configured on the server.")
    if not files or len(files) > MAX_FILES_PER_UPLOAD:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Upload between 1 and {MAX_FILES_PER_UPLOAD} files at a time.",
        )

    total_bytes = 0
    prepared = []
    for uploaded in files:
        filename = clean_filename(uploaded.filename)
        extension = Path(filename).suffix.lower()
        if extension not in SUPPORTED_TYPES:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail=f"{filename} has an unsupported file type.",
            )
        content = uploaded.file.read(settings.max_upload_size_bytes + 1)
        if len(content) > settings.max_upload_size_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=f"{filename} exceeds the per-file upload limit.",
            )
        total_bytes += len(content)
        if total_bytes > settings.max_upload_size_bytes * MAX_UPLOAD_BATCH_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail="The combined upload is too large.",
            )
        if not validate_file_signature(extension, content):
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail=f"{filename} does not match its file extension.",
            )
        prepared.append((filename, extension, content))

    stored_keys = []
    documents = []
    try:
        for filename, extension, content in prepared:
            file_type, content_type = SUPPORTED_TYPES[extension]
            storage_key = f"{uuid.uuid4().hex}{extension}"
            storage.upload_object(storage_key, content, content_type)
            stored_keys.append(storage_key)

            processing_status = "ready"
            extracted_text = None
            chunks = []
            if extension in TEXT_EXTENSIONS:
                processing_status = "queued"
                try:
                    extracted_text = extract_document_text(extension, content)
                    chunks = split_text_into_chunks(extracted_text)
                    processing_status = "ready"
                except (
                    ElementTree.ParseError,
                    PdfReadError,
                    ValueError,
                    zipfile.BadZipFile,
                    KeyError,
                    OSError,
                ):
                    processing_status = "failed"
                    logger.exception(
                        "Could not extract text from uploaded document %s.",
                        storage_key,
                    )

            title = Path(filename).stem[:200] or "Untitled document"
            vectors = embed_chunks(chunks, title)
            document = SubjectDocument(
                subject_id=subject.id,
                owner_id=current_user.id,
                title=title,
                original_filename=filename,
                storage_key=storage_key,
                file_type=file_type,
                content_type=content_type,
                file_size=len(content),
                category=category,
                folder=folder.strip() if folder and folder.strip() else None,
                processing_status=processing_status,
                extracted_text=extracted_text,
            )
            db.add(document)
            db.flush()
            db.add_all(
                SubjectDocumentChunk(
                    document_id=document.id,
                    subject_id=subject.id,
                    owner_id=current_user.id,
                    chunk_index=index,
                    content=chunk,
                    embedding=vectors[index] if vectors else None,
                )
                for index, chunk in enumerate(chunks)
            )
            documents.append(document)
        db.commit()
        invalidate_user_cache(current_user.id, "library")
    except storage.StorageError as exc:
        db.rollback()
        remove_stored_files(stored_keys)
        logger.exception("Could not upload subject documents to storage.")
        raise storage_unavailable(
            "File storage is unavailable. Please try again shortly."
        ) from exc
    except SQLAlchemyError as exc:
        db.rollback()
        remove_stored_files(stored_keys)
        logger.exception("Could not save uploaded subject documents.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The documents could not be saved.",
        ) from exc

    for document in documents:
        db.refresh(document)
    return documents


@router.patch(
    "/{subject_id}/documents/{document_id}",
    response_model=SubjectDocumentResponse,
)
def update_document(
    subject_id: int,
    document_id: int,
    update: SubjectDocumentUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    document = get_owned_document(db, subject_id, document_id, current_user.id)
    values = update.model_dump(exclude_unset=True)
    if not values:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="No document changes were provided.",
        )
    if "title" in values and not values["title"]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Document title cannot be empty.",
        )
    if "visibility" in values and values["visibility"] is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Choose who can see this document.",
        )
    if "category" in values and values["category"] not in DOCUMENT_CATEGORIES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Choose a valid document category.",
        )
    for field, value in values.items():
        setattr(document, field, value)
    document.updated_at = datetime.now(timezone.utc)
    db.commit()
    invalidate_user_cache(current_user.id, "library")
    db.refresh(document)
    return document


@router.get("/{subject_id}/documents/{document_id}/text")
def get_document_text(
    subject_id: int,
    document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    document = get_owned_document(db, subject_id, document_id, current_user.id)
    if document.file_type not in {"pdf", "docx", "txt"}:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Text preview is not available for this file type.",
        )
    return {
        "text": document.extracted_text or "",
        "processing_status": document.processing_status,
    }


@router.get("/{subject_id}/documents/{document_id}/file")
def get_document_file(
    subject_id: int,
    document_id: int,
    download: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    document = get_owned_document(db, subject_id, document_id, current_user.id)
    try:
        content = storage.download_object(document.storage_key)
    except storage.StorageError as exc:
        logger.exception("Could not download document %s from storage.", document.id)
        raise storage_unavailable(
            "File storage is unavailable. Please try again shortly."
        ) from exc
    if content is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document file not found.",
        )
    disposition = "attachment" if download else "inline"
    headers = {
        "Content-Disposition": (
            f"{disposition}; filename*=UTF-8''{quote(document.original_filename)}"
        ),
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
    }
    return Response(content=content, media_type=document.content_type, headers=headers)


@router.delete(
    "/{subject_id}/documents/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_document(
    subject_id: int,
    document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    document = get_owned_document(db, subject_id, document_id, current_user.id)
    storage_key = document.storage_key
    db.execute(
        SubjectDocumentChunk.__table__.delete().where(
            SubjectDocumentChunk.document_id == document.id,
            SubjectDocumentChunk.owner_id == current_user.id,
        )
    )
    delete_document_reactions(db, [document.id])
    db.delete(document)
    db.commit()
    invalidate_user_cache(current_user.id, "library")
    failed_files = remove_stored_files([storage_key])
    if failed_files:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The document record was removed, but its stored file could not be deleted.",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
