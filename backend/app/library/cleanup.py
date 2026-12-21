"""Removing library data, used when deleting a subject or an account."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import storage
from app.models import (
    ChatConversation,
    ChatMessage,
    DocumentLike,
    GeneratedArtifact,
    SavedDocument,
    SubjectDocument,
    SubjectDocumentChunk,
)


def remove_stored_files(storage_keys: list[str]) -> list[str]:
    """Delete stored documents; return the keys that could not be deleted."""
    return storage.delete_objects(storage_keys)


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
