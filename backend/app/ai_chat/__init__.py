"""The AI study assistant (/api/ai).

- llm: the Groq model call, system prompt, and shared rate limits
- context: the student's courses, grades, and deadlines for the prompt
- retrieval: choosing document excerpts (semantic, keyword, and spread)
- quick_chat: the stateless /chat endpoint
- conversations: saved conversations and sending messages in them
- artifacts: generated study material and its PDF download

Import helpers from the module that defines them, so tests that patch a
name patch the copy that is actually used.
"""

from fastapi import APIRouter

from app.ai_chat import artifacts, conversations, quick_chat

router = APIRouter()
for module in (quick_chat, conversations, artifacts):
    router.include_router(module.router, prefix="/api/ai", tags=["AI assistant"])
