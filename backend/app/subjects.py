from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cache import (
    get_cached_json,
    invalidate_user_cache,
    set_cached_json,
    user_cache_key,
)
from app.database import get_db
from app.dependencies import get_current_user
from app.library.access import get_owned_subject
from app.library.cleanup import delete_subject_data, remove_stored_files
from app.models import Semester, Subject, SubjectAssessment, User
from app.schemas import (
    AssessmentUpdate,
    SharingResult,
    SharingUpdate,
    SubjectAssessmentResponse,
    SubjectCreate,
    SubjectResponse,
    SubjectUpdate,
)
from app.semesters import (
    AFFECTED_CACHES,
    get_or_create_semester,
    semesters_by_id,
    set_documents_visibility,
)

router = APIRouter(
    prefix="/api/subjects",
    tags=["subjects"],
)


def load_assessments(db: Session, subject_ids: list[int]) -> dict[int, list[SubjectAssessment]]:
    by_subject: dict[int, list[SubjectAssessment]] = {subject_id: [] for subject_id in subject_ids}
    if not subject_ids:
        return by_subject
    for assessment in db.scalars(
        select(SubjectAssessment)
        .where(SubjectAssessment.subject_id.in_(subject_ids))
        .order_by(SubjectAssessment.id)
    ):
        by_subject[assessment.subject_id].append(assessment)
    return by_subject


def build_subject_response(
    subject: Subject,
    assessments: list[SubjectAssessment],
    semester: Semester | None = None,
) -> SubjectResponse:
    return SubjectResponse(
        id=subject.id,
        name=subject.name,
        code=subject.code,
        description=subject.description,
        expected_quiz_count=subject.expected_quiz_count,
        total_max_marks=sum(item.max_marks for item in assessments),
        assessments=assessments,
        semester_id=semester.id if semester else None,
        semester_name=semester.name if semester else None,
        semester_completed=semester.is_completed if semester else False,
    )


@router.post(
    "",
    response_model=SubjectResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_subject(
    subject_data: SubjectCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    semester = get_or_create_semester(db, current_user.id, subject_data.semester)
    subject = Subject(
        user_id=current_user.id,
        name=subject_data.name.strip(),
        code=subject_data.code,
        description=subject_data.description,
        semester_id=semester.id,
        expected_quiz_count=len(subject_data.quizzes),
    )

    db.add(subject)
    db.flush()

    assessments = [
        SubjectAssessment(
            subject_id=subject.id,
            assessment_type="quiz",
            title=f"Quiz {number}",
            max_marks=quiz.max_marks,
        )
        for number, quiz in enumerate(subject_data.quizzes, start=1)
    ]

    assessments.extend(
        [
            SubjectAssessment(
                subject_id=subject.id,
                assessment_type="midterm",
                title="Midterm",
                max_marks=subject_data.midterm_max_marks,
            ),
            SubjectAssessment(
                subject_id=subject.id,
                assessment_type="final",
                title="Final",
                max_marks=subject_data.final_max_marks,
            ),
        ]
    )

    db.add_all(assessments)
    db.commit()
    db.refresh(subject)
    db.refresh(semester)
    invalidate_user_cache(current_user.id, *AFFECTED_CACHES)

    return build_subject_response(
        subject, load_assessments(db, [subject.id])[subject.id], semester
    )


def all_subject_responses(db: Session, user_id: int) -> list[SubjectResponse]:
    """Every course of the student, current and past, served from Redis."""
    cache_key = user_cache_key("subjects", user_id)
    cached_subjects = get_cached_json(cache_key)
    if cached_subjects is not None:
        return [SubjectResponse.model_validate(item) for item in cached_subjects]

    subjects = db.scalars(
        select(Subject).where(Subject.user_id == user_id).order_by(Subject.name)
    ).all()
    assessments = load_assessments(db, [subject.id for subject in subjects])
    semesters = semesters_by_id(db, (subject.semester_id for subject in subjects))
    result = [
        build_subject_response(
            subject,
            assessments[subject.id],
            semesters.get(subject.semester_id),
        )
        for subject in subjects
    ]
    set_cached_json(cache_key, [subject.model_dump(mode="json") for subject in result])
    return result


@router.get("", response_model=list[SubjectResponse])
def list_subjects(
    include_completed: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Current courses; pass include_completed=true to add past semesters."""
    subjects = all_subject_responses(db, current_user.id)
    if include_completed:
        return subjects
    return [subject for subject in subjects if not subject.semester_completed]


@router.patch("/{subject_id}", response_model=SubjectResponse)
def move_subject(
    subject_id: int,
    update: SubjectUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Put a course in a semester, e.g. one created before semesters existed."""
    subject = get_owned_subject(db, subject_id, current_user.id)
    semester = get_or_create_semester(db, current_user.id, update.semester)
    subject.semester_id = semester.id
    db.commit()
    db.refresh(subject)
    db.refresh(semester)
    invalidate_user_cache(current_user.id, *AFFECTED_CACHES)
    return build_subject_response(
        subject, load_assessments(db, [subject.id])[subject.id], semester
    )


@router.put("/{subject_id}/sharing", response_model=SharingResult)
def share_subject_materials(
    subject_id: int,
    sharing: SharingUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Set who can see every material in this course."""
    subject = get_owned_subject(db, subject_id, current_user.id)
    return SharingResult(
        updated=set_documents_visibility(
            db, current_user.id, [subject.id], sharing.visibility
        )
    )


@router.patch(
    "/{subject_id}/assessments/{assessment_id}",
    response_model=SubjectAssessmentResponse,
)
def update_assessment(
    subject_id: int,
    assessment_id: int,
    update_data: AssessmentUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    assessment = db.scalar(
        select(SubjectAssessment)
        .join(Subject, SubjectAssessment.subject_id == Subject.id)
        .where(
            SubjectAssessment.id == assessment_id,
            SubjectAssessment.subject_id == subject_id,
            Subject.user_id == current_user.id,
        )
    )

    if assessment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Assessment not found.",
        )

    changed = update_data.model_fields_set

    if "obtained_marks" in changed:
        if (
            update_data.obtained_marks is not None
            and update_data.obtained_marks > assessment.max_marks
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Marks cannot exceed {assessment.max_marks}.",
            )
        assessment.obtained_marks = update_data.obtained_marks

    if "scheduled_date" in changed:
        assessment.scheduled_date = update_data.scheduled_date

    db.commit()
    db.refresh(assessment)
    invalidate_user_cache(current_user.id, "subjects", "performance", "library")

    return assessment


@router.delete("/{subject_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_subject(
    subject_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    subject = db.scalar(
        select(Subject).where(
            Subject.id == subject_id,
            Subject.user_id == current_user.id,
        )
    )

    if subject is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Course not found.",
        )

    storage_keys = delete_subject_data(db, subject.id, current_user.id)
    db.delete(subject)
    db.commit()
    failed_files = remove_stored_files(storage_keys)
    if failed_files:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=(
                "The course was removed, but some stored library files "
                "could not be deleted."
            ),
        )
    invalidate_user_cache(current_user.id, "subjects", "performance", "library")

    return Response(status_code=status.HTTP_204_NO_CONTENT)
