"""In-memory stand-in for app.storage so tests never call Supabase."""

from contextlib import contextmanager
from unittest.mock import patch

from app import storage


class FakeStorage:
    def __init__(self):
        self.objects: dict[str, tuple[bytes, str]] = {}

    def upload_object(self, storage_key, content, content_type):
        self.objects[storage_key] = (content, content_type)

    def download_object(self, storage_key):
        stored = self.objects.get(storage_key)
        return stored[0] if stored else None

    def delete_objects(self, storage_keys):
        for key in storage_keys:
            self.objects.pop(key, None)
        return []


@contextmanager
def fake_storage():
    fake = FakeStorage()
    with (
        patch.object(storage, "is_configured", return_value=True),
        patch.object(storage, "upload_object", fake.upload_object),
        patch.object(storage, "download_object", fake.download_object),
        patch.object(storage, "delete_objects", fake.delete_objects),
    ):
        yield fake
