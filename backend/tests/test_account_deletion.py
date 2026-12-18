import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app import auth
from app.database import Base
from tests.fake_storage import fake_storage
from app.models import (
    ChatConversation,
    ChatMessage,
    Deadline,
    EmailVerification,
    GeneratedArtifact,
    Subject,
    SubjectAssessment,
    SubjectDocument,
    SubjectDocumentChunk,
    User,
)


class AccountDeletionTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = Path(self.temp_dir.name) / "account.db"
        db_url = "sqlite:///" + str(db_path).replace("\\", "/")
        self.engine = create_engine(db_url)
        Base.metadata.create_all(bind=self.engine)
        self.db = Session(self.engine)

    def tearDown(self):
        self.db.close()
        self.engine.dispose()
        self.temp_dir.cleanup()

    def test_account_deletion_removes_owned_data(self):
        user = User(
            full_name="Test Student",
            email="student@gmail.com",
            hashed_password="hashed",
            is_verified=True,
        )
        self.db.add(user)
        self.db.flush()

        subject = Subject(user_id=user.id, name="Biology", expected_quiz_count=0)
        self.db.add(subject)
        self.db.add(
            Deadline(
                title="Lab report",
                due_date=date(2026, 12, 20),
                owner_id=user.id,
            ),
        )
        self.db.flush()
        self.db.add(
            SubjectAssessment(
                subject_id=subject.id,
                assessment_type="final",
                title="Final",
                max_marks=100,
            ),
        )
        self.db.add(
            EmailVerification(
                user_id=user.id,
                code_hash="hash",
                expires_at=datetime(2026, 12, 14),
                sent_at=datetime(2026, 12, 13),
                attempts=0,
            ),
        )
        storage_key = "biology-notes.txt"
        document = SubjectDocument(
            subject_id=subject.id,
            owner_id=user.id,
            title="Biology notes",
            original_filename="biology-notes.txt",
            storage_key=storage_key,
            file_type="txt",
            content_type="text/plain",
            file_size=12,
            processing_status="ready",
            extracted_text="private notes",
        )
        conversation = ChatConversation(
            student_id=user.id,
            subject_id=subject.id,
            title="Biology review",
        )
        self.db.add_all([document, conversation])
        self.db.flush()
        self.db.add_all(
            [
                SubjectDocumentChunk(
                    document_id=document.id,
                    subject_id=subject.id,
                    owner_id=user.id,
                    chunk_index=0,
                    content="private notes",
                ),
                ChatMessage(
                    conversation_id=conversation.id,
                    role="user",
                    content="Explain this topic.",
                ),
                GeneratedArtifact(
                    conversation_id=conversation.id,
                    student_id=user.id,
                    artifact_type="revision_notes",
                    title="Revision notes",
                    content="private notes",
                ),
            ],
        )
        self.db.commit()

        with patch.object(auth, "invalidate_user_cache"), fake_storage() as stored:
            stored.upload_object(storage_key, b"private notes", "text/plain")
            response = auth.delete_my_account(self.db, user)

        self.assertEqual(response.status_code, 204)
        self.assertIsNone(self.db.get(User, user.id))
        self.assertEqual(self.db.scalars(select(Deadline)).all(), [])
        self.assertEqual(self.db.scalars(select(Subject)).all(), [])
        self.assertEqual(self.db.scalars(select(SubjectAssessment)).all(), [])
        self.assertEqual(self.db.scalars(select(EmailVerification)).all(), [])
        self.assertEqual(self.db.scalars(select(SubjectDocument)).all(), [])
        self.assertEqual(self.db.scalars(select(SubjectDocumentChunk)).all(), [])
        self.assertEqual(self.db.scalars(select(ChatConversation)).all(), [])
        self.assertEqual(self.db.scalars(select(ChatMessage)).all(), [])
        self.assertEqual(self.db.scalars(select(GeneratedArtifact)).all(), [])
        self.assertNotIn(storage_key, stored.objects)


if __name__ == "__main__":
    unittest.main()
