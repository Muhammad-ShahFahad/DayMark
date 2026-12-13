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
    quizzes: list[QuizPlan] = Field(default_factory=list, max_length=50)
    midterm_max_marks: float = Field(gt=0)
    final_max_marks: float = Field(gt=0)

    @field_validator("name", mode="before")
    @classmethod
    def strip_name(cls, value: object) -> object:
        return _strip_name(value)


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
    expected_quiz_count: int
    total_max_marks: float
    assessments: list[SubjectAssessmentResponse]

    model_config = ConfigDict(from_attributes=True)


class AssessmentScoreUpdate(BaseModel):
    obtained_marks: float | None = Field(ge=0)
