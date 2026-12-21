"""Study material the assistant generated, listed and downloaded as PDF."""

import re
from io import BytesIO
from urllib.parse import quote
from xml.sax.saxutils import escape as escape_markup

from fastapi import APIRouter, Depends, HTTPException, Response, status
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai_chat.conversations import get_owned_conversation
from app.database import get_db
from app.dependencies import get_current_user
from app.models import GeneratedArtifact, User
from app.rate_limit import MINUTE, limit_by_user
from app.schemas import GeneratedArtifactResponse

router = APIRouter()


@router.get(
    "/conversations/{conversation_id}/artifacts",
    response_model=list[GeneratedArtifactResponse],
)
def list_conversation_artifacts(
    conversation_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    get_owned_conversation(db, conversation_id, current_user.id)
    return db.scalars(
        select(GeneratedArtifact)
        .where(
            GeneratedArtifact.conversation_id == conversation_id,
            GeneratedArtifact.student_id == current_user.id,
        )
        .order_by(GeneratedArtifact.created_at.desc())
    ).all()


def render_pdf(title: str, content: str) -> bytes:
    pdf_buffer = BytesIO()
    document = SimpleDocTemplate(
        pdf_buffer,
        pagesize=A4,
        rightMargin=54,
        leftMargin=54,
        topMargin=54,
        bottomMargin=54,
        title=title,
    )
    styles = getSampleStyleSheet()
    title_style = styles["Heading1"]
    title_style.alignment = TA_LEFT
    body_style = styles["BodyText"]
    body_style.fontName = "Helvetica"
    body_style.fontSize = 10
    body_style.leading = 14

    story = [
        # Paragraph parses ReportLab markup (e.g. <img src=...> loads files or URLs),
        # so all user-influenced text must be escaped.
        Paragraph(escape_markup(title), title_style),
        Spacer(1, 18),
    ]
    for block in content.split("\n"):
        text = block.strip()
        if not text:
            story.append(Spacer(1, 7))
            continue
        story.append(Paragraph(escape_markup(text), body_style))
        story.append(Spacer(1, 4))
    document.build(story)
    return pdf_buffer.getvalue()


@router.get(
    "/artifacts/{artifact_id}/download",
    # PDF rendering is CPU-heavy.
    dependencies=[Depends(limit_by_user("artifact-pdf", 30, MINUTE))],
)
def download_generated_artifact(
    artifact_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    artifact = db.scalar(
        select(GeneratedArtifact).where(
            GeneratedArtifact.id == artifact_id,
            GeneratedArtifact.student_id == current_user.id,
        )
    )
    if artifact is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Generated file not found.",
        )
    filename = re.sub(r"[^a-zA-Z0-9._-]+", "_", artifact.title).strip("_")
    safe_filename = filename or "study-notes"
    return Response(
        content=render_pdf(artifact.title, artifact.content),
        media_type="application/pdf",
        headers={
            "Content-Disposition": (
                f"attachment; filename*=UTF-8''{quote(safe_filename)}.pdf"
            ),
            "Cache-Control": "private, no-store",
        },
    )
