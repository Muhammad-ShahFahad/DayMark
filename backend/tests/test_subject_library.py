import io
from datetime import datetime, timezone
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from starlette.datastructures import UploadFile

from app import cache, embeddings
from app.ai_chat import artifacts, conversations, llm
from app.library import access, documents as library_documents, summaries
from app.database import Base
from tests.fake_storage import fake_storage
from tests.fake_redis import FakeRedis
from app.models import (
    ChatConversation,
    ChatMessage,
    GeneratedArtifact,
    Subject,
    SubjectDocument,
    SubjectDocumentChunk,
    User,
)
from app.schemas import ChatConversationCreate, PersistentChatRequest, SubjectDocumentUpdate


class SubjectLibraryTests(unittest.TestCase):
    def setUp(self):
        # Never call the real Gemini API, even if a key is set in .env.
        gemini_patch = patch.object(embeddings.settings, "gemini_api_key", None)
        gemini_patch.start()
        self.addCleanup(gemini_patch.stop)
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = Path(self.temp_dir.name) / "library.db"
        self.engine = create_engine("sqlite:///" + str(db_path).replace("\\", "/"))
        Base.metadata.create_all(bind=self.engine)
        self.db = Session(self.engine)
        self.owner = User(full_name="Student", email="student@gmail.com")
        self.other = User(full_name="Other", email="other@gmail.com")
        self.db.add_all([self.owner, self.other])
        self.db.flush()
        self.subject = Subject(
            user_id=self.owner.id,
            name="Database Systems",
            code="CS 301",
            description="Relational data and SQL.",
            expected_quiz_count=0,
        )
        self.other_subject = Subject(
            user_id=self.owner.id,
            name="Artificial Intelligence",
            expected_quiz_count=0,
        )
        self.private_subject = Subject(
            user_id=self.other.id,
            name="Private Economics",
            expected_quiz_count=0,
        )
        self.db.add_all([self.subject, self.other_subject, self.private_subject])
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()
        self.temp_dir.cleanup()

    def test_library_summary_is_scoped_to_authenticated_student(self):
        document = SubjectDocument(
            subject_id=self.subject.id,
            owner_id=self.owner.id,
            title="Normalization notes",
            original_filename="normalization.txt",
            storage_key="normalization.txt",
            file_type="txt",
            content_type="text/plain",
            file_size=20,
            category="lecture_notes",
            processing_status="ready",
            extracted_text="First, second, and third normal form.",
        )
        self.db.add(document)
        self.db.commit()

        result = summaries.list_library(db=self.db, current_user=self.owner)
        by_id = {subject.id: subject for subject in result}

        self.assertEqual(by_id[self.subject.id].document_count, 1)
        self.assertEqual(by_id[self.subject.id].note_count, 1)
        self.assertEqual(by_id[self.subject.id].recent_material, "Normalization notes")
        self.assertNotIn(self.private_subject.id, by_id)
        other_subjects = summaries.list_library(db=self.db, current_user=self.other)
        self.assertEqual([subject.id for subject in other_subjects], [self.private_subject.id])

    def test_library_summary_is_cached_until_a_write_clears_it(self):
        with patch.object(cache, "redis_client", FakeRedis()) as redis:
            first = summaries.list_library(db=self.db, current_user=self.owner)
            self.assertIn(cache.user_cache_key("library", self.owner.id), redis.values)

            # A change made behind the API is not seen: the summary is cached.
            self.db.add(
                SubjectDocument(
                    subject_id=self.subject.id,
                    owner_id=self.owner.id,
                    title="Hidden",
                    original_filename="hidden.txt",
                    storage_key="hidden.txt",
                    file_type="txt",
                    content_type="text/plain",
                    file_size=5,
                    processing_status="ready",
                    uploaded_at=datetime(2020, 1, 1, tzinfo=timezone.utc),
                )
            )
            self.db.commit()
            cached = summaries.list_library(db=self.db, current_user=self.owner)
            self.assertEqual(
                [item.model_dump() for item in cached],
                [item.model_dump() for item in first],
            )

            # Uploading through the API clears the entry, so both documents show.
            with fake_storage():
                library_documents.upload_documents(
                    self.subject.id,
                    [UploadFile(filename="Week 2.txt", file=io.BytesIO(b"Joins."))],
                    "lecture_notes",
                    None,
                    self.db,
                    self.owner,
                )
            self.assertNotIn(cache.user_cache_key("library", self.owner.id), redis.values)
            summary = summaries.get_subject_library(self.subject.id, self.db, self.owner)
            self.assertEqual(summary.document_count, 2)
            self.assertEqual(summary.recent_material, "Week 2")

    def test_upload_extracts_text_and_delete_removes_file(self):
        with fake_storage() as stored:
            documents = (
                library_documents.upload_documents(
                    self.subject.id,
                    [
                        UploadFile(
                            filename="Lecture 1.txt",
                            file=io.BytesIO(b"Normalization and relational keys."),
                        ),
                        UploadFile(
                            filename="Lecture 2.txt",
                            file=io.BytesIO(b"Indexes improve query performance."),
                        ),
                    ],
                    "lecture_notes",
                    "Week 1",
                    self.db,
                    self.owner,
                )
            )

            self.assertEqual(len(documents), 2)
            self.assertEqual(documents[0].processing_status, "ready")
            self.assertEqual(documents[0].title, "Lecture 1")
            self.assertEqual(documents[0].folder, "Week 1")
            self.assertEqual(
                self.db.scalars(
                    select(SubjectDocumentChunk).where(
                        SubjectDocumentChunk.document_id == documents[0].id
                    )
                ).one().content,
                "Normalization and relational keys.",
            )

            storage_key = documents[0].storage_key
            self.assertEqual(
                stored.objects[storage_key],
                (b"Normalization and relational keys.", "text/plain; charset=utf-8"),
            )
            response = library_documents.get_document_file(
                self.subject.id, documents[0].id, False, self.db, self.owner
            )
            self.assertEqual(response.body, b"Normalization and relational keys.")
            result = library_documents.update_document(
                self.subject.id,
                documents[0].id,
                SubjectDocumentUpdate(is_archived=True),
                self.db,
                self.owner,
            )
            self.assertTrue(result.is_archived)

            library_documents.delete_document(
                self.subject.id,
                documents[0].id,
                self.db,
                self.owner,
            )
            self.assertNotIn(storage_key, stored.objects)

    def test_other_students_cannot_read_or_change_subject_documents(self):
        document = SubjectDocument(
            subject_id=self.subject.id,
            owner_id=self.owner.id,
            title="Private notes",
            original_filename="notes.txt",
            storage_key="private.txt",
            file_type="txt",
            content_type="text/plain",
            file_size=5,
            processing_status="ready",
            extracted_text="notes",
        )
        self.db.add(document)
        self.db.commit()

        with self.assertRaises(HTTPException) as error:
            access.get_owned_subject(self.db, self.subject.id, self.other.id)
        self.assertEqual(error.exception.status_code, 404)

        with self.assertRaises(HTTPException) as error:
            access.get_owned_document(
                self.db,
                self.subject.id,
                document.id,
                self.other.id,
            )
        self.assertEqual(error.exception.status_code, 404)

    def test_conversation_search_matches_saved_message_content(self):
        matching = ChatConversation(
            student_id=self.owner.id,
            subject_id=self.subject.id,
            title="Class discussion",
        )
        unrelated = ChatConversation(
            student_id=self.owner.id,
            subject_id=self.subject.id,
            title="Another discussion",
        )
        private = ChatConversation(
            student_id=self.other.id,
            subject_id=self.private_subject.id,
            title="Private discussion",
        )
        self.db.add_all([matching, unrelated, private])
        self.db.flush()
        self.db.add_all(
            [
                ChatMessage(
                    conversation_id=matching.id,
                    role="user",
                    content="Explain canonical keys.",
                ),
                ChatMessage(
                    conversation_id=unrelated.id,
                    role="assistant",
                    content="Review normalization.",
                ),
                ChatMessage(
                    conversation_id=private.id,
                    role="user",
                    content="Explain canonical keys.",
                ),
            ]
        )
        self.db.commit()

        results = conversations.list_conversations(
            subject_id=None,
            scope="all",
            search="canonical keys",
            limit=100,
            db=self.db,
            current_user=self.owner,
        )

        self.assertEqual([item.id for item in results], [matching.id])

    def test_subject_chat_persists_turns_and_uses_only_its_subject_documents(self):
        conversation = conversations.create_conversation(
            ChatConversationCreate(subject_id=self.subject.id),
            self.db,
            self.owner,
        )
        own_document = SubjectDocument(
            subject_id=self.subject.id,
            owner_id=self.owner.id,
            title="Database normalization",
            original_filename="normalization.txt",
            storage_key="database.txt",
            file_type="txt",
            content_type="text/plain",
            file_size=40,
            processing_status="ready",
            extracted_text="",
        )
        unrelated_document = SubjectDocument(
            subject_id=self.other_subject.id,
            owner_id=self.owner.id,
            title="Neural networks",
            original_filename="neural.txt",
            storage_key="neural.txt",
            file_type="txt",
            content_type="text/plain",
            file_size=30,
            processing_status="ready",
            extracted_text="",
        )
        self.db.add_all([own_document, unrelated_document])
        self.db.flush()
        self.db.add_all(
            [
                SubjectDocumentChunk(
                    document_id=own_document.id,
                    subject_id=self.subject.id,
                    owner_id=self.owner.id,
                    chunk_index=0,
                    content="Normalization reduces duplicate data in relational databases.",
                ),
                SubjectDocumentChunk(
                    document_id=unrelated_document.id,
                    subject_id=self.other_subject.id,
                    owner_id=self.owner.id,
                    chunk_index=0,
                    content="Neural networks learn patterns from training data.",
                ),
            ]
        )
        self.db.commit()

        model = Mock()
        model.invoke.return_value = SimpleNamespace(
            content="Normalization reduces duplication. [Source: Database normalization]",
        )
        request = PersistentChatRequest(
            content="Explain normalization",
            action="explain",
        )
        with (
            patch.object(llm.settings, "groq_api_key", "test-key"),
            patch.object(llm, "ChatGroq", return_value=model),
        ):
            turn = conversations.send_persistent_message(
                conversation.id,
                request,
                self.db,
                self.owner,
            )

        prompt = model.invoke.call_args.args[0][0].content
        self.assertIn("Database normalization", prompt)
        self.assertNotIn("Neural networks", prompt)
        self.assertIsNotNone(turn.artifact)
        self.assertEqual(turn.user_message.content, request.content)
        self.assertEqual(turn.assistant_message.content, model.invoke.return_value.content)

        saved_messages = conversations.get_conversation_messages(
            conversation.id,
            self.db,
            self.owner,
        )
        self.assertEqual([message.role for message in saved_messages], ["user", "assistant"])
        self.assertEqual(
            self.db.scalars(select(GeneratedArtifact)).one().student_id,
            self.owner.id,
        )

        with self.assertRaises(HTTPException) as error:
            conversations.get_owned_conversation(self.db, conversation.id, self.other.id)
        self.assertEqual(error.exception.status_code, 404)

    def test_conversation_creation_rejects_another_students_subject(self):
        with self.assertRaises(HTTPException) as error:
            conversations.create_conversation(
                ChatConversationCreate(subject_id=self.private_subject.id),
                self.db,
                self.owner,
            )
        self.assertEqual(error.exception.status_code, 404)

    def test_generated_artifact_download_is_a_pdf(self):
        conversation = conversations.create_conversation(
            ChatConversationCreate(subject_id=self.subject.id),
            self.db,
            self.owner,
        )
        artifact = GeneratedArtifact(
            conversation_id=conversation.id,
            student_id=self.owner.id,
            artifact_type="revision_notes",
            title="Revision Notes",
            content="Normalization\nKey concepts",
        )
        self.db.add(artifact)
        self.db.commit()
        self.db.refresh(artifact)

        response = artifacts.download_generated_artifact(
            artifact.id,
            self.db,
            self.owner,
        )

        self.assertEqual(response.media_type, "application/pdf")
        self.assertTrue(response.body.startswith(b"%PDF"))
        self.assertIn(".pdf", response.headers["content-disposition"])

    def test_artifact_title_markup_is_escaped_in_pdf(self):
        conversation = conversations.create_conversation(
            ChatConversationCreate(subject_id=self.subject.id),
            self.db,
            self.owner,
        )
        artifact = GeneratedArtifact(
            conversation_id=conversation.id,
            student_id=self.owner.id,
            artifact_type="revision_notes",
            # ReportLab would fetch this URL if the title were parsed as markup.
            title='Notes <img src="http://169.254.169.254/latest" width="9"/> <b>x',
            content="Body",
        )
        self.db.add(artifact)
        self.db.commit()
        self.db.refresh(artifact)

        with patch("urllib.request.urlopen") as urlopen:
            response = artifacts.download_generated_artifact(
                artifact.id,
                self.db,
                self.owner,
            )

        urlopen.assert_not_called()
        self.assertTrue(response.body.startswith(b"%PDF"))


if __name__ == "__main__":
    unittest.main()
