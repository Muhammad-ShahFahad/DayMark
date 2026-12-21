import io
import math
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session
from starlette.datastructures import UploadFile

from app import embeddings
from app.ai_chat import conversations, llm, retrieval
from app.library import documents as library_documents
from app.database import Base
from app.embeddings import EMBEDDING_DIMENSIONS
from app.models import (
    ChatConversation,
    Subject,
    SubjectDocument,
    SubjectDocumentChunk,
    User,
)
from app.schemas import PersistentChatRequest
from tests.fake_storage import fake_storage


def axis_vector(axis: int) -> list[float]:
    vector = [0.0] * EMBEDDING_DIMENSIONS
    vector[axis] = 1.0
    return vector


def fake_embed_texts(texts, task_type=embeddings.DOCUMENT_TASK, title=None):
    """Embeds by topic, not by shared words: database text lands on axis 0,
    machine-learning text on axis 1, anything else on axis 2."""
    vectors = []
    for value in texts:
        lowered = value.lower()
        if any(word in lowered for word in ("normaliz", "duplicate", "redundan")):
            vectors.append(axis_vector(0))
        elif any(word in lowered for word in ("neural", "gradient", "learning")):
            vectors.append(axis_vector(1))
        else:
            vectors.append(axis_vector(2))
    return vectors


def gemini_response(count: int, dimensions: int = EMBEDDING_DIMENSIONS):
    return httpx.Response(
        200,
        json={"embeddings": [{"values": [3.0, 4.0] + [0.0] * (dimensions - 2)}] * count},
    )


class GeminiClientTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(embeddings.settings, "gemini_api_key", "test-key")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_batches_requests_and_normalizes_vectors(self):
        texts = [f"chunk {index}" for index in range(150)]
        post = Mock(side_effect=lambda url, json, headers: gemini_response(len(json["requests"])))
        with patch.object(embeddings._client, "post", post):
            vectors = embeddings.embed_texts(texts, embeddings.DOCUMENT_TASK, "Lecture 1")

        self.assertEqual(len(vectors), 150)
        self.assertEqual(post.call_count, 2)
        first_call = post.call_args_list[0]
        self.assertIn("gemini-embedding-001:batchEmbedContents", first_call.args[0])
        self.assertEqual(first_call.kwargs["headers"], {"x-goog-api-key": "test-key"})
        request = first_call.kwargs["json"]["requests"][0]
        self.assertEqual(request["taskType"], "RETRIEVAL_DOCUMENT")
        self.assertEqual(request["outputDimensionality"], EMBEDDING_DIMENSIONS)
        self.assertEqual(request["title"], "Lecture 1")
        self.assertEqual(len(post.call_args_list[1].kwargs["json"]["requests"]), 50)
        # [3, 4, 0, ...] has length 5, so it normalizes to [0.6, 0.8, 0, ...].
        self.assertAlmostEqual(vectors[0][0], 0.6)
        self.assertAlmostEqual(vectors[0][1], 0.8)
        self.assertAlmostEqual(math.sqrt(sum(v * v for v in vectors[0])), 1.0)

    def test_query_uses_query_task_without_title(self):
        post = Mock(return_value=gemini_response(1))
        with patch.object(embeddings._client, "post", post):
            embeddings.embed_query("What is normalization?")

        request = post.call_args.kwargs["json"]["requests"][0]
        self.assertEqual(request["taskType"], "RETRIEVAL_QUERY")
        self.assertNotIn("title", request)

    def test_api_errors_and_bad_shapes_raise_embedding_error(self):
        responses = [
            httpx.Response(429, json={"error": "quota"}),
            gemini_response(1, dimensions=10),
            httpx.Response(200, json={"unexpected": True}),
        ]
        for response in responses:
            with patch.object(embeddings._client, "post", Mock(return_value=response)):
                with self.assertRaises(embeddings.EmbeddingError):
                    embeddings.embed_texts(["text"])

        failing = Mock(side_effect=httpx.ConnectError("offline"))
        with patch.object(embeddings._client, "post", failing):
            with self.assertRaises(embeddings.EmbeddingError):
                embeddings.embed_texts(["text"])

    def test_missing_key_raises_embedding_error(self):
        with patch.object(embeddings.settings, "gemini_api_key", None):
            with self.assertRaises(embeddings.EmbeddingError):
                embeddings.embed_texts(["text"])


class RetrievalFixture:
    """A student with one subject holding two documents, on any database."""

    def create_fixture(self, db: Session):
        self.owner = User(full_name="Student", email="student@gmail.com")
        db.add(self.owner)
        db.flush()
        self.subject = Subject(user_id=self.owner.id, name="Databases", expected_quiz_count=0)
        db.add(self.subject)
        db.flush()
        self.conversation = ChatConversation(
            student_id=self.owner.id,
            subject_id=self.subject.id,
            title="New chat",
        )
        db.add(self.conversation)
        db.flush()

    def add_document(self, db: Session, title: str, chunks: list[str]) -> SubjectDocument:
        document = SubjectDocument(
            subject_id=self.subject.id,
            owner_id=self.owner.id,
            title=title,
            original_filename=f"{title}.txt",
            storage_key=f"{title.replace(' ', '-').lower()}.txt",
            file_type="txt",
            content_type="text/plain",
            file_size=100,
            processing_status="ready",
            extracted_text=" ".join(chunks),
        )
        db.add(document)
        db.flush()
        db.add_all(
            SubjectDocumentChunk(
                document_id=document.id,
                subject_id=self.subject.id,
                owner_id=self.owner.id,
                chunk_index=index,
                content=content,
            )
            for index, content in enumerate(chunks)
        )
        db.commit()
        return document


class SqliteRetrievalTests(RetrievalFixture, unittest.TestCase):
    def setUp(self):
        gemini_patch = patch.object(embeddings.settings, "gemini_api_key", None)
        gemini_patch.start()
        self.addCleanup(gemini_patch.stop)
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = Path(self.temp_dir.name) / "retrieval.db"
        self.engine = create_engine("sqlite:///" + str(db_path).replace("\\", "/"))
        Base.metadata.create_all(bind=self.engine)
        self.db = Session(self.engine)
        self.create_fixture(self.db)

    def tearDown(self):
        self.db.close()
        self.engine.dispose()
        self.temp_dir.cleanup()

    def upload(self, content: bytes):
        return library_documents.upload_documents(
            self.subject.id,
            [UploadFile(filename="Lecture.txt", file=io.BytesIO(content))],
            "lecture_notes",
            None,
            self.db,
            self.owner,
        )

    def test_upload_stores_an_embedding_for_each_chunk(self):
        with (
            fake_storage(),
            patch.object(embeddings.settings, "gemini_api_key", "test-key"),
            patch.object(embeddings, "embed_texts", side_effect=fake_embed_texts) as embed,
        ):
            documents = self.upload(b"Normalization removes duplicate data.")

        self.assertEqual(embed.call_args.args[2], "Lecture")
        chunk = self.db.scalars(
            select(SubjectDocumentChunk).where(
                SubjectDocumentChunk.document_id == documents[0].id
            )
        ).one()
        self.assertEqual(list(chunk.embedding), axis_vector(0))

    def test_upload_succeeds_without_embeddings_when_gemini_fails(self):
        with (
            fake_storage(),
            patch.object(embeddings.settings, "gemini_api_key", "test-key"),
            patch.object(
                embeddings,
                "embed_texts",
                side_effect=embeddings.EmbeddingError("quota"),
            ),
        ):
            documents = self.upload(b"Normalization removes duplicate data.")

        self.assertEqual(documents[0].processing_status, "ready")
        chunk = self.db.scalars(select(SubjectDocumentChunk)).one()
        self.assertIsNone(chunk.embedding)

    def test_question_without_embeddings_uses_keyword_search(self):
        self.add_document(
            self.db,
            "Normalization",
            ["Normalization removes duplicate data.", "Keys identify each row."],
        )
        context, sources = retrieval.get_document_context(
            self.db,
            self.conversation,
            self.owner,
            PersistentChatRequest(content="Explain keys"),
        )
        self.assertIn("Keys identify each row.", context)
        self.assertNotIn("Normalization removes", context)
        self.assertEqual(sources, ["Normalization"])

    def test_study_material_actions_cover_every_document(self):
        self.add_document(
            self.db,
            "Week 1",
            [f"Week one topic {index}" for index in range(10)],
        )
        self.add_document(
            self.db,
            "Week 2",
            [f"Week two topic {index}" for index in range(10)],
        )
        context, sources = retrieval.get_document_context(
            self.db,
            self.conversation,
            self.owner,
            PersistentChatRequest(content="Week one topic 3", action="exam_plan"),
        )
        self.assertIn("Week one topic 3", context)
        self.assertEqual(set(sources), {"Week 1", "Week 2"})
        self.assertLessEqual(
            context.count("[Source:"),
            retrieval.COVERAGE_RELEVANT_LIMIT + retrieval.COVERAGE_SPREAD_LIMIT,
        )

    def test_selected_document_is_sent_whole_only_when_short(self):
        short = self.add_document(self.db, "Short", ["Brief note on keys."])
        context, _ = retrieval.get_document_context(
            self.db,
            self.conversation,
            self.owner,
            PersistentChatRequest(content="Summarize", action="summarize", document_id=short.id),
        )
        self.assertEqual(context, "[Source: Short]\nBrief note on keys.")

        long_chunks = [f"chapter{index} " + "x" * 1100 for index in range(20)]
        long = self.add_document(self.db, "Long", long_chunks)
        context, sources = retrieval.get_document_context(
            self.db,
            self.conversation,
            self.owner,
            PersistentChatRequest(content="Explain chapter7", document_id=long.id),
        )
        self.assertIn("chapter7 ", context)
        self.assertLess(len(context), retrieval.FULL_DOCUMENT_CHAR_LIMIT)
        self.assertEqual(sources, ["Long"])
        self.assertNotIn("Short", context)


@unittest.skipUnless(
    os.environ.get("TEST_PGVECTOR_URL"),
    "Set TEST_PGVECTOR_URL to a disposable Postgres database with pgvector.",
)
class PgvectorSearchTests(RetrievalFixture, unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(os.environ["TEST_PGVECTOR_URL"])
        with self.engine.begin() as connection:
            connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        Base.metadata.drop_all(bind=self.engine)
        Base.metadata.create_all(bind=self.engine)
        self.db = Session(self.engine)
        self.create_fixture(self.db)
        self.add_document(
            self.db,
            "Normalization",
            ["Normalization splits tables to remove redundancy."],
        )
        self.add_document(
            self.db,
            "Machine learning",
            ["Neural networks are trained with gradient descent."],
        )
        patcher = patch.object(embeddings.settings, "gemini_api_key", "test-key")
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.db.close()
        Base.metadata.drop_all(bind=self.engine)
        self.engine.dispose()

    def test_backfills_embeddings_and_ranks_by_meaning(self):
        request = PersistentChatRequest(content="How do I get rid of duplicate rows?")
        with patch.object(embeddings, "embed_texts", side_effect=fake_embed_texts):
            ids = retrieval.semantic_chunk_ids(
                self.db,
                [
                    SubjectDocumentChunk.owner_id == self.owner.id,
                    SubjectDocumentChunk.subject_id == self.subject.id,
                ],
                request.content,
                limit=1,
            )

        self.assertEqual(
            self.db.scalar(
                select(SubjectDocumentChunk.content).where(SubjectDocumentChunk.id == ids[0])
            ),
            "Normalization splits tables to remove redundancy.",
        )
        missing = self.db.scalars(
            select(SubjectDocumentChunk).where(SubjectDocumentChunk.embedding.is_(None))
        ).all()
        self.assertEqual(missing, [])

    def test_chat_prompt_uses_semantic_match(self):
        model = Mock()
        model.invoke.return_value = SimpleNamespace(content="Use normalization.")
        with (
            patch.object(embeddings, "embed_texts", side_effect=fake_embed_texts),
            patch.object(llm.settings, "groq_api_key", "test-key"),
            patch.object(llm, "ChatGroq", return_value=model),
            patch.object(retrieval, "SEARCH_CHUNK_LIMIT", 1),
        ):
            turn = conversations.send_persistent_message(
                self.conversation.id,
                PersistentChatRequest(content="How do I get rid of duplicate rows?"),
                self.db,
                self.owner,
            )

        prompt = model.invoke.call_args.args[0][0].content
        self.assertIn("remove redundancy", prompt)
        self.assertNotIn("gradient descent", prompt)
        self.assertEqual(turn.assistant_message.metadata_json["sources"], ["Normalization"])

    def test_falls_back_to_keywords_when_gemini_is_down(self):
        with patch.object(
            embeddings,
            "embed_texts",
            side_effect=embeddings.EmbeddingError("down"),
        ):
            context, sources = retrieval.get_document_context(
                self.db,
                self.conversation,
                self.owner,
                PersistentChatRequest(content="Explain gradient descent"),
            )
        self.assertIn("gradient descent", context)
        self.assertEqual(sources[0], "Machine learning")


if __name__ == "__main__":
    unittest.main()
