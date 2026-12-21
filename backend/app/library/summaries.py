"""The library overview: one card per course, cached in Redis."""

from fastapi import APIRouter, Depends
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.cache import get_cached_json, set_cached_json, user_cache_key
from app.database import get_db
from app.dependencies import get_current_user
from app.library.access import get_owned_subject
from app.models import Semester, Subject, SubjectAssessment, SubjectDocument, User
from app.schemas import SubjectLibrarySummary

router = APIRouter()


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
