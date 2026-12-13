from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.ai_chat import router as ai_chat_router
from app.auth import router as auth_router
from app.cache import redis_client
from app.config import settings
from app.database import Base, engine
from app.deadlines import router as deadlines_router
from app.performance import router as performance_router
from app.subjects import router as subjects_router
import app.models


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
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
    allow_origins=[
        origin.strip().rstrip("/")
        for origin in settings.frontend_origins.split(",")
        if origin.strip()
    ],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(ai_chat_router)
app.include_router(deadlines_router)
app.include_router(performance_router)
app.include_router(subjects_router)


@app.get("/health")
def health_check():
    return {"status": "ok"}
