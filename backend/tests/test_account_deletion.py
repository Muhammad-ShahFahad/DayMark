import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app import auth
from app.database import Base
from app.models import Deadline, EmailVerification, Subject, SubjectAssessment, User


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
        self.db.commit()

        with patch.object(auth, "invalidate_user_cache"):
            response = auth.delete_my_account(self.db, user)

        self.assertEqual(response.status_code, 204)
        self.assertIsNone(self.db.get(User, user.id))
        self.assertEqual(self.db.scalars(select(Deadline)).all(), [])
        self.assertEqual(self.db.scalars(select(Subject)).all(), [])
        self.assertEqual(self.db.scalars(select(SubjectAssessment)).all(), [])
        self.assertEqual(self.db.scalars(select(EmailVerification)).all(), [])


if __name__ == "__main__":
    unittest.main()
