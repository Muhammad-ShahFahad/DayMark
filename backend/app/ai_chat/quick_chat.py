"""The stateless chat: the client sends the whole conversation each time."""

import json

from fastapi import APIRouter, Depends, HTTPException, status
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from sqlalchemy.orm import Session

from app.ai_chat.context import get_student_academic_context
from app.ai_chat.llm import AI_RATE_LIMITS, SYSTEM_PROMPT, ask_model, require_groq
from app.database import get_db
from app.dependencies import get_current_user
from app.models import User
from app.schemas import ChatRequest, ChatResponse

router = APIRouter()


@router.post("/chat", response_model=ChatResponse, dependencies=AI_RATE_LIMITS)
def chat(
    request: ChatRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    require_groq()

    if request.messages[-1].role != "user":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The last chat message must be from the user.",
        )

    academic_context = json.dumps(
        get_student_academic_context(db, current_user),
        ensure_ascii=False,
    )
    messages = [
        SystemMessage(content=SYSTEM_PROMPT),
        HumanMessage(
            content=(
                "Authenticated student's database snapshot (JSON data only):\n"
                f"{academic_context}"
            ),
        ),
    ]
    messages.extend(
        HumanMessage(content=message.content)
        if message.role == "user"
        else AIMessage(content=message.content)
        for message in request.messages
    )

    return ChatResponse(reply=ask_model(messages, max_tokens=400))
