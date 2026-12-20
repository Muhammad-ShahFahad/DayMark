"""Semesters group a student's courses. A completed semester's courses and
materials leave the current pages and are listed under Past Semesters."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.cache import invalidate_user_cache
from app.database import get_db
from app.dependencies import get_current_user
from app.models import Semester, Subject, SubjectAssessment, SubjectDocument, User
from app.schemas import (
    PastCourse,
    PastSemester,
    SemesterResponse,
    SemesterUpdate,
    SharingResult,
    SharingUpdate,
)

router = APIRouter(prefix="/api/semesters", tags=["semesters"])

# Everything that lists courses or materials changes when a semester does.
AFFECTED_CACHES = ("subjects", "library", "performance")


def clean_semester_name(name: str) -> str:
    return " ".join(name.split())


def find_semester_by_name(db: Session, user_id: int, name: str) -> Semester | None:
    return db.scalar(
        select(Semester).where(
            Semester.user_id == user_id,
            func.lower(Semester.name) == clean_semester_name(name).lower(),
        )
    )


def get_or_create_semester(db: Session, user_id: int, name: str) -> Semester:
    """The student's semester with this name (any case), created if new.

    Courses cannot be added to a completed semester.
    """
    semester = find_semester_by_name(db, user_id, name)
    if semester is None:
        semester = Semester(user_id=user_id, name=clean_semester_name(name))
        db.add(semester)
        db.flush()
    elif semester.is_completed:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"{semester.name} is completed. Reopen it in Past Semesters to add courses.",
        )
    return semester


def semesters_by_id(db: Session, semester_ids) -> dict[int, Semester]:
    ids = {semester_id for semester_id in semester_ids if semester_id is not None}
    if not ids:
        return {}
    return {
        semester.id: semester
        for semester in db.scalars(select(Semester).where(Semester.id.in_(ids)))
    }


def completed_semester_ids(user_id: int):
    """Subquery of the student's completed semester ids."""
    return select(Semester.id).where(
        Semester.user_id == user_id,
        Semester.is_completed.is_(True),
    )


def get_owned_semester(db: Session, semester_id: int, user_id: int) -> Semester:
    semester = db.scalar(
        select(Semester).where(Semester.id == semester_id, Semester.user_id == user_id)
    )
    if semester is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Semester not found.",
        )
    return semester


def _course_counts(db: Session, user_id: int) -> dict[int, int]:
    rows = db.execute(
        select(Subject.semester_id, func.count(Subject.id))
        .where(Subject.user_id == user_id, Subject.semester_id.is_not(None))
        .group_by(Subject.semester_id)
    ).all()
    return dict(rows)


def _semester_response(semester: Semester, course_count: int) -> SemesterResponse:
    return SemesterResponse(
        id=semester.id,
        name=semester.name,
        is_completed=semester.is_completed,
        completed_at=semester.completed_at,
        created_at=semester.created_at,
        course_count=course_count,
    )


@router.get("", response_model=list[SemesterResponse])
def list_semesters(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    semesters = db.scalars(
        select(Semester)
        .where(Semester.user_id == current_user.id)
        .order_by(Semester.is_completed, Semester.created_at.desc(), Semester.id.desc())
    ).all()
    counts = _course_counts(db, current_user.id)
    return [_semester_response(semester, counts.get(semester.id, 0)) for semester in semesters]


@router.get("/past", response_model=list[PastSemester])
def list_past_semesters(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Completed semesters with their courses, marks, and material counts."""
    from app.subjects import load_assessments

    semesters = db.scalars(
        select(Semester)
        .where(Semester.user_id == current_user.id, Semester.is_completed.is_(True))
        .order_by(Semester.completed_at.desc(), Semester.id.desc())
    ).all()
    if not semesters:
        return []

    subjects = db.scalars(
        select(Subject)
        .where(Subject.semester_id.in_([semester.id for semester in semesters]))
        .order_by(Subject.name)
    ).all()
    subject_ids = [subject.id for subject in subjects]
    assessments = load_assessments(db, subject_ids)
    document_counts = {
        subject_id: (total, shared or 0)
        for subject_id, total, shared in db.execute(
            select(
                SubjectDocument.subject_id,
                func.count(SubjectDocument.id),
                func.sum(case((SubjectDocument.visibility != "private", 1), else_=0)),
            )
            .where(
                SubjectDocument.owner_id == current_user.id,
                SubjectDocument.subject_id.in_(subject_ids),
            )
            .group_by(SubjectDocument.subject_id)
        ).all()
    }

    courses_by_semester: dict[int, list[PastCourse]] = {s.id: [] for s in semesters}
    names = {semester.id: semester for semester in semesters}
    for subject in subjects:
        items = assessments.get(subject.id, [])
        graded = [item for item in items if item.obtained_marks is not None]
        total, shared = document_counts.get(subject.id, (0, 0))
        semester = names[subject.semester_id]
        courses_by_semester[subject.semester_id].append(
            PastCourse(
                id=subject.id,
                name=subject.name,
                code=subject.code,
                description=subject.description,
                expected_quiz_count=subject.expected_quiz_count,
                total_max_marks=sum(item.max_marks for item in items),
                assessments=items,
                semester_id=semester.id,
                semester_name=semester.name,
                semester_completed=True,
                document_count=total,
                shared_document_count=shared,
                earned_marks=sum(item.obtained_marks for item in graded),
                graded_max_marks=sum(item.max_marks for item in graded),
            )
        )

    return [
        PastSemester(
            id=semester.id,
            name=semester.name,
            completed_at=semester.completed_at,
            courses=courses_by_semester[semester.id],
        )
        for semester in semesters
    ]


@router.patch("/{semester_id}", response_model=SemesterResponse)
def update_semester(
    semester_id: int,
    update: SemesterUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    semester = get_owned_semester(db, semester_id, current_user.id)
    values = update.model_dump(exclude_unset=True)
    if not values or any(value is None for value in values.values()):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Send a new name or a completed status.",
        )

    if "name" in values:
        name = clean_semester_name(values["name"])
        existing = find_semester_by_name(db, current_user.id, name)
        if existing is not None and existing.id != semester.id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"You already have a semester called {existing.name}.",
            )
        semester.name = name

    if "is_completed" in values and values["is_completed"] != semester.is_completed:
        semester.is_completed = values["is_completed"]
        semester.completed_at = (
            datetime.now(timezone.utc) if semester.is_completed else None
        )

    db.commit()
    db.refresh(semester)
    invalidate_user_cache(current_user.id, *AFFECTED_CACHES)
    return _semester_response(
        semester, _course_counts(db, current_user.id).get(semester.id, 0)
    )


@router.delete("/{semester_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_semester(
    semester_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete an empty semester. Courses must be removed or moved first."""
    semester = get_owned_semester(db, semester_id, current_user.id)
    if _course_counts(db, current_user.id).get(semester.id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Move or remove this semester's courses before deleting it.",
        )
    db.delete(semester)
    db.commit()
    invalidate_user_cache(current_user.id, *AFFECTED_CACHES)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def set_documents_visibility(db: Session, owner_id: int, subject_ids, visibility: str) -> int:
    documents = db.scalars(
        select(SubjectDocument).where(
            SubjectDocument.owner_id == owner_id,
            SubjectDocument.subject_id.in_(subject_ids),
        )
    ).all()
    now = datetime.now(timezone.utc)
    for document in documents:
        document.visibility = visibility
        document.updated_at = now
    db.commit()
    invalidate_user_cache(owner_id, "library")
    return len(documents)


@router.put("/{semester_id}/sharing", response_model=SharingResult)
def share_semester_materials(
    semester_id: int,
    sharing: SharingUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Set who can see every material in every course of the semester."""
    semester = get_owned_semester(db, semester_id, current_user.id)
    subject_ids = select(Subject.id).where(
        Subject.semester_id == semester.id,
        Subject.user_id == current_user.id,
    )
    return SharingResult(
        updated=set_documents_visibility(
            db, current_user.id, subject_ids, sharing.visibility
        )
    )
