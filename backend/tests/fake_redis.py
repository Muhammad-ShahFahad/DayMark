"""Minimal in-memory Redis stand-in for tests (no network, no shared state)."""

import time


class FakeRedis:
    def __init__(self):
        self.values = {}
        self.expires_at = {}

    def _purge(self, key):
        expiry = self.expires_at.get(key)
        if expiry is not None and expiry <= time.monotonic():
            self.values.pop(key, None)
            self.expires_at.pop(key, None)

    def get(self, key):
        self._purge(key)
        return self.values.get(key)

    def set(self, key, value, ex=None, nx=False):
        self._purge(key)
        if nx and key in self.values:
            return None
        self.values[key] = str(value)
        if ex is not None:
            self.expires_at[key] = time.monotonic() + ex
        return True

    def incr(self, key):
        self._purge(key)
        value = int(self.values.get(key, 0)) + 1
        self.values[key] = str(value)
        return value

    def ttl(self, key):
        self._purge(key)
        if key not in self.values:
            return -2
        expiry = self.expires_at.get(key)
        return -1 if expiry is None else max(1, round(expiry - time.monotonic()))

    def delete(self, *keys):
        for key in keys:
            self.values.pop(key, None)
            self.expires_at.pop(key, None)

    def pipeline(self, transaction=True):
        return _FakePipeline(self)

    def close(self):
        pass


class _FakePipeline:
    def __init__(self, redis):
        self.redis = redis
        self.calls = []

    def __getattr__(self, name):
        def queue(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            return self

        return queue

    def execute(self):
        results = [
            getattr(self.redis, name)(*args, **kwargs)
            for name, args, kwargs in self.calls
        ]
        self.calls = []
        return results
