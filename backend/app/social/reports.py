"""Reporting a student or a shared document for review."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models import Report, SubjectDocument, User
from app.rate_limit import DAY, limit_by_user
from app.schemas import ReportCreate
from app.social.relationships import find_visible_user

router = APIRouter()


@router.post(
    "/reports",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(limit_by_user("report", 20, DAY))],
)
def create_report(
    report: ReportCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # Imported here to avoid a circular import: sharing uses social helpers.
    from app.sharing import get_visible_document

    if report.target_type == "user":
        person = find_visible_user(db, current_user, report.target)
        if person.id == current_user.id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="You cannot report yourself.",
            )
        target_id = person.id
    else:
        if not report.target.isdigit():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Document not found.",
            )
        document: SubjectDocument = get_visible_document(
            db, current_user, int(report.target)
        )
        if document.owner_id == current_user.id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="You cannot report your own document.",
            )
        target_id = document.id

    db.add(
        Report(
            reporter_id=current_user.id,
            target_type=report.target_type,
            target_id=target_id,
            reason=report.reason,
            details=report.details,
            status="open",
        )
    )
    db.commit()
    return {"detail": "Thanks. The report was sent for review."}
