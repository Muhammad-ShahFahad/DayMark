from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.ai_chat import router as ai_chat_router
from app.auth import router as auth_router
from app.cache import redis_client
from app.config import settings
from app.deadlines import router as deadlines_router
from app.library import router as library_router
from app.performance import router as performance_router
from app.semesters import router as semesters_router
from app.sharing import router as sharing_router
from app.social import router as social_router
from app.subjects import router as subjects_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    # The schema is managed only by Alembic (`alembic upgrade head` runs before
    # the server starts); create_all here would hide missing migrations.
    try:
        yield
    finally:
        redis_client.close()


app = FastAPI(
    title="Student Deadline and Performance Tracker",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    # The login token travels in an HttpOnly cookie, which the browser only
    # sends cross-origin when credentials are allowed.
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(ai_chat_router)
app.include_router(deadlines_router)
app.include_router(library_router)
app.include_router(performance_router)
app.include_router(subjects_router)
app.include_router(semesters_router)
app.include_router(social_router)
app.include_router(sharing_router)


@app.get("/health")
def health_check():
    return {"status": "ok"}
