import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError

from app import cache, rate_limit
from app.main import app
from tests.fake_redis import FakeRedis


class RateLimitTests(unittest.TestCase):
    def setUp(self):
        self.redis_patch = patch.object(cache, "redis_client", FakeRedis())
        self.redis_patch.start()

    def tearDown(self):
        self.redis_patch.stop()

    def test_blocks_after_limit_with_retry_after(self):
        for _ in range(3):
            rate_limit.enforce_rate_limit("test", "student@gmail.com", 3, 60)

        with self.assertRaises(HTTPException) as error:
            rate_limit.enforce_rate_limit("test", "student@gmail.com", 3, 60)

        self.assertEqual(error.exception.status_code, 429)
        retry_after = int(error.exception.headers["Retry-After"])
        self.assertTrue(1 <= retry_after <= 60)

    def test_identifiers_and_scopes_are_counted_separately(self):
        rate_limit.enforce_rate_limit("test", "a@gmail.com", 1, 60)
        rate_limit.enforce_rate_limit("test", "b@gmail.com", 1, 60)
        rate_limit.enforce_rate_limit("other", "a@gmail.com", 1, 60)

    def test_identifiers_are_not_stored_in_plain_text(self):
        rate_limit.enforce_rate_limit("test", "student@gmail.com", 5, 60)
        self.assertFalse(
            any("student" in key for key in cache.redis_client.values)
        )

    def test_redis_outage_fails_open(self):
        broken = Mock()
        broken.pipeline.side_effect = RedisConnectionError("down")
        with patch.object(cache, "redis_client", broken):
            for _ in range(5):
                rate_limit.enforce_rate_limit("test", "x", 1, 60)

    def test_client_ip_uses_entry_appended_by_trusted_proxy(self):
        request = SimpleNamespace(
            headers={"x-forwarded-for": "6.6.6.6, 203.0.113.7"},
            client=SimpleNamespace(host="10.0.0.1"),
        )
        with patch.object(rate_limit.settings, "trusted_proxy_count", 1):
            self.assertEqual(rate_limit.client_ip(request), "203.0.113.7")
        with patch.object(rate_limit.settings, "trusted_proxy_count", 0):
            self.assertEqual(rate_limit.client_ip(request), "10.0.0.1")

    def test_login_endpoint_is_limited_per_ip(self):
        client = TestClient(app)
        headers = {"x-forwarded-for": "203.0.113.9"}
        # An invalid body keeps the database out of it; the rate limit
        # dependency runs before body validation.
        statuses = [
            client.post("/api/auth/login", json={}, headers=headers).status_code
            for _ in range(31)
        ]
        self.assertEqual(statuses[:30], [422] * 30)
        self.assertEqual(statuses[30], 429)

        other_ip = client.post(
            "/api/auth/login",
            json={},
            headers={"x-forwarded-for": "198.51.100.4"},
        )
        self.assertEqual(other_ip.status_code, 422)


if __name__ == "__main__":
    unittest.main()


class RedisConnectionUrlTests(unittest.TestCase):
    def test_upstash_urls_always_use_tls(self):
        self.assertEqual(
            cache.connection_url("redis://default:secret@eu1-example.upstash.io:6379"),
            "rediss://default:secret@eu1-example.upstash.io:6379",
        )
        self.assertEqual(
            cache.connection_url(" rediss://default:secret@eu1-example.upstash.io:6379\n"),
            "rediss://default:secret@eu1-example.upstash.io:6379",
        )

    def test_other_urls_are_unchanged(self):
        self.assertEqual(cache.connection_url("redis://redis:6379/0"), "redis://redis:6379/0")

    def test_client_uses_resp2(self):
        self.assertEqual(cache.redis_client.connection_pool.connection_kwargs["protocol"], 2)
