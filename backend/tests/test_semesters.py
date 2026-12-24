"""Semesters: creating courses in one, completing it, Past Semesters, and
sharing a whole semester's or course's materials."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app import cache
from app.database import Base, get_db
from app.dependencies import get_current_user
from app.main import app
from app.models import Semester, Subject, SubjectDocument, User
from tests.fake_redis import FakeRedis


class SemesterApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = Path(self.temp_dir.name) / "semesters.db"
        self.engine = create_engine(
            "sqlite:///" + str(db_path).replace("\\", "/"),
            connect_args={"check_same_thread": False},
        )
        Base.metadata.create_all(bind=self.engine)
        self.SessionLocal = sessionmaker(bind=self.engine)
        self.db = self.SessionLocal()

        redis_patch = patch.object(cache, "redis_client", FakeRedis())
        redis_patch.start()
        self.addCleanup(redis_patch.stop)

        self.student = User(full_name="Ali Khan", email="ali@gmail.com", is_verified=True)
        self.other = User(full_name="Sara Ahmed", email="sara@gmail.com", is_verified=True)
        self.db.add_all([self.student, self.other])
        self.db.commit()
        self.current_id = self.student.id

        def override_db():
            session = self.SessionLocal()
            try:
                yield session
            finally:
                session.close()

        def override_user(db: Session = Depends(get_db)):
            return db.get(User, self.current_id)

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_current_user] = override_user
        self.addCleanup(app.dependency_overrides.clear)
        self.client = TestClient(app)

    def tearDown(self):
        self.db.close()
        self.engine.dispose()
        self.temp_dir.cleanup()

    def create_course(self, name, semester, code=None):
        response = self.client.post(
            "/api/subjects",
            json={
                "name": name,
                "code": code,
                "semester": semester,
                "quizzes": [{"max_marks": 10}],
                "midterm_max_marks": 30,
                "final_max_marks": 50,
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def add_document(self, subject_id, title):
        document = SubjectDocument(
            subject_id=subject_id,
            owner_id=self.student.id,
            title=title,
            original_filename=f"{title}.txt",
            storage_key=f"{title}.txt",
            file_type="txt",
            content_type="text/plain",
            file_size=5,
            processing_status="ready",
        )
        self.db.add(document)
        self.db.commit()
        return document.id

    def complete(self, semester_id, completed=True):
        response = self.client.patch(
            f"/api/semesters/{semester_id}", json={"is_completed": completed}
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def names(self, path):
        return [item["name"] for item in self.client.get(path).json()]

    def test_course_is_created_in_a_semester_matched_case_insensitively(self):
        first = self.create_course("Databases", "Fall 2026")
        second = self.create_course("Calculus", "  fall   2026 ")
        self.assertEqual(first["semester_name"], "Fall 2026")
        self.assertEqual(second["semester_id"], first["semester_id"])

        semesters = self.client.get("/api/semesters").json()
        self.assertEqual([(s["name"], s["course_count"]) for s in semesters], [("Fall 2026", 2)])

    def test_semester_is_required(self):
        response = self.client.post(
            "/api/subjects",
            json={"name": "Databases", "midterm_max_marks": 30, "final_max_marks": 50},
        )
        self.assertEqual(response.status_code, 422)

    def test_completing_a_semester_moves_its_courses_to_past(self):
        old = self.create_course("Databases", "Fall 2025", code="CS 301")
        self.create_course("Compilers", "Spring 2026")
        self.add_document(old["id"], "ER notes")

        completed = self.complete(old["semester_id"])
        self.assertTrue(completed["is_completed"])
        self.assertIsNotNone(completed["completed_at"])

        # Current pages no longer show the course...
        self.assertEqual(self.names("/api/subjects"), ["Compilers"])
        self.assertEqual(self.names("/api/library"), ["Compilers"])
        # ...but it is still reachable on request and under Past Semesters.
        self.assertEqual(
            self.names("/api/subjects?include_completed=true"), ["Compilers", "Databases"]
        )
        self.assertEqual(self.client.get(f"/api/library/{old['id']}").status_code, 200)

        past = self.client.get("/api/semesters/past").json()
        self.assertEqual([s["name"] for s in past], ["Fall 2025"])
        course = past[0]["courses"][0]
        self.assertEqual(course["name"], "Databases")
        self.assertEqual(course["document_count"], 1)
        self.assertEqual(course["shared_document_count"], 0)

    def test_performance_covers_current_courses_only(self):
        def summary():
            data = self.client.get("/api/performance/summary").json()
            return (
                [subject["subject_name"] for subject in data["subjects"]],
                data["overall_average_percentage"],
                data["graded_assessment_count"],
            )

        self.db.add(Subject(user_id=self.student.id, name="Legacy", expected_quiz_count=0))
        self.db.commit()
        old = self.create_course("Databases", "Fall 2025")
        new = self.create_course("Compilers", "Spring 2026")
        for course, marks in ((old, 10), (new, 5)):
            quiz = next(a for a in course["assessments"] if a["assessment_type"] == "quiz")
            saved = self.client.patch(
                f"/api/subjects/{course['id']}/assessments/{quiz['id']}",
                json={"obtained_marks": marks},
            )
            self.assertEqual(saved.status_code, 200, saved.text)

        # Read before completing too, so a stale cached summary would show.
        self.assertEqual(summary(), (["Compilers", "Databases", "Legacy"], 75.0, 2))
        self.complete(old["semester_id"])
        self.assertEqual(summary(), (["Compilers", "Legacy"], 50.0, 1))
        self.complete(old["semester_id"], completed=False)
        self.assertEqual(summary(), (["Compilers", "Databases", "Legacy"], 75.0, 2))

    def test_reopening_brings_courses_back(self):
        old = self.create_course("Databases", "Fall 2025")
        self.complete(old["semester_id"])
        self.complete(old["semester_id"], completed=False)
        self.assertEqual(self.names("/api/subjects"), ["Databases"])
        self.assertEqual(self.client.get("/api/semesters/past").json(), [])

    def test_cannot_add_a_course_to_a_completed_semester(self):
        old = self.create_course("Databases", "Fall 2025")
        self.complete(old["semester_id"])
        response = self.client.post(
            "/api/subjects",
            json={
                "name": "Late course",
                "semester": "fall 2025",
                "midterm_max_marks": 30,
                "final_max_marks": 50,
            },
        )
        self.assertEqual(response.status_code, 422)
        self.assertIn("completed", response.json()["detail"])

    def test_course_without_semester_can_be_assigned_one(self):
        legacy = Subject(user_id=self.student.id, name="Legacy", expected_quiz_count=0)
        self.db.add(legacy)
        self.db.commit()
        listed = self.client.get("/api/subjects").json()
        self.assertIsNone(listed[0]["semester_name"])

        moved = self.client.patch(f"/api/subjects/{legacy.id}", json={"semester": "Fall 2026"})
        self.assertEqual(moved.status_code, 200, moved.text)
        self.assertEqual(moved.json()["semester_name"], "Fall 2026")

    def test_share_whole_semester_and_single_course(self):
        first = self.create_course("Databases", "Fall 2025")
        second = self.create_course("Compilers", "Fall 2025")
        a = self.add_document(first["id"], "a")
        b = self.add_document(second["id"], "b")

        shared = self.client.put(
            f"/api/semesters/{first['semester_id']}/sharing", json={"visibility": "public"}
        )
        self.assertEqual(shared.json(), {"updated": 2})
        self.db.expire_all()
        self.assertEqual(
            {d.visibility for d in self.db.scalars(select(SubjectDocument))}, {"public"}
        )

        course = self.client.put(f"/api/subjects/{second['id']}/sharing", json={"visibility": "private"})
        self.assertEqual(course.json(), {"updated": 1})
        self.db.expire_all()
        self.assertEqual(self.db.get(SubjectDocument, a).visibility, "public")
        self.assertEqual(self.db.get(SubjectDocument, b).visibility, "private")

        # Shared past-semester material shows its semester in the shared feed.
        self.current_id = self.other.id
        feed = self.client.get("/api/shared/documents").json()["items"]
        self.assertEqual([(d["title"], d["semester_name"]) for d in feed], [("a", "Fall 2025")])

    def test_other_students_cannot_touch_my_semesters(self):
        course = self.create_course("Databases", "Fall 2025")
        self.current_id = self.other.id
        self.assertEqual(
            self.client.patch(f"/api/semesters/{course['semester_id']}", json={"is_completed": True}).status_code,
            404,
        )
        self.assertEqual(
            self.client.put(f"/api/semesters/{course['semester_id']}/sharing", json={"visibility": "public"}).status_code,
            404,
        )
        self.assertEqual(
            self.client.put(f"/api/subjects/{course['id']}/sharing", json={"visibility": "public"}).status_code,
            404,
        )

    def test_rename_conflict_and_delete_only_when_empty(self):
        first = self.create_course("Databases", "Fall 2025")
        self.create_course("Compilers", "Spring 2026")
        conflict = self.client.patch(f"/api/semesters/{first['semester_id']}", json={"name": "spring 2026"})
        self.assertEqual(conflict.status_code, 409)

        self.assertEqual(self.client.delete(f"/api/semesters/{first['semester_id']}").status_code, 409)
        self.client.delete(f"/api/subjects/{first['id']}")
        self.assertEqual(self.client.delete(f"/api/semesters/{first['semester_id']}").status_code, 204)
        self.assertIsNone(self.db.get(Semester, first["semester_id"]))


if __name__ == "__main__":
    unittest.main()
