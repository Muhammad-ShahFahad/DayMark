"""The login token travels only in an HttpOnly cookie: logging in sets it,
the API reads it, changes need the app's own Origin, and logging out clears it."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import cache
from app.config import settings
from app.database import Base, get_db
from app.main import app
from app.models import User
from app.security import create_access_token, hash_password
from tests.fake_redis import FakeRedis

PASSWORD = "ExamplePass123"


class SessionCookieTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = Path(self.temp_dir.name) / "session.db"
        self.engine = create_engine(
            "sqlite:///" + str(db_path).replace("\\", "/"),
            connect_args={"check_same_thread": False},
        )
        Base.metadata.create_all(bind=self.engine)
        SessionLocal = sessionmaker(bind=self.engine)

        with SessionLocal() as db:
            user = User(
                full_name="Test Student",
                email="student@gmail.com",
                hashed_password=hash_password(PASSWORD),
                is_verified=True,
            )
            db.add(user)
            db.commit()
            self.user_id = user.id

        def override_db():
            session = SessionLocal()
            try:
                yield session
            finally:
                session.close()

        for patcher in (
            patch.object(cache, "redis_client", FakeRedis()),
            patch.object(settings, "auth_cookie_secure", True),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        app.dependency_overrides[get_db] = override_db
        self.addCleanup(app.dependency_overrides.clear)

        # https, because the client must send a Secure cookie back.
        self.client = TestClient(app, base_url="https://testserver")
        self.origin = settings.allowed_origins[0]

    def tearDown(self):
        self.client.close()
        self.engine.dispose()
        self.temp_dir.cleanup()

    def _log_in(self):
        response = self.client.post(
            "/api/auth/login",
            json={"email": "student@gmail.com", "password": PASSWORD},
            headers={"Origin": self.origin},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response

    def test_login_sets_http_only_cookie_and_returns_no_token(self):
        response = self._log_in()

        self.assertNotIn("access_token", response.json())
        self.assertEqual(response.json()["full_name"], "Test Student")
        cookie = response.headers["set-cookie"]
        for attribute in ("HttpOnly", "Secure", "SameSite=None", "Partitioned", "Path=/"):
            self.assertIn(attribute, cookie)
        self.assertIn(f"Max-Age={settings.access_token_expire_minutes * 60}", cookie)

    def test_cookie_authenticates_requests(self):
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
        self._log_in()

        response = self.client.get("/api/auth/me")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["email"], "student@gmail.com")

    def test_cookie_changes_need_an_allowed_origin(self):
        self._log_in()

        for headers in ({}, {"Origin": "https://evil.example"}, {"Origin": "null"}):
            response = self.client.delete("/api/auth/me", headers=headers)
            self.assertEqual(response.status_code, 403, headers)
        # Reading is still fine, and the account survived the attempts.
        self.assertEqual(self.client.get("/api/auth/me").status_code, 200)

        response = self.client.delete("/api/auth/me", headers={"Origin": self.origin})
        self.assertEqual(response.status_code, 204)
        self.assertIn("Max-Age=0", response.headers["set-cookie"])

    def test_logout_clears_the_cookie(self):
        self._log_in()

        response = self.client.post("/api/auth/logout", headers={"Origin": self.origin})
        self.assertEqual(response.status_code, 204)
        cookie = response.headers["set-cookie"]
        self.assertIn("access_token=;", cookie)
        self.assertIn("Max-Age=0", cookie)
        # The browser must match Partitioned to delete a partitioned cookie.
        self.assertIn("Partitioned", cookie)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_bearer_header_still_works_for_api_clients(self):
        token = create_access_token(self.user_id)
        response = self.client.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {token}"}
        )
        self.assertEqual(response.status_code, 200)

    def test_invalid_cookie_is_rejected(self):
        self.client.cookies.set("access_token", "not-a-token")
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_local_http_cookie_is_lax_and_not_secure(self):
        with patch.object(settings, "auth_cookie_secure", False):
            cookie = self._log_in().headers["set-cookie"]
        self.assertIn("SameSite=Lax", cookie)
        self.assertNotIn("Secure", cookie)
        self.assertNotIn("Partitioned", cookie)

    def test_cors_allows_credentials_for_the_frontend(self):
        response = self.client.options(
            "/api/auth/me",
            headers={
                "Origin": self.origin,
                "Access-Control-Request-Method": "GET",
            },
        )
        self.assertEqual(response.headers["access-control-allow-origin"], self.origin)
        self.assertEqual(response.headers["access-control-allow-credentials"], "true")


if __name__ == "__main__":
    unittest.main()
