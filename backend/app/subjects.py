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
from app.library import delete_subject_data, remove_stored_files
from app.models import Subject, SubjectAssessment, User
from app.schemas import (
    AssessmentScoreUpdate,
    SubjectAssessmentResponse,
    SubjectCreate,
    SubjectResponse,
)

router = APIRouter(
    prefix="/api/subjects",
    tags=["subjects"],
)


def build_subject_response(
    subject: Subject,
    assessments: list[SubjectAssessment],
) -> SubjectResponse:
    return SubjectResponse(
        id=subject.id,
        name=subject.name,
        code=subject.code,
        description=subject.description,
        expected_quiz_count=subject.expected_quiz_count,
        total_max_marks=sum(item.max_marks for item in assessments),
        assessments=assessments,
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
    subject = Subject(
        user_id=current_user.id,
        name=subject_data.name.strip(),
        code=subject_data.code,
        description=subject_data.description,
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
    invalidate_user_cache(current_user.id, "subjects", "performance", "library")

    saved_assessments = db.scalars(
        select(SubjectAssessment)
        .where(SubjectAssessment.subject_id == subject.id)
        .order_by(SubjectAssessment.id)
    ).all()

    return build_subject_response(subject, list(saved_assessments))


@router.get("", response_model=list[SubjectResponse])
def list_subjects(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    cache_key = user_cache_key("subjects", current_user.id)
    cached_subjects = get_cached_json(cache_key)
    if cached_subjects is not None:
        return cached_subjects

    subjects = db.scalars(
        select(Subject).where(Subject.user_id == current_user.id).order_by(Subject.name)
    ).all()

    if not subjects:
        set_cached_json(cache_key, [])
        return []

    subject_ids = [subject.id for subject in subjects]

    assessments = db.scalars(
        select(SubjectAssessment)
        .where(SubjectAssessment.subject_id.in_(subject_ids))
        .order_by(SubjectAssessment.id)
    ).all()

    assessments_by_subject: dict[int, list[SubjectAssessment]] = {
        subject_id: [] for subject_id in subject_ids
    }

    for assessment in assessments:
        assessments_by_subject[assessment.subject_id].append(assessment)

    result = [
        build_subject_response(
            subject,
            assessments_by_subject[subject.id],
        )
        for subject in subjects
    ]
    set_cached_json(
        cache_key,
        [subject.model_dump(mode="json") for subject in result],
    )
    return result


@router.patch(
    "/{subject_id}/assessments/{assessment_id}",
    response_model=SubjectAssessmentResponse,
)
def record_assessment_score(
    subject_id: int,
    assessment_id: int,
    score_data: AssessmentScoreUpdate,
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

    if (
        score_data.obtained_marks is not None
        and score_data.obtained_marks > assessment.max_marks
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Marks cannot exceed {assessment.max_marks}.",
        )

    assessment.obtained_marks = score_data.obtained_marks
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
