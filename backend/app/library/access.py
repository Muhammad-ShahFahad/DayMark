"""Looking up a subject or document that belongs to the signed-in student."""

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Subject, SubjectDocument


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
