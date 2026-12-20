import json
import unittest
from unittest.mock import patch

import httpx

from app import storage


class SupabaseStorageTests(unittest.TestCase):
    def setUp(self):
        self.requests: list[httpx.Request] = []
        self.responder = lambda request: httpx.Response(200, json={})
        transport = httpx.MockTransport(self._handle)
        self.patches = [
            patch.object(storage, "_client", httpx.Client(transport=transport)),
            patch.object(storage.settings, "supabase_url", "https://proj.supabase.co/"),
            patch.object(storage.settings, "supabase_secret_key", "sb_secret_abc"),
            patch.object(storage.settings, "supabase_storage_bucket", "subject-documents"),
        ]
        for active in self.patches:
            active.start()

    def tearDown(self):
        for active in self.patches:
            active.stop()

    def _handle(self, request):
        self.requests.append(request)
        return self.responder(request)

    def test_upload_sends_bytes_to_private_bucket_with_secret_key(self):
        storage.upload_object("abc123.pdf", b"%PDF-1.4", "application/pdf")

        request = self.requests[0]
        self.assertEqual(request.method, "POST")
        self.assertEqual(
            str(request.url),
            "https://proj.supabase.co/storage/v1/object/subject-documents/abc123.pdf",
        )
        self.assertEqual(request.headers["apikey"], "sb_secret_abc")
        # New secret keys are not JWTs, so they must not be sent as a bearer token.
        self.assertNotIn("authorization", request.headers)
        self.assertEqual(request.headers["x-upsert"], "false")
        self.assertEqual(request.content, b"%PDF-1.4")

    def test_legacy_service_role_key_is_also_sent_as_bearer(self):
        with patch.object(storage.settings, "supabase_secret_key", "eyJhbGciOi.legacy"):
            storage.upload_object("abc123.pdf", b"%PDF-1.4", "application/pdf")

        headers = self.requests[0].headers
        self.assertEqual(headers["apikey"], "eyJhbGciOi.legacy")
        self.assertEqual(headers["authorization"], "Bearer eyJhbGciOi.legacy")

    def test_failed_upload_raises(self):
        self.responder = lambda request: httpx.Response(403, json={"error": "denied"})
        with self.assertRaises(storage.StorageError):
            storage.upload_object("abc123.pdf", b"%PDF-1.4", "application/pdf")

    def test_download_returns_bytes_or_none_when_missing(self):
        self.responder = lambda request: httpx.Response(200, content=b"hello")
        self.assertEqual(storage.download_object("abc123.txt"), b"hello")

        # Supabase reports missing objects as HTTP 400 with a 404 body.
        self.responder = lambda request: httpx.Response(
            400, json={"statusCode": "404", "error": "not_found"}
        )
        self.assertIsNone(storage.download_object("abc123.txt"))

    def test_delete_sends_prefixes_and_reports_failures(self):
        self.assertEqual(storage.delete_objects(["a.txt", "b.pdf"]), [])
        request = self.requests[0]
        self.assertEqual(request.method, "DELETE")
        self.assertEqual(
            str(request.url),
            "https://proj.supabase.co/storage/v1/object/subject-documents",
        )
        self.assertEqual(json.loads(request.content), {"prefixes": ["a.txt", "b.pdf"]})

        self.responder = lambda request: httpx.Response(500)
        self.assertEqual(storage.delete_objects(["a.txt"]), ["a.txt"])

    def test_rejects_keys_that_could_escape_the_bucket_path(self):
        for bad_key in ["../secret", "a/b.txt", "", ".hidden"]:
            with self.assertRaises(storage.StorageError):
                storage.download_object(bad_key)
        self.assertEqual(self.requests, [])

    def test_not_configured(self):
        with patch.object(storage.settings, "supabase_url", None):
            self.assertFalse(storage.is_configured())
            with self.assertRaises(storage.StorageNotConfiguredError):
                storage.upload_object("abc.txt", b"x", "text/plain")


if __name__ == "__main__":
    unittest.main()


class LocalStorageTests(unittest.TestCase):
    """LOCAL_STORAGE_DIR, used by Docker Compose when Supabase is not set."""

    def setUp(self):
        import tempfile

        self.temp_dir = tempfile.TemporaryDirectory()
        self.patches = [
            patch.object(storage.settings, "supabase_url", None),
            patch.object(storage.settings, "supabase_secret_key", None),
            patch.object(storage.settings, "local_storage_dir", self.temp_dir.name),
        ]
        for active in self.patches:
            active.start()

    def tearDown(self):
        for active in self.patches:
            active.stop()
        self.temp_dir.cleanup()

    def test_upload_download_delete_round_trip(self):
        self.assertTrue(storage.is_configured())
        storage.upload_object("abc123.pdf", b"%PDF-1.4 hello", "application/pdf")
        self.assertEqual(storage.download_object("abc123.pdf"), b"%PDF-1.4 hello")
        self.assertEqual(storage.delete_objects(["abc123.pdf", "missing.pdf"]), [])
        self.assertIsNone(storage.download_object("abc123.pdf"))

    def test_existing_key_is_not_overwritten(self):
        storage.upload_object("same.txt", b"first", "text/plain")
        with self.assertRaises(storage.StorageError):
            storage.upload_object("same.txt", b"second", "text/plain")
        self.assertEqual(storage.download_object("same.txt"), b"first")

    def test_keys_cannot_escape_the_folder(self):
        for key in ("../secret.txt", "..", "a/b.txt", "..\\x.txt"):
            with self.assertRaises(storage.StorageError):
                storage.upload_object(key, b"x", "text/plain")
        self.assertEqual(storage.delete_objects(["../secret.txt"]), ["../secret.txt"])

    def test_supabase_takes_priority_when_configured(self):
        with (
            patch.object(storage.settings, "supabase_url", "https://proj.supabase.co"),
            patch.object(storage.settings, "supabase_secret_key", "sb_secret_abc"),
            patch.object(
                storage,
                "_client",
                httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={}))),
            ),
        ):
            storage.upload_object("remote.txt", b"x", "text/plain")
        self.assertIsNone(storage.download_object("remote.txt"))

    def test_not_configured_without_either(self):
        with patch.object(storage.settings, "local_storage_dir", None):
            self.assertFalse(storage.is_configured())
