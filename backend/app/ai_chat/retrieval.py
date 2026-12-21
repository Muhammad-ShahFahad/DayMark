"""Picking which parts of a subject's documents go into the prompt."""

import logging
import re

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import embeddings
from app.models import (
    ChatConversation,
    SubjectDocument,
    SubjectDocumentChunk,
    User,
)
from app.schemas import PersistentChatRequest

logger = logging.getLogger(__name__)

# How many chunks a question pulls in (each chunk is about 1,200 characters).
SEARCH_CHUNK_LIMIT = 6
# Actions that produce study material need the whole syllabus, not only the
# passages closest to the wording of the request. They get a few closely
# related chunks plus chunks spread evenly across the documents.
COVERAGE_ACTIONS = {
    "summarize",
    "mcqs",
    "short_questions",
    "long_questions",
    "flashcards",
    "exam_topics",
    "revision_notes",
    "exam_plan",
}
COVERAGE_RELEVANT_LIMIT = 4
COVERAGE_SPREAD_LIMIT = 6
# A selected document shorter than this is sent whole; longer ones are searched.
FULL_DOCUMENT_CHAR_LIMIT = 12_000
# Most chunks embedded on demand per request, for chunks stored without one.
BACKFILL_LIMIT = 200
STOP_WORDS = {"what", "when", "where", "which", "would", "could", "please"}


def get_document_context(
    db: Session,
    conversation: ChatConversation,
    student: User,
    request: PersistentChatRequest,
) -> tuple[str, list[str]]:
    if conversation.subject_id is None:
        if request.document_id is not None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Documents can only be used in a subject conversation.",
            )
        return "", []

    filters = [
        SubjectDocumentChunk.owner_id == student.id,
        SubjectDocumentChunk.subject_id == conversation.subject_id,
        SubjectDocument.owner_id == student.id,
        SubjectDocument.subject_id == conversation.subject_id,
        SubjectDocument.processing_status == "ready",
    ]
    if request.document_id is not None:
        document = db.scalar(
            select(SubjectDocument).where(
                SubjectDocument.id == request.document_id,
                SubjectDocument.subject_id == conversation.subject_id,
                SubjectDocument.owner_id == student.id,
            )
        )
        if document is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Document not found in this subject library.",
            )
        if not document.extracted_text:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="This document does not contain extractable text.",
            )
        if len(document.extracted_text) <= FULL_DOCUMENT_CHAR_LIMIT:
            return (
                f"[Source: {document.title}]\n{document.extracted_text}",
                [document.title],
            )
        filters.append(SubjectDocumentChunk.document_id == document.id)

    selected = select_chunks(db, filters, request)
    sources = []
    source_names = []
    for title, content in selected:
        sources.append(f"[Source: {title}]\n{content}")
        if title not in source_names:
            source_names.append(title)
    return "\n\n".join(sources), source_names


def chunk_query(filters: list, *columns):
    return (
        select(*columns)
        .join(SubjectDocument, SubjectDocument.id == SubjectDocumentChunk.document_id)
        .where(*filters)
    )


def select_chunks(
    db: Session,
    filters: list,
    request: PersistentChatRequest,
) -> list[tuple[str, str]]:
    """Return (document title, chunk text) pairs to give the model."""
    coverage = request.action in COVERAGE_ACTIONS
    limit = COVERAGE_RELEVANT_LIMIT if coverage else SEARCH_CHUNK_LIMIT

    chunk_ids = semantic_chunk_ids(db, filters, request.content, limit)
    if chunk_ids is None:
        chunk_ids = keyword_chunk_ids(db, filters, request.content, limit)
    if coverage:
        for chunk_id in spread_chunk_ids(db, filters, COVERAGE_SPREAD_LIMIT):
            if chunk_id not in chunk_ids:
                chunk_ids.append(chunk_id)
    if not chunk_ids:
        return []

    rows = db.execute(
        chunk_query(
            filters,
            SubjectDocumentChunk.id,
            SubjectDocument.title,
            SubjectDocumentChunk.content,
        ).where(SubjectDocumentChunk.id.in_(chunk_ids))
    ).all()
    by_id = {row.id: (row.title, row.content) for row in rows}
    return [by_id[chunk_id] for chunk_id in chunk_ids if chunk_id in by_id]


def semantic_chunk_ids(
    db: Session,
    filters: list,
    query: str,
    limit: int,
) -> list[int] | None:
    """Rank chunks by meaning with pgvector, or return None to fall back."""
    if not embeddings.is_configured() or db.get_bind().dialect.name != "postgresql":
        return None
    try:
        backfill_missing_embeddings(db, filters)
        missing = db.scalar(
            chunk_query(filters, func.count(SubjectDocumentChunk.id)).where(
                SubjectDocumentChunk.embedding.is_(None)
            )
        )
        if missing:
            # Searching only the embedded part would hide the rest.
            return None
        query_vector = embeddings.embed_query(query)
    except embeddings.EmbeddingError:
        logger.warning("Semantic search unavailable; using keyword search.", exc_info=True)
        return None
    return list(
        db.scalars(
            chunk_query(filters, SubjectDocumentChunk.id)
            .order_by(
                SubjectDocumentChunk.embedding.cosine_distance(query_vector),
                SubjectDocumentChunk.id,
            )
            .limit(limit)
        )
    )


def backfill_missing_embeddings(db: Session, filters: list) -> None:
    """Embed chunks stored without an embedding (uploaded before embeddings
    were enabled, or while the Gemini API was unavailable)."""
    rows = db.execute(
        chunk_query(filters, SubjectDocumentChunk, SubjectDocument.title)
        .where(SubjectDocumentChunk.embedding.is_(None))
        .order_by(SubjectDocumentChunk.document_id, SubjectDocumentChunk.chunk_index)
        .limit(BACKFILL_LIMIT)
    ).all()
    if not rows:
        return
    by_document: dict[int, tuple[str, list[SubjectDocumentChunk]]] = {}
    for chunk, title in rows:
        by_document.setdefault(chunk.document_id, (title, []))[1].append(chunk)
    try:
        for title, chunks in by_document.values():
            vectors = embeddings.embed_texts(
                [chunk.content for chunk in chunks],
                embeddings.DOCUMENT_TASK,
                title,
            )
            for chunk, vector in zip(chunks, vectors):
                chunk.embedding = vector
    finally:
        # Keep whatever was embedded, even if a later document failed.
        db.commit()


def keyword_chunk_ids(
    db: Session,
    filters: list,
    query: str,
    limit: int,
) -> list[int]:
    rows = db.execute(
        chunk_query(
            filters,
            SubjectDocumentChunk.id,
            SubjectDocument.title,
            SubjectDocumentChunk.content,
        )
    ).all()
    query_terms = {
        term
        for term in re.findall(r"[a-zA-Z0-9]{3,}", query.lower())
        if term not in STOP_WORDS
    }
    ranked = []
    for chunk_id, title, content in rows:
        terms = set(re.findall(r"[a-zA-Z0-9]{3,}", content.lower()))
        ranked.append((len(query_terms & terms), title, chunk_id))
    ranked.sort(key=lambda item: (-item[0], item[1], item[2]))
    selected = [chunk_id for score, _, chunk_id in ranked if score > 0][:limit]
    return selected or [chunk_id for _, _, chunk_id in ranked[:2]]


def spread_chunk_ids(db: Session, filters: list, count: int) -> list[int]:
    """Pick chunks at even intervals through the documents, in reading order."""
    chunk_ids = list(
        db.scalars(
            chunk_query(filters, SubjectDocumentChunk.id).order_by(
                SubjectDocumentChunk.document_id,
                SubjectDocumentChunk.chunk_index,
            )
        )
    )
    if len(chunk_ids) <= count:
        return chunk_ids
    return [
        chunk_ids[(2 * index + 1) * len(chunk_ids) // (2 * count)]
        for index in range(count)
    ]
