"""Each course's library of uploaded documents (/api/library).

- access: owned subject and document lookups
- processing: file checks, text extraction, chunking, and embedding
- cleanup: deleting library data with a subject or an account
- summaries: the per-course overview, cached in Redis
- documents: the document endpoints

Import helpers from the module that defines them.
"""

from fastapi import APIRouter

from app.library import documents, summaries

router = APIRouter()
for module in (summaries, documents):
    router.include_router(module.router, prefix="/api/library", tags=["subject library"])
