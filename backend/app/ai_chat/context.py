"""The student's own academic data, as JSON-ready dicts for the prompt."""

from datetime import date

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    ChatConversation,
    Deadline,
    Subject,
    SubjectAssessment,
    User,
)
from app.performance import calculate_performance_summary

# Caps keep the prompt small for students with a long backlog.
UPCOMING_DEADLINE_LIMIT = 30
OVERDUE_DEADLINE_LIMIT = 10


def get_deadline_context(
    db: Session,
    current_user: User,
    subject: Subject | None = None,
) -> dict:
    today = date.today()
    filters = [Deadline.owner_id == current_user.id, Deadline.completed.is_(False)]
    if subject is not None:
        # A deadline's course is free text, matched by course name or code.
        names = [value.strip().lower() for value in (subject.name, subject.code) if value]
        filters.append(func.lower(func.trim(Deadline.course)).in_(names))

    upcoming = db.scalars(
        select(Deadline)
        .where(*filters, Deadline.due_date >= today)
        .order_by(Deadline.due_date, Deadline.id)
        .limit(UPCOMING_DEADLINE_LIMIT)
    ).all()
    overdue = db.scalars(
        select(Deadline)
        .where(*filters, Deadline.due_date < today)
        .order_by(Deadline.due_date.desc(), Deadline.id)
        .limit(OVERDUE_DEADLINE_LIMIT)
    ).all()

    def describe(item: Deadline) -> dict:
        return {
            "title": item.title,
            "type": item.kind,
            "course": item.course,
            "due_date": item.due_date.isoformat(),
            "days_until_due": (item.due_date - today).days,
            "priority": item.priority,
        }

    return {
        "today": today.isoformat(),
        "deadlines": {
            "upcoming": [describe(item) for item in upcoming],
            "overdue": [describe(item) for item in overdue],
        },
    }


def get_student_academic_context(db: Session, current_user: User) -> dict:
    subjects = db.scalars(
        select(Subject)
        .where(Subject.user_id == current_user.id)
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

    assessments_by_subject: dict[int, list[SubjectAssessment]] = {
        subject_id: [] for subject_id in subject_ids
    }
    for assessment in assessments:
        assessments_by_subject[assessment.subject_id].append(assessment)

    performance_by_subject = {
        subject.subject_id: subject for subject in summary.subjects
    }
    return {
        **get_deadline_context(db, current_user),
        "overall_average_percentage": summary.overall_average_percentage,
        "graded_assessment_count": summary.graded_assessment_count,
        "courses": [
            {
                "name": subject.name,
                "average_percentage": performance_by_subject[
                    subject.id
                ].average_percentage,
                "graded_assessments": performance_by_subject[
                    subject.id
                ].graded_assessments,
                "total_assessments": performance_by_subject[
                    subject.id
                ].total_assessments,
                "averages_by_type": performance_by_subject[
                    subject.id
                ].averages_by_type,
                "assessments": [
                    {
                        "title": assessment.title,
                        "type": assessment.assessment_type,
                        "earned_marks": assessment.obtained_marks,
                        "maximum_marks": assessment.max_marks,
                    }
                    for assessment in assessments_by_subject[subject.id]
                ],
            }
            for subject in subjects
        ],
    }


def get_subject_context(
    db: Session,
    conversation: ChatConversation,
    student: User,
) -> tuple[dict, Subject | None]:
    if conversation.subject_id is None:
        return get_student_academic_context(db, student), None

    subject = db.scalar(
        select(Subject).where(
            Subject.id == conversation.subject_id,
            Subject.user_id == student.id,
        )
    )
    if subject is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Subject not found.",
        )
    assessments = db.scalars(
        select(SubjectAssessment)
        .where(SubjectAssessment.subject_id == subject.id)
        .order_by(SubjectAssessment.id)
    ).all()
    performance = calculate_performance_summary([subject], assessments).subjects
    subject_performance = performance[0] if performance else None
    return (
        {
            **get_deadline_context(db, student, subject),
            "course": {
                "id": subject.id,
                "name": subject.name,
                "code": subject.code,
                "description": subject.description,
                "average_percentage": (
                    subject_performance.average_percentage
                    if subject_performance
                    else None
                ),
                "assessments": [
                    {
                        "title": item.title,
                        "type": item.assessment_type,
                        "earned_marks": item.obtained_marks,
                        "maximum_marks": item.max_marks,
                    }
                    for item in assessments
                ],
            }
        },
        subject,
    )
