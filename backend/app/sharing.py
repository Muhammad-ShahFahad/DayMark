"""Study material that students share with friends or with everyone.

A document is shared by setting its visibility in the owner's library
(PATCH /api/library/.../documents/{id}) or here. This module decides who may
see it and serves the shared feed, likes, saves, and downloads, plus the
owner's own controls: change who sees it, unshare, or delete it.

Who a document is shared with (friends or everyone) is the owner's business:
responses give `visibility` only to the owner.
"""

import logging
from datetime import datetime, timezone
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import storage
from app.cache import invalidate_user_cache
from app.database import get_db
from app.dependencies import get_current_user
from app.library.documents import delete_document
from app.models import DocumentLike, SavedDocument, Semester, Subject, SubjectDocument, User
from app.schemas import (
    DocumentCategory,
    SharingUpdate,
    SharedDocumentOwner,
    SharedDocumentPage,
    SharedDocumentResponse,
)
from app.social.avatars import avatar_url
from app.social.course_codes import normalize_course_code, normalized_code_column
from app.social.relationships import (
    blocked_either_way_query,
    ensure_username,
    friend_ids_query,
)

router = APIRouter(prefix="/api/shared", tags=["shared materials"])
logger = logging.getLogger(__name__)

PROFILE_DOCUMENT_LIMIT = 50


def shared_with_viewer(viewer_id: int):
    """SQL condition: a shared (not private) document the viewer may open."""
    return and_(
        SubjectDocument.visibility != "private",
        or_(
            SubjectDocument.owner_id == viewer_id,
            and_(
                SubjectDocument.is_archived.is_(False),
                SubjectDocument.owner_id.not_in(blocked_either_way_query(viewer_id)),
                or_(
                    SubjectDocument.visibility == "public",
                    and_(
                        SubjectDocument.visibility == "friends",
                        SubjectDocument.owner_id.in_(friend_ids_query(viewer_id)),
                    ),
                ),
            ),
        ),
    )


def get_visible_document(db: Session, viewer: User, document_id: int) -> SubjectDocument:
    document = db.scalar(
        select(SubjectDocument).where(
            SubjectDocument.id == document_id,
            or_(
                SubjectDocument.owner_id == viewer.id,
                shared_with_viewer(viewer.id),
            ),
        )
    )
    if document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found.",
        )
    return document


def _like_counts():
    return (
        select(
            DocumentLike.document_id.label("document_id"),
            func.count(DocumentLike.id).label("like_count"),
        )
        .group_by(DocumentLike.document_id)
        .subquery()
    )


def _build_responses(
    db: Session,
    viewer: User,
    rows: list[tuple[SubjectDocument, Subject, User, int | None, str | None]],
) -> list[SharedDocumentResponse]:
    ids = [document.id for document, *_ in rows]
    liked = set(
        db.scalars(
            select(DocumentLike.document_id).where(
                DocumentLike.user_id == viewer.id,
                DocumentLike.document_id.in_(ids),
            )
        ).all()
    )
    saved = set(
        db.scalars(
            select(SavedDocument.document_id).where(
                SavedDocument.user_id == viewer.id,
                SavedDocument.document_id.in_(ids),
            )
        ).all()
    )
    responses = []
    for document, subject, owner, like_count, semester_name in rows:
        responses.append(
            SharedDocumentResponse(
                id=document.id,
                title=document.title,
                description=document.description,
                category=document.category,
                file_type=document.file_type,
                file_size=document.file_size,
                original_filename=document.original_filename,
                visibility=document.visibility if document.owner_id == viewer.id else None,
                uploaded_at=document.uploaded_at,
                course_name=subject.name,
                course_code=subject.code,
                owner=SharedDocumentOwner(
                    username=ensure_username(db, owner),
                    full_name=owner.full_name,
                    avatar_url=avatar_url(db, owner),
                ),
                like_count=like_count or 0,
                liked_by_me=document.id in liked,
                saved_by_me=document.id in saved,
                is_mine=document.owner_id == viewer.id,
                semester_name=semester_name,
            )
        )
    return responses


def _base_query(viewer: User):
    likes = _like_counts()
    query = (
        select(SubjectDocument, Subject, User, likes.c.like_count, Semester.name)
        .join(Subject, Subject.id == SubjectDocument.subject_id)
        .join(User, User.id == SubjectDocument.owner_id)
        .outerjoin(Semester, Semester.id == Subject.semester_id)
        .outerjoin(likes, likes.c.document_id == SubjectDocument.id)
        .where(shared_with_viewer(viewer.id))
    )
    return query, likes


def shared_documents_for_owner(
    db: Session,
    viewer: User,
    owner: User,
) -> list[SharedDocumentResponse]:
    query, _ = _base_query(viewer)
    rows = db.execute(
        query.where(SubjectDocument.owner_id == owner.id)
        .order_by(SubjectDocument.uploaded_at.desc(), SubjectDocument.id.desc())
        .limit(PROFILE_DOCUMENT_LIMIT)
    ).all()
    return _build_responses(db, viewer, [tuple(row) for row in rows])


@router.get("/documents", response_model=SharedDocumentPage)
def list_shared_documents(
    scope: str = Query(default="everyone", pattern="^(everyone|friends|saved|mine)$"),
    q: str = Query(default="", max_length=200),
    course_code: str = Query(default="", max_length=32),
    category: DocumentCategory | None = None,
    sort: str = Query(default="newest", pattern="^(newest|popular)$"),
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0, le=10_000),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query, likes = _base_query(current_user)

    if scope == "friends":
        query = query.where(SubjectDocument.owner_id.in_(friend_ids_query(current_user.id)))
    elif scope == "saved":
        query = query.where(
            SubjectDocument.id.in_(
                select(SavedDocument.document_id).where(
                    SavedDocument.user_id == current_user.id
                )
            )
        )
    elif scope == "mine":
        query = query.where(SubjectDocument.owner_id == current_user.id)

    code = normalize_course_code(course_code)
    if code:
        query = query.where(normalized_code_column(Subject.code) == code)
    if category is not None:
        query = query.where(SubjectDocument.category == category)
    if q.strip():
        escaped = (
            q.strip().lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        )
        term = f"%{escaped}%"
        query = query.where(
            or_(
                *(
                    func.lower(column).like(term, escape="\\")
                    for column in (
                        SubjectDocument.title,
                        SubjectDocument.description,
                        SubjectDocument.original_filename,
                        Subject.name,
                        Subject.code,
                    )
                )
            )
        )

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0

    newest = (SubjectDocument.uploaded_at.desc(), SubjectDocument.id.desc())
    if sort == "popular":
        query = query.order_by(func.coalesce(likes.c.like_count, 0).desc(), *newest)
    else:
        query = query.order_by(*newest)

    rows = db.execute(query.limit(limit).offset(offset)).all()
    return SharedDocumentPage(
        items=_build_responses(db, current_user, [tuple(row) for row in rows]),
        total=total,
    )


@router.get("/documents/{document_id}", response_model=SharedDocumentResponse)
def get_shared_document(
    document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query, _ = _base_query(current_user)
    row = db.execute(query.where(SubjectDocument.id == document_id)).first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found.",
        )
    return _build_responses(db, current_user, [tuple(row)])[0]


@router.get("/documents/{document_id}/file")
def download_shared_document(
    document_id: int,
    download: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    document = get_visible_document(db, current_user, document_id)
    try:
        content = storage.download_object(document.storage_key)
    except storage.StorageError as exc:
        logger.exception("Could not download shared document %s.", document.id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="File storage is unavailable. Please try again shortly.",
        ) from exc
    if content is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document file not found.",
        )
    disposition = "attachment" if download else "inline"
    return Response(
        content=content,
        media_type=document.content_type,
        headers={
            "Content-Disposition": (
                f"{disposition}; filename*=UTF-8''{quote(document.original_filename)}"
            ),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


def _others_document(db: Session, viewer: User, document_id: int, action: str) -> SubjectDocument:
    document = get_visible_document(db, viewer, document_id)
    if document.owner_id == viewer.id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"You cannot {action} your own document.",
        )
    if document.visibility == "private":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found.",
        )
    return document


def _like_state(db: Session, viewer: User, document_id: int) -> dict:
    count = db.scalar(
        select(func.count(DocumentLike.id)).where(DocumentLike.document_id == document_id)
    )
    liked = db.scalar(
        select(DocumentLike.id).where(
            DocumentLike.document_id == document_id,
            DocumentLike.user_id == viewer.id,
        )
    )
    return {"like_count": count or 0, "liked_by_me": liked is not None}


@router.post("/documents/{document_id}/like")
def like_document(
    document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _others_document(db, current_user, document_id, "like")
    db.add(DocumentLike(document_id=document_id, user_id=current_user.id))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()  # Already liked.
    return _like_state(db, current_user, document_id)


@router.delete("/documents/{document_id}/like")
def unlike_document(
    document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    db.execute(
        DocumentLike.__table__.delete().where(
            DocumentLike.document_id == document_id,
            DocumentLike.user_id == current_user.id,
        )
    )
    db.commit()
    return _like_state(db, current_user, document_id)


@router.post("/documents/{document_id}/save")
def save_document(
    document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _others_document(db, current_user, document_id, "save")
    db.add(SavedDocument(document_id=document_id, user_id=current_user.id))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()  # Already saved.
    return {"saved_by_me": True}


@router.delete("/documents/{document_id}/save")
def unsave_document(
    document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    db.execute(
        SavedDocument.__table__.delete().where(
            SavedDocument.document_id == document_id,
            SavedDocument.user_id == current_user.id,
        )
    )
    db.commit()
    return {"saved_by_me": False}


# --- the owner's controls ---------------------------------------------------


def _own_document(db: Session, owner: User, document_id: int) -> SubjectDocument:
    document = db.scalar(
        select(SubjectDocument).where(
            SubjectDocument.id == document_id,
            SubjectDocument.owner_id == owner.id,
        )
    )
    if document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found.",
        )
    return document


@router.put("/documents/{document_id}/visibility")
def set_document_visibility(
    document_id: int,
    sharing: SharingUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Share with friends or everyone, or unshare ("private")."""
    document = _own_document(db, current_user, document_id)
    document.visibility = sharing.visibility
    document.updated_at = datetime.now(timezone.utc)
    db.commit()
    invalidate_user_cache(current_user.id, "library")
    return {"visibility": document.visibility}


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_own_document(
    document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a document from the owner's library, from the shared page."""
    document = _own_document(db, current_user, document_id)
    return delete_document(
        subject_id=document.subject_id,
        document_id=document.id,
        db=db,
        current_user=current_user,
    )
