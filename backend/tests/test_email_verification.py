import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app import auth, cache
from app.database import Base
from app.models import EmailVerification, User
from tests.fake_redis import FakeRedis
from app.schemas import (
    EmailResendRequest,
    EmailVerificationRequest,
    GoogleCredentialRequest,
    LoginRequest,
    UserCreate,
)


class EmailVerificationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = Path(self.temp_dir.name) / "verification.db"
        db_url = "sqlite:///" + str(db_path).replace("\\", "/")
        self.engine = create_engine(db_url)
        Base.metadata.create_all(bind=self.engine)
        self.db = Session(self.engine)
        self.delivered_codes = []
        self.config_patch = patch.object(auth, "ensure_email_delivery_configured")
        self.send_patch = patch.object(
            auth,
            "send_verification_code",
            side_effect=lambda email, code: self.delivered_codes.append((email, code)),
        )
        # Isolated in-memory Redis so tests never touch Upstash or each other.
        self.redis_patch = patch.object(cache, "redis_client", FakeRedis())
        self.config_patch.start()
        self.send_patch.start()
        self.redis_patch.start()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()
        self.redis_patch.stop()
        self.send_patch.stop()
        self.config_patch.stop()
        self.temp_dir.cleanup()

    def test_registration_requires_gmail_domain(self):
        with self.assertRaises(HTTPException) as error:
            auth.register_user(
                UserCreate(
                    full_name="Test Student",
                    email="student@example.com",
                    password="ExamplePass123",
                ),
                self.db,
            )

        self.assertEqual(error.exception.status_code, 422)

    def test_user_must_verify_code_before_password_login(self):
        email = "student@gmail.com"
        result = auth.register_user(
            UserCreate(
                full_name="Test Student",
                email=email,
                password="ExamplePass123",
            ),
            self.db,
        )
        code = self.delivered_codes[-1][1]

        self.assertEqual(result["email"], email)
        self.assertNotIn(code, result.values())
        with self.assertRaises(HTTPException) as error:
            auth.login_user(
                LoginRequest(email=email, password="ExamplePass123"),
                self.db,
            )
        self.assertEqual(error.exception.status_code, 403)

        wrong_code = "000000" if code != "000000" else "000001"
        with self.assertRaises(HTTPException) as error:
            auth.verify_email(
                EmailVerificationRequest(
                    email=email, code=wrong_code, password="ExamplePass123"
                ),
                self.db,
            )
        self.assertEqual(error.exception.status_code, 400)

        auth.verify_email(
            EmailVerificationRequest(
                email=email, code=code, password="ExamplePass123"
            ),
            self.db,
        )
        response = auth.login_user(
            LoginRequest(email=email, password="ExamplePass123"),
            self.db,
        )
        self.assertIn("access_token=", response.headers["set-cookie"])
        self.assertIsNone(self.db.scalar(select(EmailVerification)))

    def test_resend_cooldown_and_expired_code_replacement(self):
        email = "student@gmail.com"
        auth.register_user(
            UserCreate(
                full_name="Test Student",
                email=email,
                password="ExamplePass123",
            ),
            self.db,
        )

        with self.assertRaises(HTTPException) as error:
            auth.resend_verification_code(EmailResendRequest(email=email), self.db)
        self.assertEqual(error.exception.status_code, 429)

        verification = self.db.scalar(select(EmailVerification))
        verification.sent_at = datetime.now(timezone.utc) - timedelta(minutes=2)
        verification.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        self.db.commit()

        with self.assertRaises(HTTPException) as error:
            auth.verify_email(
                EmailVerificationRequest(
                    email=email,
                    code=self.delivered_codes[0][1],
                    password="ExamplePass123",
                ),
                self.db,
            )
        self.assertEqual(error.exception.status_code, 410)

        auth.resend_verification_code(EmailResendRequest(email=email), self.db)
        renewed_code = self.delivered_codes[-1][1]
        auth.verify_email(
            EmailVerificationRequest(
                email=email, code=renewed_code, password="ExamplePass123"
            ),
            self.db,
        )

    def _register(self, password, name="Test Student"):
        return auth.register_user(
            UserCreate(full_name=name, email=self.squatted_email, password=password),
            self.db,
        )

    squatted_email = "victim@gmail.com"

    def _assert_login_fails(self, password):
        with self.assertRaises(HTTPException) as error:
            auth.login_user(
                LoginRequest(email=self.squatted_email, password=password),
                self.db,
            )
        self.assertIn(error.exception.status_code, {401, 403})

    def test_reregistration_replaces_squatters_password(self):
        self._register("AttackerPass123", name="Attacker")
        self._register("VictimPass123", name="Victim")
        # The victim owns the inbox, so they hold whatever code was mailed.
        code = self.delivered_codes[-1][1]

        auth.verify_email(
            EmailVerificationRequest(
                email=self.squatted_email, code=code, password="VictimPass123"
            ),
            self.db,
        )

        self._assert_login_fails("AttackerPass123")
        response = auth.login_user(
            LoginRequest(email=self.squatted_email, password="VictimPass123"),
            self.db,
        )
        self.assertIn("access_token=", response.headers["set-cookie"])
        user = self.db.scalar(select(User))
        self.assertEqual(user.full_name, "Victim")

    def test_verification_rejected_when_a_newer_registration_set_the_password(self):
        self._register("VictimPass123")
        code = self.delivered_codes[-1][1]
        self._register("AttackerPass123")

        with self.assertRaises(HTTPException) as error:
            auth.verify_email(
                EmailVerificationRequest(
                    email=self.squatted_email, code=code, password="VictimPass123"
                ),
                self.db,
            )
        self.assertEqual(error.exception.status_code, 409)
        # Still unverified, so neither password can log in.
        self._assert_login_fails("AttackerPass123")
        self._assert_login_fails("VictimPass123")

    def test_google_sign_in_drops_unverified_squatter_password(self):
        self._register("AttackerPass123", name="Attacker")
        claims = {
            "sub": "google-sub-123",
            "email": self.squatted_email,
            "email_verified": True,
            "name": "Victim",
        }
        with (
            patch.object(auth.settings, "google_client_id", "client-id"),
            patch.object(auth, "google_jwks_client") as jwks_client,
            patch.object(auth.jwt, "decode", return_value=claims),
        ):
            jwks_client.get_signing_key_from_jwt.return_value.key = "key"
            response = auth.google_sign_in(
                GoogleCredentialRequest(credential="google-id-token"),
                self.db,
            )

        self.assertIn("access_token=", response.headers["set-cookie"])
        self._assert_login_fails("AttackerPass123")
        user = self.db.scalar(select(User))
        self.assertIsNone(user.hashed_password)
        self.assertTrue(user.is_verified)
        self.assertIsNone(self.db.scalar(select(EmailVerification)))

    def test_login_is_limited_per_email(self):
        for _ in range(10):
            self._assert_login_fails("WrongPass123")

        with self.assertRaises(HTTPException) as error:
            auth.login_user(
                LoginRequest(email=self.squatted_email, password="WrongPass123"),
                self.db,
            )
        self.assertEqual(error.exception.status_code, 429)

    def test_code_guessing_is_capped_across_resends(self):
        self._register("VictimPass123")
        code = self.delivered_codes[-1][1]
        wrong = "000000" if code != "000000" else "000001"
        statuses = []
        for _ in range(3):
            for _ in range(5):
                try:
                    auth.verify_email(
                        EmailVerificationRequest(
                            email=self.squatted_email,
                            code=wrong,
                            password="VictimPass123",
                        ),
                        self.db,
                    )
                except HTTPException as error:
                    statuses.append(error.status_code)
            # Simulate a resend after the cooldown: attempts reset to zero.
            verification = self.db.scalar(select(EmailVerification))
            verification.attempts = 0
            self.db.commit()

        # 10 guesses per hour are allowed, the rest are rate limited.
        self.assertEqual(statuses[:10], [400] * 10)
        self.assertEqual(statuses[10:], [429] * 5)


if __name__ == "__main__":
    unittest.main()
