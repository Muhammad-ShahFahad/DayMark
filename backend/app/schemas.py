from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from datetime import date, datetime
from typing import Literal


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=20)


class ChatResponse(BaseModel):
    reply: str


def _strip_name(value: object) -> object:
    return value.strip() if isinstance(value, str) else value


class UserCreate(BaseModel):
    full_name: str = Field(min_length=1, max_length=80)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)

    @field_validator("full_name", mode="before")
    @classmethod
    def strip_full_name(cls, value: object) -> object:
        return _strip_name(value)


class UserResponse(BaseModel):
    id: int
    full_name: str
    email: EmailStr

    model_config = ConfigDict(from_attributes=True)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class GoogleCredentialRequest(BaseModel):
    credential: str = Field(min_length=1, max_length=8192)


class EmailVerificationRequest(BaseModel):
    email: EmailStr
    code: str = Field(pattern=r"^[0-9]{6}$")
    # The code proves inbox ownership; the password proves this sign-up attempt
    # is the one being verified, so nobody else's pre-registered password survives.
    password: str = Field(min_length=1, max_length=128)


class EmailResendRequest(BaseModel):
    email: EmailStr


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class DeadlineCreate(BaseModel):
    title: str = Field(min_length=1, max_length=150)
    course: str | None = Field(default=None, max_length=100)
    due_date: date
    kind: Literal["assignment", "exam", "quiz"] = "assignment"
    priority: Literal["low", "normal", "high"] = "normal"

    @field_validator("title", mode="before")
    @classmethod
    def strip_title(cls, value: object) -> object:
        return _strip_name(value)


class DeadlineResponse(BaseModel):
    id: int
    title: str
    course: str | None
    due_date: date
    kind: str
    priority: str
    completed: bool
    grade: float | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DeadlineUpdate(BaseModel):
    completed: bool


class DeadlineEdit(BaseModel):
    title: str = Field(min_length=1, max_length=150)
    course: str | None = Field(default=None, max_length=100)
    due_date: date
    kind: Literal["assignment", "exam", "quiz"]
    priority: Literal["low", "normal", "high"]

    @field_validator("title", mode="before")
    @classmethod
    def strip_title(cls, value: object) -> object:
        return _strip_name(value)


class GradeUpdate(BaseModel):
    grade: float = Field(ge=0, le=100)


class SubjectPerformance(BaseModel):
    subject_id: int
    subject_name: str
    total_assessments: int
    graded_assessments: int
    total_possible_marks: float
    earned_marks: float
    completion_percentage: float
    average_percentage: float | None
    averages_by_type: dict[str, float]


class PerformanceSummary(BaseModel):
    graded_assessment_count: int
    overall_average_percentage: float | None
    subjects: list[SubjectPerformance]


class QuizPlan(BaseModel):
    max_marks: float = Field(gt=0)


class SubjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    code: str | None = Field(default=None, max_length=32)
    description: str | None = Field(default=None, max_length=500)
    quizzes: list[QuizPlan] = Field(default_factory=list, max_length=50)
    midterm_max_marks: float = Field(gt=0)
    final_max_marks: float = Field(gt=0)

    @field_validator("name", mode="before")
    @classmethod
    def strip_name(cls, value: object) -> object:
        return _strip_name(value)

    @field_validator("code", "description", mode="before")
    @classmethod
    def strip_optional_text(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip() or None
        return value


class SubjectAssessmentResponse(BaseModel):
    id: int
    assessment_type: str
    title: str
    max_marks: float
    obtained_marks: float | None

    model_config = ConfigDict(from_attributes=True)


class SubjectResponse(BaseModel):
    id: int
    name: str
    code: str | None
    description: str | None
    expected_quiz_count: int
    total_max_marks: float
    assessments: list[SubjectAssessmentResponse]

    model_config = ConfigDict(from_attributes=True)


class AssessmentScoreUpdate(BaseModel):
    obtained_marks: float | None = Field(ge=0)


DocumentCategory = Literal[
    "lecture_notes",
    "previous_exam_papers",
    "assignments",
    "books_references",
    "other_materials",
]


class SubjectDocumentResponse(BaseModel):
    id: int
    subject_id: int
    title: str
    original_filename: str
    file_type: str
    content_type: str
    file_size: int
    description: str | None
    category: DocumentCategory
    folder: str | None
    is_archived: bool
    processing_status: Literal["queued", "ready", "failed"]
    uploaded_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class SubjectDocumentUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    category: DocumentCategory | None = None
    folder: str | None = Field(default=None, max_length=100)
    is_archived: bool | None = None

    @field_validator("title", "description", "folder", mode="before")
    @classmethod
    def strip_optional_text(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip() or None
        return value


class SubjectLibrarySummary(BaseModel):
    id: int
    name: str
    code: str | None
    description: str | None
    document_count: int
    note_count: int
    recent_material: str | None
    last_activity: datetime | None
    assessment_progress: float | None


ChatAction = Literal[
    "ask",
    "summarize",
    "explain",
    "mcqs",
    "short_questions",
    "long_questions",
    "flashcards",
    "exam_topics",
    "revision_notes",
    "exam_plan",
]


class ChatConversationCreate(BaseModel):
    subject_id: int | None = Field(default=None, gt=0)
    title: str | None = Field(default=None, max_length=200)

    @field_validator("title", mode="before")
    @classmethod
    def strip_title(cls, value: object) -> object:
        return _strip_name(value)


class ChatConversationUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=200)

    @field_validator("title", mode="before")
    @classmethod
    def strip_title(cls, value: object) -> object:
        return _strip_name(value)


class ChatConversationResponse(BaseModel):
    id: int
    subject_id: int | None
    subject_name: str | None
    title: str
    created_at: datetime
    updated_at: datetime


class PersistentChatRequest(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    action: ChatAction = "ask"
    document_id: int | None = Field(default=None, gt=0)

    @field_validator("content", mode="before")
    @classmethod
    def strip_content(cls, value: object) -> object:
        return _strip_name(value)


class ChatMessageResponse(BaseModel):
    id: int
    conversation_id: int
    role: Literal["user", "assistant", "system"]
    content: str
    metadata_json: dict | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class GeneratedArtifactResponse(BaseModel):
    id: int
    conversation_id: int
    artifact_type: str
    title: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PersistentChatTurnResponse(BaseModel):
    user_message: ChatMessageResponse
    assistant_message: ChatMessageResponse
    artifact: GeneratedArtifactResponse | None = None
