from fastapi import APIRouter, Depends
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.cache import get_cached_json, set_cached_json, user_cache_key
from app.database import get_db
from app.dependencies import get_current_user
from app.models import Subject, SubjectAssessment, User
from app.schemas import PerformanceSummary, SubjectPerformance
from app.semesters import completed_semester_ids

router = APIRouter(
    prefix="/api/performance",
    tags=["performance"],
)


def calculate_performance_summary(
    subjects: list[Subject],
    assessments: list[SubjectAssessment],
) -> PerformanceSummary:
    if not subjects:
        return PerformanceSummary(
            graded_assessment_count=0,
            overall_average_percentage=None,
            subjects=[],
        )

    subject_ids = [subject.id for subject in subjects]
    assessments_by_subject: dict[int, list[SubjectAssessment]] = {
        subject_id: [] for subject_id in subject_ids
    }

    for assessment in assessments:
        assessments_by_subject[assessment.subject_id].append(assessment)

    result: list[SubjectPerformance] = []
    all_earned_marks = 0.0
    all_graded_max_marks = 0.0
    graded_count = 0

    for subject in subjects:
        subject_assessments = assessments_by_subject[subject.id]
        graded = [
            item for item in subject_assessments if item.obtained_marks is not None
        ]

        total_possible = sum(item.max_marks for item in subject_assessments)
        graded_max = sum(item.max_marks for item in graded)
        earned = sum(item.obtained_marks for item in graded)

        average = round((earned / graded_max) * 100, 2) if graded_max > 0 else None
        completion = (
            round((len(graded) / len(subject_assessments)) * 100, 2)
            if subject_assessments
            else 0.0
        )

        by_type: dict[str, list[SubjectAssessment]] = {}
        for item in graded:
            by_type.setdefault(item.assessment_type, []).append(item)

        averages_by_type = {}
        for assessment_type, type_items in by_type.items():
            type_max = sum(item.max_marks for item in type_items)
            type_earned = sum(item.obtained_marks for item in type_items)
            averages_by_type[assessment_type] = round(
                (type_earned / type_max) * 100,
                2,
            )

        result.append(
            SubjectPerformance(
                subject_id=subject.id,
                subject_name=subject.name,
                total_assessments=len(subject_assessments),
                graded_assessments=len(graded),
                total_possible_marks=round(total_possible, 2),
                earned_marks=round(earned, 2),
                completion_percentage=completion,
                average_percentage=average,
                averages_by_type=averages_by_type,
            )
        )

        all_earned_marks += earned
        all_graded_max_marks += graded_max
        graded_count += len(graded)

    overall_average = (
        round((all_earned_marks / all_graded_max_marks) * 100, 2)
        if all_graded_max_marks > 0
        else None
    )

    return PerformanceSummary(
        graded_assessment_count=graded_count,
        overall_average_percentage=overall_average,
        subjects=result,
    )


@router.get("/summary", response_model=PerformanceSummary)
def get_performance_summary(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Current courses only; past semesters keep their marks in Past Semesters."""
    cache_key = user_cache_key("performance", current_user.id)
    cached_summary = get_cached_json(cache_key)
    if cached_summary is not None:
        return PerformanceSummary.model_validate(cached_summary)

    subjects = db.scalars(
        select(Subject)
        .where(
            Subject.user_id == current_user.id,
            # Courses without a semester are current too.
            or_(
                Subject.semester_id.is_(None),
                Subject.semester_id.not_in(completed_semester_ids(current_user.id)),
            ),
        )
        .order_by(Subject.name)
    ).all()

    subject_ids = [subject.id for subject in subjects]

    assessments = (
        db.scalars(
            select(SubjectAssessment)
            .where(SubjectAssessment.subject_id.in_(subject_ids))
            .order_by(SubjectAssessment.id)
        ).all()
        if subject_ids
        else []
    )
    summary = calculate_performance_summary(subjects, assessments)
    set_cached_json(cache_key, summary.model_dump(mode="json"))
    return summary
