import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import cache, subjects
from app.database import Base
from app.models import Subject, SubjectAssessment, User
from app.schemas import AssessmentUpdate
from tests.fake_redis import FakeRedis


class AssessmentDateTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = Path(self.temp_dir.name) / "assessments.db"
        self.engine = create_engine("sqlite:///" + str(db_path).replace("\\", "/"))
        Base.metadata.create_all(bind=self.engine)
        self.db = Session(self.engine)

        redis_patch = patch.object(cache, "redis_client", FakeRedis())
        self.redis = redis_patch.start()
        self.addCleanup(redis_patch.stop)

        self.owner = User(full_name="Student", email="student@gmail.com")
        self.other = User(full_name="Other", email="other@gmail.com")
        self.db.add_all([self.owner, self.other])
        self.db.flush()
        self.subject = Subject(
            user_id=self.owner.id,
            name="Database Systems",
            expected_quiz_count=1,
        )
        self.db.add(self.subject)
        self.db.flush()
        self.quiz = SubjectAssessment(
            subject_id=self.subject.id,
            assessment_type="quiz",
            title="Quiz 1",
            max_marks=10,
            obtained_marks=7,
        )
        self.db.add(self.quiz)
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()
        self.temp_dir.cleanup()

    def update(self, payload, user=None):
        return subjects.update_assessment(
            self.subject.id,
            self.quiz.id,
            AssessmentUpdate.model_validate(payload),
            self.db,
            user or self.owner,
        )

    def test_setting_a_date_keeps_the_marks(self):
        result = self.update({"scheduled_date": "2027-01-15"})

        self.assertEqual(result.scheduled_date, date(2027, 1, 15))
        self.assertEqual(result.obtained_marks, 7)

    def test_saving_marks_keeps_the_date(self):
        self.update({"scheduled_date": "2027-01-15"})
        result = self.update({"obtained_marks": 9})

        self.assertEqual(result.obtained_marks, 9)
        self.assertEqual(result.scheduled_date, date(2027, 1, 15))

    def test_null_clears_the_date(self):
        self.update({"scheduled_date": "2027-01-15"})
        result = self.update({"scheduled_date": None})

        self.assertIsNone(result.scheduled_date)
        self.assertEqual(result.obtained_marks, 7)

    def test_date_appears_in_course_list_after_cache_is_cleared(self):
        before = subjects.list_subjects(db=self.db, current_user=self.owner)
        self.assertIsNone(before[0].assessments[0].scheduled_date)

        self.update({"scheduled_date": "2027-01-15"})
        after = subjects.list_subjects(db=self.db, current_user=self.owner)

        self.assertEqual(after[0].assessments[0].scheduled_date, date(2027, 1, 15))

    def test_other_students_cannot_set_the_date(self):
        with self.assertRaises(HTTPException) as raised:
            self.update({"scheduled_date": "2027-01-15"}, user=self.other)

        self.assertEqual(raised.exception.status_code, 404)
        self.db.refresh(self.quiz)
        self.assertIsNone(self.quiz.scheduled_date)

    def test_empty_update_is_rejected(self):
        with self.assertRaises(ValidationError):
            AssessmentUpdate.model_validate({})

    def test_marks_above_maximum_are_still_rejected(self):
        with self.assertRaises(HTTPException) as raised:
            self.update({"obtained_marks": 11})

        self.assertEqual(raised.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()
