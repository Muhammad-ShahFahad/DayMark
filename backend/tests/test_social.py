"""Profiles, friends, blocking, reports, and shared documents, end to end
through the HTTP API with an in-memory SQLite database."""

import io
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
from app.models import (
    DocumentLike,
    Friendship,
    Report,
    SavedDocument,
    Subject,
    SubjectDocument,
    User,
)
from tests.fake_redis import FakeRedis
from tests.fake_storage import fake_storage


class SocialApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = Path(self.temp_dir.name) / "social.db"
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

        self.ali = self._user("Ali Khan", "ali@gmail.com", university="FAST")
        self.sara = self._user("Sara Ahmed", "sara@gmail.com", university="FAST")
        self.omar = self._user("Omar Farooq", "omar@gmail.com")
        self.current_id = self.ali.id

        def override_db():
            session = self.SessionLocal()
            try:
                yield session
            finally:
                session.close()

        # The request's own session must own the user, so load it there.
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

    # --- helpers ------------------------------------------------------------

    def _user(self, name, email, university=None):
        user = User(full_name=name, email=email, university=university, is_verified=True)
        self.db.add(user)
        self.db.commit()
        self.db.refresh(user)
        return user

    def as_user(self, user):
        self.current_id = user.id
        return self.client

    def username(self, user):
        self.as_user(user)
        return self.client.get("/api/social/profile").json()["username"]

    def make_friends(self, a, b):
        b_name = self.username(b)
        a_name = self.username(a)
        self.as_user(a).post("/api/social/friends/requests", json={"username": b_name})
        self.as_user(b).post(f"/api/social/friends/requests/{a_name}/accept")

    def add_document(self, owner, title, visibility="private", code="CS 301"):
        subject = Subject(user_id=owner.id, name="Databases", code=code, expected_quiz_count=0)
        self.db.add(subject)
        self.db.flush()
        document = SubjectDocument(
            subject_id=subject.id,
            owner_id=owner.id,
            title=title,
            original_filename=f"{title}.txt",
            storage_key=f"{title.replace(' ', '_')}.txt",
            file_type="txt",
            content_type="text/plain",
            file_size=5,
            processing_status="ready",
            visibility=visibility,
        )
        self.db.add(document)
        self.db.commit()
        return document.id

    def feed_titles(self, user, **params):
        response = self.as_user(user).get("/api/shared/documents", params=params)
        self.assertEqual(response.status_code, 200, response.text)
        return [item["title"] for item in response.json()["items"]]

    # --- profiles -----------------------------------------------------------

    def test_username_is_assigned_and_can_be_changed(self):
        profile = self.as_user(self.ali).get("/api/social/profile").json()
        self.assertEqual(profile["username"], "ali_khan")

        response = self.client.patch(
            "/api/social/profile",
            json={"username": "@Ali_K", "bio": "  CS student  ", "profile_visibility": "friends"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["username"], "ali_k")
        self.assertEqual(response.json()["bio"], "CS student")

    def test_username_must_be_unique_and_valid(self):
        self.username(self.sara)
        self.as_user(self.ali)
        taken = self.client.patch("/api/social/profile", json={"username": "sara_ahmed"})
        self.assertEqual(taken.status_code, 409)
        invalid = self.client.patch("/api/social/profile", json={"username": "a b"})
        self.assertEqual(invalid.status_code, 422)

    def test_profile_never_exposes_email(self):
        sara = self.username(self.sara)
        body = self.as_user(self.ali).get(f"/api/social/people/{sara}").text
        self.assertNotIn("sara@gmail.com", body)

    def test_friends_only_profile_hides_details_from_strangers(self):
        self.as_user(self.sara).patch(
            "/api/social/profile",
            json={"bio": "Secret bio", "profile_visibility": "friends"},
        )
        sara = self.username(self.sara)

        stranger_view = self.as_user(self.omar).get(f"/api/social/people/{sara}").json()
        self.assertFalse(stranger_view["full_view"])
        self.assertIsNone(stranger_view["bio"])
        self.assertEqual(
            self.client.get(f"/api/social/people/{sara}/friends").status_code, 403
        )

        self.make_friends(self.omar, self.sara)
        friend_view = self.as_user(self.omar).get(f"/api/social/people/{sara}").json()
        self.assertTrue(friend_view["full_view"])
        self.assertEqual(friend_view["bio"], "Secret bio")

    # --- friends ------------------------------------------------------------

    def test_friend_request_lifecycle(self):
        sara = self.username(self.sara)
        ali = self.username(self.ali)

        sent = self.as_user(self.ali).post("/api/social/friends/requests", json={"username": sara})
        self.assertEqual(sent.json()["relationship"], "request_sent")

        requests = self.as_user(self.sara).get("/api/social/friends/requests").json()
        self.assertEqual([p["username"] for p in requests["incoming"]], [ali])
        self.assertEqual(
            self.client.get("/api/social/friends/requests/count").json(), {"incoming": 1}
        )

        accepted = self.client.post(f"/api/social/friends/requests/{ali}/accept")
        self.assertEqual(accepted.json()["relationship"], "friends")
        self.assertEqual(
            [p["username"] for p in self.client.get("/api/social/friends").json()], [ali]
        )

        removed = self.client.delete(f"/api/social/friends/{ali}")
        self.assertEqual(removed.status_code, 204)
        self.assertEqual(self.client.get("/api/social/friends").json(), [])

    def test_requesting_someone_who_already_asked_you_accepts(self):
        ali = self.username(self.ali)
        sara = self.username(self.sara)
        self.as_user(self.ali).post("/api/social/friends/requests", json={"username": sara})
        result = self.as_user(self.sara).post(
            "/api/social/friends/requests", json={"username": ali}
        )
        self.assertEqual(result.json()["relationship"], "friends")
        self.assertEqual(self.db.scalar(select(Friendship.status)), "accepted")

    def test_decline_and_cancel_remove_the_request(self):
        ali = self.username(self.ali)
        sara = self.username(self.sara)
        self.as_user(self.ali).post("/api/social/friends/requests", json={"username": sara})
        self.assertEqual(
            self.as_user(self.sara).post(f"/api/social/friends/requests/{ali}/decline").status_code,
            204,
        )
        self.as_user(self.ali).post("/api/social/friends/requests", json={"username": sara})
        self.assertEqual(
            self.client.delete(f"/api/social/friends/requests/{sara}").status_code, 204
        )
        self.assertIsNone(self.db.scalar(select(Friendship.id)))

    def test_cannot_accept_your_own_request_or_friend_yourself(self):
        ali = self.username(self.ali)
        sara = self.username(self.sara)
        self.as_user(self.ali).post("/api/social/friends/requests", json={"username": sara})
        self.assertEqual(
            self.client.post(f"/api/social/friends/requests/{sara}/accept").status_code, 404
        )
        self.assertEqual(
            self.client.post("/api/social/friends/requests", json={"username": ali}).status_code,
            422,
        )

    def test_search_and_suggestions(self):
        self.username(self.sara)
        self.username(self.omar)
        found = self.as_user(self.ali).get("/api/social/people/search", params={"q": "sar"}).json()
        self.assertEqual([p["full_name"] for p in found], ["Sara Ahmed"])

        # Sara shares Ali's university; Omar takes the same course code.
        self.add_document(self.ali, "Mine")  # Gives Ali a CS 301 course.
        self.db.add(Subject(user_id=self.omar.id, name="DB", code="cs-301", expected_quiz_count=0))
        self.db.commit()
        suggestions = self.as_user(self.ali).get("/api/social/people/suggestions").json()
        reasons = {p["full_name"]: p["reason"] for p in suggestions}
        self.assertEqual(reasons["Sara Ahmed"], "Same university")
        self.assertEqual(reasons["Omar Farooq"], "Also takes CS 301")

    # --- blocking and reports -----------------------------------------------

    def test_blocking_removes_friendship_and_hides_the_blocker(self):
        self.make_friends(self.ali, self.sara)
        sara = self.username(self.sara)
        ali = self.username(self.ali)

        self.assertEqual(
            self.as_user(self.ali).post("/api/social/blocks", json={"username": sara}).status_code,
            204,
        )
        self.assertEqual(self.client.get("/api/social/friends").json(), [])
        self.assertEqual(
            self.client.get(f"/api/social/people/{sara}").json()["relationship"], "blocked"
        )

        # Sara can no longer find or contact Ali.
        self.as_user(self.sara)
        self.assertEqual(self.client.get(f"/api/social/people/{ali}").status_code, 404)
        self.assertEqual(
            self.client.get("/api/social/people/search", params={"q": "ali"}).json(), []
        )
        self.assertEqual(
            self.client.post("/api/social/friends/requests", json={"username": ali}).status_code,
            404,
        )

        self.as_user(self.ali).delete(f"/api/social/blocks/{sara}")
        self.assertEqual(self.as_user(self.sara).get(f"/api/social/people/{ali}").status_code, 200)

    def test_reports_are_recorded(self):
        sara = self.username(self.sara)
        document_id = self.add_document(self.sara, "Notes", "public")
        self.as_user(self.ali)
        user_report = self.client.post(
            "/api/social/reports",
            json={"target_type": "user", "target": sara, "reason": "spam"},
        )
        document_report = self.client.post(
            "/api/social/reports",
            json={"target_type": "document", "target": str(document_id), "reason": "copyright"},
        )
        self.assertEqual(user_report.status_code, 201, user_report.text)
        self.assertEqual(document_report.status_code, 201, document_report.text)
        self.assertEqual(
            sorted(self.db.scalars(select(Report.target_type)).all()), ["document", "user"]
        )

    # --- sharing ------------------------------------------------------------

    def test_document_visibility_rules(self):
        self.make_friends(self.ali, self.sara)
        self.add_document(self.sara, "Private notes", "private")
        self.add_document(self.sara, "Friends notes", "friends")
        self.add_document(self.sara, "Public notes", "public")

        self.assertEqual(
            sorted(self.feed_titles(self.ali)), ["Friends notes", "Public notes"]
        )
        self.assertEqual(self.feed_titles(self.omar), ["Public notes"])
        # "friends" scope: everything friends shared, whatever its visibility.
        self.assertEqual(
            sorted(self.feed_titles(self.ali, scope="friends")),
            ["Friends notes", "Public notes"],
        )
        self.assertEqual(
            sorted(self.feed_titles(self.sara, scope="mine")), ["Friends notes", "Public notes"]
        )

    def test_blocked_students_documents_are_hidden(self):
        self.add_document(self.sara, "Public notes", "public")
        sara = self.username(self.sara)
        self.as_user(self.ali).post("/api/social/blocks", json={"username": sara})
        self.assertEqual(self.feed_titles(self.ali), [])
        # Sara still sees her own document.
        self.assertEqual(self.feed_titles(self.sara), ["Public notes"])

    def test_file_download_requires_access(self):
        private_id = self.add_document(self.sara, "Private notes", "private")
        public_id = self.add_document(self.sara, "Public notes", "public")
        with fake_storage() as stored:
            stored.objects["Public_notes.txt"] = (b"hello", "text/plain")
            stored.objects["Private_notes.txt"] = (b"secret", "text/plain")
            self.as_user(self.ali)
            allowed = self.client.get(f"/api/shared/documents/{public_id}/file")
            denied = self.client.get(f"/api/shared/documents/{private_id}/file")
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(allowed.content, b"hello")
        self.assertEqual(denied.status_code, 404)

    def test_likes_saves_search_and_popular_sort(self):
        first = self.add_document(self.sara, "Joins explained", "public")
        self.add_document(self.sara, "Normal forms", "public", code="CS 302")

        self.as_user(self.ali)
        liked = self.client.post(f"/api/shared/documents/{first}/like").json()
        self.assertEqual(liked, {"like_count": 1, "liked_by_me": True})
        twice = self.client.post(f"/api/shared/documents/{first}/like").json()
        self.assertEqual(twice["like_count"], 1)
        self.assertEqual(len(self.db.scalars(select(DocumentLike.id)).all()), 1)
        self.client.post(f"/api/shared/documents/{first}/save")

        self.assertEqual(self.feed_titles(self.ali, sort="popular")[0], "Joins explained")
        self.assertEqual(self.feed_titles(self.ali, scope="saved"), ["Joins explained"])
        self.assertEqual(self.feed_titles(self.ali, q="normal"), ["Normal forms"])
        self.assertEqual(self.feed_titles(self.ali, course_code="cs302"), ["Normal forms"])

        own = self.as_user(self.sara).post(f"/api/shared/documents/{first}/like")
        self.assertEqual(own.status_code, 422)

    def test_making_a_document_private_hides_it_from_saved(self):
        document_id = self.add_document(self.sara, "Notes", "public")
        self.as_user(self.ali).post(f"/api/shared/documents/{document_id}/save")
        document = self.db.get(SubjectDocument, document_id)
        document.visibility = "private"
        self.db.commit()
        self.assertEqual(self.feed_titles(self.ali, scope="saved"), [])
        self.assertIsNotNone(self.db.scalar(select(SavedDocument.id)))

    def test_only_the_owner_is_told_who_a_document_is_shared_with(self):
        self.make_friends(self.ali, self.sara)
        friends_id = self.add_document(self.sara, "Friends notes", "friends")
        self.add_document(self.sara, "Public notes", "public")
        sara = self.username(self.sara)

        for viewer in (self.ali, self.omar):
            self.as_user(viewer)
            feed = self.client.get("/api/shared/documents").json()["items"]
            profile = self.client.get(f"/api/social/people/{sara}").json()["shared_documents"]
            for item in feed + profile:
                self.assertIsNone(item["visibility"], item["title"])
        single = self.as_user(self.ali).get(f"/api/shared/documents/{friends_id}").json()
        self.assertIsNone(single["visibility"])

        own = self.as_user(self.sara).get("/api/shared/documents", params={"scope": "mine"}).json()
        self.assertEqual(
            {item["title"]: item["visibility"] for item in own["items"]},
            {"Friends notes": "friends", "Public notes": "public"},
        )

    def test_owner_can_change_unshare_and_delete_from_shared(self):
        self.make_friends(self.ali, self.sara)
        document_id = self.add_document(self.sara, "Notes", "friends")

        # Nobody else may change or delete it, and it looks missing to them.
        for viewer in (self.ali, self.omar):
            self.as_user(viewer)
            self.assertEqual(
                self.client.put(f"/api/shared/documents/{document_id}/visibility",
                                json={"visibility": "private"}).status_code, 404)
            self.assertEqual(self.client.delete(f"/api/shared/documents/{document_id}").status_code, 404)
        self.assertEqual(self.feed_titles(self.ali), ["Notes"])

        self.as_user(self.sara)
        widened = self.client.put(f"/api/shared/documents/{document_id}/visibility",
                                  json={"visibility": "public"})
        self.assertEqual(widened.json(), {"visibility": "public"})
        self.assertEqual(self.feed_titles(self.omar), ["Notes"])

        self.as_user(self.sara).put(f"/api/shared/documents/{document_id}/visibility",
                                    json={"visibility": "private"})
        self.assertEqual(self.feed_titles(self.ali), [])
        self.assertEqual(self.feed_titles(self.omar), [])
        self.assertEqual(self.feed_titles(self.sara, scope="mine"), [])
        # Unsharing keeps the file in Sara's library.
        self.assertIsNotNone(self.db.get(SubjectDocument, document_id))
        bad = self.as_user(self.sara).put(f"/api/shared/documents/{document_id}/visibility",
                                          json={"visibility": "anyone"})
        self.assertEqual(bad.status_code, 422)

        self.as_user(self.sara).put(f"/api/shared/documents/{document_id}/visibility",
                                    json={"visibility": "public"})
        self.as_user(self.ali).post(f"/api/shared/documents/{document_id}/save")
        with fake_storage() as stored:
            stored.objects["Notes.txt"] = (b"hello", "text/plain")
            deleted = self.as_user(self.sara).delete(f"/api/shared/documents/{document_id}")
            self.assertEqual(deleted.status_code, 204, deleted.text)
            self.assertNotIn("Notes.txt", stored.objects)
        self.db.expire_all()
        self.assertIsNone(self.db.get(SubjectDocument, document_id))
        self.assertIsNone(self.db.scalar(select(SavedDocument.id)))
        self.assertEqual(self.feed_titles(self.ali, scope="saved"), [])

    def test_profile_lists_only_documents_the_viewer_may_see(self):
        self.add_document(self.sara, "Friends notes", "friends")
        self.add_document(self.sara, "Public notes", "public")
        sara = self.username(self.sara)
        stranger = self.as_user(self.omar).get(f"/api/social/people/{sara}").json()
        self.assertEqual([d["title"] for d in stranger["shared_documents"]], ["Public notes"])

    # --- profile pictures ---------------------------------------------------

    def _image_bytes(self, size=(600, 400), fmt="PNG", mode="RGBA"):
        from PIL import Image

        output = io.BytesIO()
        Image.new(mode, size, (200, 30, 30, 128) if mode == "RGBA" else (200, 30, 30)).save(output, format=fmt)
        return output.getvalue()

    def test_profile_picture_upload_view_and_remove(self):
        from PIL import Image

        sara = self.username(self.sara)
        uploaded = self.as_user(self.sara).put(
            "/api/social/profile/avatar",
            files={"file": ("me.png", self._image_bytes(), "image/png")},
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        url = uploaded.json()["avatar_url"]
        self.assertTrue(url.startswith(f"/api/social/people/{sara}/avatar?v="))

        # Others see it on the profile and can load it: a 256px square JPEG.
        profile = self.as_user(self.ali).get(f"/api/social/people/{sara}").json()
        self.assertEqual(profile["avatar_url"], url)
        image = self.client.get(url)
        self.assertEqual(image.status_code, 200)
        self.assertEqual(image.headers["content-type"], "image/jpeg")
        with Image.open(io.BytesIO(image.content)) as decoded:
            self.assertEqual(decoded.size, (256, 256))

        removed = self.as_user(self.sara).delete("/api/social/profile/avatar")
        self.assertIsNone(removed.json()["avatar_url"])
        self.assertEqual(self.as_user(self.ali).get(f"/api/social/people/{sara}/avatar").status_code, 404)

    def test_profile_picture_rejects_non_images(self):
        response = self.as_user(self.ali).put(
            "/api/social/profile/avatar",
            files={"file": ("me.png", b"<svg onload=alert(1)>", "image/png")},
        )
        self.assertEqual(response.status_code, 415)
        gif = self.client.put(
            "/api/social/profile/avatar",
            files={"file": ("me.gif", self._image_bytes(fmt="GIF", mode="RGB"), "image/gif")},
        )
        self.assertEqual(gif.status_code, 415)

    def test_blocker_profile_picture_is_hidden(self):
        ali = self.username(self.ali)
        sara = self.username(self.sara)
        self.as_user(self.ali).put(
            "/api/social/profile/avatar",
            files={"file": ("me.jpg", self._image_bytes(fmt="JPEG", mode="RGB"), "image/jpeg")},
        )
        self.client.post("/api/social/blocks", json={"username": sara})
        self.assertEqual(self.as_user(self.sara).get(f"/api/social/people/{ali}/avatar").status_code, 404)

    def test_account_deletion_removes_social_rows(self):
        self.make_friends(self.ali, self.sara)
        sara_document = self.add_document(self.sara, "Sara notes", "public")
        ali_document = self.add_document(self.ali, "Ali notes", "public")
        self.as_user(self.ali).post(f"/api/shared/documents/{sara_document}/like")
        self.as_user(self.sara).post(f"/api/shared/documents/{ali_document}/save")
        self.as_user(self.sara).post(
            "/api/social/blocks", json={"username": self.username(self.omar)}
        )

        with fake_storage():
            response = self.as_user(self.sara).delete("/api/auth/me")
        self.assertEqual(response.status_code, 204, response.text)

        self.db.expire_all()
        self.assertEqual(self.db.scalars(select(Friendship.id)).all(), [])
        self.assertEqual(self.db.scalars(select(DocumentLike.id)).all(), [])
        self.assertEqual(self.db.scalars(select(SavedDocument.id)).all(), [])
        self.assertEqual(self.feed_titles(self.ali), ["Ali notes"])


if __name__ == "__main__":
    unittest.main()
