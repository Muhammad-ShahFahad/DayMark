import io
import logging
import re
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
from pypdf import PdfReader
from pypdf.errors import PdfReadError
from sqlalchemy import case, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app import embeddings, storage
from app.cache import (
    get_cached_json,
    invalidate_user_cache,
    set_cached_json,
    user_cache_key,
)
from app.config import settings
from app.database import get_db
from app.dependencies import get_current_user
from app.rate_limit import HOUR, limit_by_user
from app.models import (
    ChatConversation,
    ChatMessage,
    DocumentLike,
    GeneratedArtifact,
    SavedDocument,
    Semester,
    Subject,
    SubjectAssessment,
    SubjectDocument,
    SubjectDocumentChunk,
    User,
)
from app.schemas import (
    DocumentCategory,
    SubjectDocumentResponse,
    SubjectDocumentUpdate,
    SubjectLibrarySummary,
)

router = APIRouter(prefix="/api/library", tags=["subject library"])
logger = logging.getLogger(__name__)
MAX_FILES_PER_UPLOAD = 8
MAX_UPLOAD_BATCH_BYTES = 4
MAX_EXTRACTED_TEXT_LENGTH = 250_000
CHUNK_SIZE = 1200
CHUNK_OVERLAP = 160
SUPPORTED_TYPES = {
    ".pdf": ("pdf", "application/pdf"),
    ".docx": (
        "docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ),
    ".png": ("png", "image/png"),
    ".jpg": ("jpg", "image/jpeg"),
    ".jpeg": ("jpeg", "image/jpeg"),
    ".txt": ("txt", "text/plain; charset=utf-8"),
}
DOCUMENT_CATEGORIES = {
    "lecture_notes",
    "previous_exam_papers",
    "assignments",
    "books_references",
    "other_materials",
}


def get_owned_subject(db: Session, subject_id: int, owner_id: int) -> Subject:
    subject = db.scalar(
        select(Subject).where(
            Subject.id == subject_id,
            Subject.user_id == owner_id,
        )
    )
    if subject is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Subject not found.",
        )
    return subject


def get_owned_document(
    db: Session,
    subject_id: int,
    document_id: int,
    owner_id: int,
) -> SubjectDocument:
    document = db.scalar(
        select(SubjectDocument).where(
            SubjectDocument.id == document_id,
            SubjectDocument.subject_id == subject_id,
            SubjectDocument.owner_id == owner_id,
        )
    )
    if document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found.",
        )
    return document


def remove_stored_files(storage_keys: list[str]) -> list[str]:
    """Delete stored documents; return the keys that could not be deleted."""
    return storage.delete_objects(storage_keys)


def storage_unavailable(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=detail,
    )


def delete_document_reactions(db: Session, document_ids) -> None:
    """Remove other students' likes and saves of documents being deleted.

    PostgreSQL would cascade these, but SQLite (used locally) does not
    enforce foreign keys, so they are removed explicitly.
    """
    db.execute(
        DocumentLike.__table__.delete().where(DocumentLike.document_id.in_(document_ids))
    )
    db.execute(
        SavedDocument.__table__.delete().where(SavedDocument.document_id.in_(document_ids))
    )


def delete_subject_data(
    db: Session,
    subject_id: int,
    owner_id: int,
) -> list[str]:
    storage_keys = list(
        db.scalars(
            select(SubjectDocument.storage_key).where(
                SubjectDocument.subject_id == subject_id,
                SubjectDocument.owner_id == owner_id,
            )
        ).all()
    )
    conversation_ids = list(
        db.scalars(
            select(ChatConversation.id).where(
                ChatConversation.subject_id == subject_id,
                ChatConversation.student_id == owner_id,
            )
        ).all()
    )
    if conversation_ids:
        db.execute(
            SubjectDocumentChunk.__table__.delete().where(
                SubjectDocumentChunk.subject_id == subject_id,
                SubjectDocumentChunk.owner_id == owner_id,
            )
        )
        db.execute(
            ChatMessage.__table__.delete().where(
                ChatMessage.conversation_id.in_(conversation_ids)
            )
        )
        db.execute(
            GeneratedArtifact.__table__.delete().where(
                GeneratedArtifact.conversation_id.in_(conversation_ids),
                GeneratedArtifact.student_id == owner_id,
            )
        )
        db.execute(
            ChatConversation.__table__.delete().where(
                ChatConversation.id.in_(conversation_ids),
                ChatConversation.student_id == owner_id,
            )
        )
    db.execute(
        SubjectDocumentChunk.__table__.delete().where(
            SubjectDocumentChunk.subject_id == subject_id,
            SubjectDocumentChunk.owner_id == owner_id,
        )
    )
    delete_document_reactions(
        db,
        select(SubjectDocument.id).where(
            SubjectDocument.subject_id == subject_id,
            SubjectDocument.owner_id == owner_id,
        ),
    )
    db.execute(
        SubjectDocument.__table__.delete().where(
            SubjectDocument.subject_id == subject_id,
            SubjectDocument.owner_id == owner_id,
        )
    )
    return storage_keys


def clean_filename(filename: str | None) -> str:
    raw_name = (filename or "document").replace("\\", "/").rsplit("/", 1)[-1]
    cleaned = "".join(
        character
        for character in raw_name
        if character.isprintable() and character not in {'"', "/", "\\"}
    ).strip()
    return (cleaned or "document")[:255]


def validate_file_signature(extension: str, content: bytes) -> bool:
    if extension == ".pdf":
        return content.startswith(b"%PDF-")
    if extension == ".docx":
        return content.startswith(b"PK")
    if extension == ".png":
        return content.startswith(b"\x89PNG\r\n\x1a\n")
    if extension in {".jpg", ".jpeg"}:
        return content.startswith(b"\xff\xd8\xff")
    if extension == ".txt":
        try:
            content.decode("utf-8-sig")
        except UnicodeDecodeError:
            return False
        return True
    return False


def extract_document_text(extension: str, content: bytes) -> str:
    if extension == ".txt":
        return content.decode("utf-8-sig")[:MAX_EXTRACTED_TEXT_LENGTH]
    if extension == ".docx":
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            document_info = archive.getinfo("word/document.xml")
            if document_info.file_size > MAX_EXTRACTED_TEXT_LENGTH * 2:
                raise ValueError("The Word document contains too much text to index.")
            document = ElementTree.fromstring(archive.read(document_info))
        namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        paragraphs = []
        for paragraph in document.iter(f"{namespace}p"):
            text = "".join(
                node.text or "" for node in paragraph.iter(f"{namespace}t")
            )
            if text.strip():
                paragraphs.append(text)
        return "\n".join(paragraphs)[:MAX_EXTRACTED_TEXT_LENGTH]
    if extension == ".pdf":
        reader = PdfReader(io.BytesIO(content), strict=False)
        if reader.is_encrypted:
            raise ValueError("Password-protected PDFs cannot be indexed.")
        pages = []
        for page in reader.pages[:200]:
            pages.append(page.extract_text() or "")
            if sum(map(len, pages)) >= MAX_EXTRACTED_TEXT_LENGTH:
                break
        return "\n".join(pages)[:MAX_EXTRACTED_TEXT_LENGTH]
    return ""


def split_text_into_chunks(text: str) -> list[str]:
    normalized = re.sub(r"\s+", " ", text).strip()
    chunks = []
    start = 0
    while start < len(normalized):
        end = min(start + CHUNK_SIZE, len(normalized))
        if end < len(normalized):
            boundary = normalized.rfind(" ", start, end)
            if boundary > start + CHUNK_SIZE // 2:
                end = boundary
        chunk = normalized[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(normalized):
            break
        start = max(end - CHUNK_OVERLAP, start + 1)
    return chunks


def embed_chunks(chunks: list[str], title: str) -> list[list[float]] | None:
    """Embed a document's chunks, or return None to store them unembedded.

    A failure here must not fail the upload: chunks without an embedding are
    embedded later, the first time the assistant searches their subject.
    """
    if not chunks or not embeddings.is_configured():
        return None
    try:
        return embeddings.embed_texts(chunks, embeddings.DOCUMENT_TASK, title)
    except embeddings.EmbeddingError:
        logger.exception("Could not embed document %r; it will be embedded later.", title)
        return None


def cached_library_summaries(
    db: Session,
    owner_id: int,
) -> list[SubjectLibrarySummary]:
    """The library overview, read on every dashboard load, served from Redis.

    Every write that changes it (documents, subjects, scores) clears the entry.
    """
    cache_key = user_cache_key("library", owner_id)
    cached = get_cached_json(cache_key)
    if cached is not None:
        return [SubjectLibrarySummary.model_validate(item) for item in cached]
    summaries = subject_library_summaries(db, owner_id)
    set_cached_json(cache_key, [summary.model_dump(mode="json") for summary in summaries])
    return summaries


def subject_library_summaries(
    db: Session,
    owner_id: int,
) -> list[SubjectLibrarySummary]:
    subjects = db.scalars(
        select(Subject).where(Subject.user_id == owner_id).order_by(Subject.name)
    ).all()
    if not subjects:
        return []

    subject_ids = [subject.id for subject in subjects]
    stats = db.execute(
        select(
            SubjectDocument.subject_id,
            func.count(SubjectDocument.id),
            func.sum(
                case((SubjectDocument.category == "lecture_notes", 1), else_=0)
            ),
            func.max(SubjectDocument.uploaded_at),
        )
        .where(
            SubjectDocument.owner_id == owner_id,
            SubjectDocument.subject_id.in_(subject_ids),
        )
        .group_by(SubjectDocument.subject_id)
    ).all()
    stats_by_subject = {
        row[0]: (row[1], row[2] or 0, row[3]) for row in stats
    }

    recent_documents = db.scalars(
        select(SubjectDocument)
        .where(
            SubjectDocument.owner_id == owner_id,
            SubjectDocument.subject_id.in_(subject_ids),
        )
        .order_by(SubjectDocument.uploaded_at.desc())
    ).all()
    recent_by_subject = {}
    for document in recent_documents:
        recent_by_subject.setdefault(document.subject_id, document)

    assessments = db.execute(
        select(
            SubjectAssessment.subject_id,
            func.count(SubjectAssessment.id),
            func.sum(
                case((SubjectAssessment.obtained_marks.is_not(None), 1), else_=0)
            ),
        )
        .where(SubjectAssessment.subject_id.in_(subject_ids))
        .group_by(SubjectAssessment.subject_id)
    ).all()
    progress_by_subject = {
        subject_id: (graded / total * 100 if total else None)
        for subject_id, total, graded in assessments
    }

    semesters = {
        semester.id: semester
        for semester in db.scalars(
            select(Semester).where(
                Semester.id.in_({s.semester_id for s in subjects if s.semester_id})
            )
        )
    }

    results = []
    for subject in subjects:
        semester = semesters.get(subject.semester_id)
        document_count, note_count, last_upload = stats_by_subject.get(
            subject.id,
            (0, 0, None),
        )
        recent = recent_by_subject.get(subject.id)
        results.append(
            SubjectLibrarySummary(
                id=subject.id,
                name=subject.name,
                code=subject.code,
                description=subject.description,
                document_count=document_count,
                note_count=note_count,
                recent_material=recent.title if recent else None,
                last_activity=last_upload or subject.created_at,
                assessment_progress=progress_by_subject.get(subject.id),
                semester_name=semester.name if semester else None,
                semester_completed=semester.is_completed if semester else False,
            )
        )
    return results


@router.get("", response_model=list[SubjectLibrarySummary])
def list_library(
    include_completed: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Current courses' libraries; past semesters are listed separately."""
    summaries = cached_library_summaries(db, current_user.id)
    if include_completed:
        return summaries
    return [summary for summary in summaries if not summary.semester_completed]


@router.get("/{subject_id}", response_model=SubjectLibrarySummary)
def get_subject_library(
    subject_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    get_owned_subject(db, subject_id, current_user.id)
    return next(
        summary
        for summary in cached_library_summaries(db, current_user.id)
        if summary.id == subject_id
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
            if extension in {".pdf", ".docx", ".txt"}:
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
