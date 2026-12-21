import unittest
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.ai_chat import context as chat_context, llm, quick_chat
from app.database import Base
from app.models import ChatConversation, Deadline, Subject, SubjectAssessment, User
from app.schemas import ChatRequest


class AIChatTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        Base.metadata.create_all(bind=self.engine)
        self.db = Session(self.engine)
        self.user = User(
            full_name="Test Student",
            email="student@gmail.com",
        )
        another_user = User(
            full_name="Another Student",
            email="another@gmail.com",
        )
        self.db.add_all([self.user, another_user])
        self.db.flush()

        subject = Subject(
            user_id=self.user.id,
            name="Biology",
            expected_quiz_count=1,
        )
        another_subject = Subject(
            user_id=another_user.id,
            name="Private Economics",
            expected_quiz_count=0,
        )
        self.db.add_all([subject, another_subject])
        self.db.flush()
        self.db.add_all(
            [
                SubjectAssessment(
                    subject_id=subject.id,
                    assessment_type="quiz",
                    title="Quiz 1",
                    max_marks=10,
                    obtained_marks=8,
                ),
                SubjectAssessment(
                    subject_id=subject.id,
                    assessment_type="final",
                    title="Final",
                    max_marks=50,
                ),
                SubjectAssessment(
                    subject_id=another_subject.id,
                    assessment_type="final",
                    title="Final",
                    max_marks=100,
                    obtained_marks=100,
                ),
            ],
        )
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def add_deadlines(self):
        other = self.db.query(User).filter_by(email="another@gmail.com").one()
        today = date.today()
        rows = [
            (self.user, "Lab report", " biology ", 3, False),
            (self.user, "Old essay", None, -2, False),
            (self.user, "Finished task", "Biology", 1, True),
            (other, "Someone else's task", "Biology", 1, False),
        ]
        self.db.add_all(
            Deadline(
                owner_id=owner.id,
                title=title,
                course=course,
                due_date=today + timedelta(days=days),
                completed=completed,
            )
            for owner, title, course, days, completed in rows
        )
        self.db.commit()

    def test_context_lists_only_own_unfinished_deadlines(self):
        self.add_deadlines()

        context = chat_context.get_student_academic_context(self.db, self.user)

        self.assertEqual(context["today"], date.today().isoformat())
        upcoming = context["deadlines"]["upcoming"]
        self.assertEqual([item["title"] for item in upcoming], ["Lab report"])
        self.assertEqual(upcoming[0]["days_until_due"], 3)
        overdue = context["deadlines"]["overdue"]
        self.assertEqual([item["title"] for item in overdue], ["Old essay"])

    def test_subject_chat_only_sees_that_subjects_deadlines(self):
        self.add_deadlines()
        subject = self.db.query(Subject).filter_by(name="Biology").one()

        context, _ = chat_context.get_subject_context(
            self.db,
            ChatConversation(subject_id=subject.id),
            self.user,
        )

        self.assertEqual(
            [item["title"] for item in context["deadlines"]["upcoming"]],
            ["Lab report"],
        )
        self.assertEqual(context["deadlines"]["overdue"], [])

    def test_chat_requires_server_api_key(self):
        request = ChatRequest(messages=[{"role": "user", "content": "Help me plan."}])

        with patch.object(llm.settings, "groq_api_key", None):
            with self.assertRaises(HTTPException) as error:
                quick_chat.chat(request, self.db, self.user)

        self.assertEqual(error.exception.status_code, 503)

    def test_chat_uses_langchain_groq_and_returns_reply(self):
        request = ChatRequest(messages=[{"role": "user", "content": "Help me plan."}])
        model = Mock()
        model.invoke.return_value = SimpleNamespace(
            content="Start with one small task.",
        )

        with (
            patch.object(llm.settings, "groq_api_key", "test-key"),
            patch.object(llm, "ChatGroq", return_value=model) as chat_groq,
        ):
            result = quick_chat.chat(request, self.db, self.user)

        chat_groq.assert_called_once_with(
            model=llm.settings.groq_model,
            api_key="test-key",
            timeout=30,
            max_retries=2,
            max_tokens=400,
        )
        messages = model.invoke.call_args.args[0]
        self.assertEqual(messages[0].content, llm.SYSTEM_PROMPT)
        context = messages[1].content.split("\n", maxsplit=1)[1]
        self.assertIn('"name": "Biology"', context)
        self.assertIn('"overall_average_percentage": 80.0', context)
        self.assertIn('"earned_marks": 8.0', context)
        self.assertNotIn("Private Economics", context)
        self.assertEqual(messages[2].content, "Help me plan.")
        self.assertEqual(messages[2].type, "human")
        self.assertEqual(result.reply, "Start with one small task.")


if __name__ == "__main__":
    unittest.main()
