"""Text embeddings from the Gemini API, stored in Postgres with pgvector.

Chunks are embedded once at upload with the RETRIEVAL_DOCUMENT task type and
each question with RETRIEVAL_QUERY, so cosine distance between them ranks
chunks by meaning rather than by shared words.
"""

import logging
import math

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

# Must match the vector column created by the migration. 768 keeps storage
# small and stays well under pgvector's 2,000-dimension index limit.
EMBEDDING_DIMENSIONS = 768
# The batch endpoint accepts at most 100 texts per request.
BATCH_SIZE = 100
# gemini-embedding-001 reads up to 2,048 tokens; longer input is cut here.
MAX_INPUT_CHARS = 8000

DOCUMENT_TASK = "RETRIEVAL_DOCUMENT"
QUERY_TASK = "RETRIEVAL_QUERY"

_API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:batchEmbedContents"
_client = httpx.Client(timeout=httpx.Timeout(30.0, connect=5.0))


class EmbeddingError(Exception):
    """The embedding service is unavailable or returned an unusable result."""


def is_configured() -> bool:
    return bool(settings.gemini_api_key)


def _normalize(values: list[float]) -> list[float]:
    # Gemini only normalizes full 3,072-dimension output; shorter vectors must
    # be normalized by the caller for cosine similarity to compare fairly.
    norm = math.sqrt(sum(value * value for value in values))
    if norm == 0:
        raise EmbeddingError("The embedding service returned an empty vector.")
    return [value / norm for value in values]


def _embed_batch(texts: list[str], task_type: str, title: str | None) -> list[list[float]]:
    model = settings.gemini_embedding_model
    requests = []
    for text in texts:
        request = {
            "model": f"models/{model}",
            "content": {"parts": [{"text": text[:MAX_INPUT_CHARS]}]},
            "taskType": task_type,
            "outputDimensionality": EMBEDDING_DIMENSIONS,
        }
        if title and task_type == DOCUMENT_TASK:
            request["title"] = title[:200]
        requests.append(request)

    try:
        response = _client.post(
            _API_URL.format(model=model),
            json={"requests": requests},
            headers={"x-goog-api-key": settings.gemini_api_key or ""},
        )
    except httpx.HTTPError as exc:
        raise EmbeddingError("Could not reach the Gemini API.") from exc
    if not response.is_success:
        logger.error(
            "Gemini embedding request failed with %s: %s",
            response.status_code,
            response.text[:300],
        )
        raise EmbeddingError("The Gemini API rejected the embedding request.")

    try:
        embeddings = response.json()["embeddings"]
        vectors = [[float(value) for value in item["values"]] for item in embeddings]
    except (ValueError, KeyError, TypeError) as exc:
        raise EmbeddingError("The Gemini API returned an unexpected response.") from exc
    if len(vectors) != len(texts) or any(
        len(vector) != EMBEDDING_DIMENSIONS for vector in vectors
    ):
        raise EmbeddingError("The Gemini API returned vectors of the wrong shape.")
    return [_normalize(vector) for vector in vectors]


def embed_texts(
    texts: list[str],
    task_type: str = DOCUMENT_TASK,
    title: str | None = None,
) -> list[list[float]]:
    """Embed texts in order. Raises EmbeddingError if any batch fails."""
    if not is_configured():
        raise EmbeddingError("GEMINI_API_KEY is not set.")
    vectors: list[list[float]] = []
    for start in range(0, len(texts), BATCH_SIZE):
        vectors.extend(_embed_batch(texts[start : start + BATCH_SIZE], task_type, title))
    return vectors


def embed_query(text: str) -> list[float]:
    return embed_texts([text], QUERY_TASK)[0]
