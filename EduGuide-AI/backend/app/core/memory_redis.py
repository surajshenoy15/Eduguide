"""Tiny in-process stand-in for Redis, used only when REDIS_URL=memory://.

Lets a single local/dev process run the career pipeline without a Redis
server. Production must use a real Redis (Upstash, Redis Cloud, Docker).
Values are stored as strings, matching decode_responses=True clients.
"""
import threading
import time

_data: dict[str, tuple[str, float | None]] = {}
_guard = threading.RLock()


def _alive(key):
    entry = _data.get(key)
    if entry is None:
        return None
    value, expires = entry
    if expires is not None and expires <= time.time():
        _data.pop(key, None)
        return None
    return entry


class _Lock:
    def __init__(self, client, name, timeout):
        self.client, self.name, self.timeout = client, name, timeout

    def acquire(self, blocking=True, blocking_timeout=None):
        deadline = time.time() + (blocking_timeout or 0)
        while True:
            if self.client.set(self.name, '1', ex=self.timeout, nx=True):
                return True
            if not blocking or (blocking_timeout is not None and time.time() >= deadline):
                return False
            time.sleep(0.05)

    def release(self):
        self.client.delete(self.name)


class _Pipeline:
    def __init__(self, client):
        self.client, self.ops = client, []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.ops = []

    def __getattr__(self, name):
        def queue(*args, **kwargs):
            self.ops.append((name, args, kwargs))
            return self
        return queue

    def execute(self):
        with _guard:
            return [getattr(self.client, n)(*a, **k) for n, a, k in self.ops]


class MemoryRedis:
    def ping(self):
        return True

    def close(self):
        pass

    def get(self, key):
        with _guard:
            entry = _alive(key)
            return entry[0] if entry else None

    def mget(self, keys):
        return [self.get(k) for k in keys]

    def set(self, key, value, ex=None, nx=False):
        with _guard:
            if nx and _alive(key):
                return None
            _data[key] = (str(value), time.time() + ex if ex else None)
            return True

    def setex(self, key, seconds, value):
        return self.set(key, value, ex=seconds)

    def exists(self, *keys):
        with _guard:
            return sum(1 for k in keys if _alive(k))

    def delete(self, *keys):
        with _guard:
            return sum(1 for k in keys if _data.pop(k, None) is not None)

    def ttl(self, key):
        with _guard:
            entry = _alive(key)
            if entry is None:
                return -2
            return -1 if entry[1] is None else max(0, int(entry[1] - time.time()))

    def incr(self, key):
        with _guard:
            entry = _alive(key)
            value = int(entry[0]) + 1 if entry else 1
            _data[key] = (str(value), entry[1] if entry else None)
            return value

    def expire(self, key, seconds):
        with _guard:
            entry = _alive(key)
            if not entry:
                return False
            _data[key] = (entry[0], time.time() + seconds)
            return True

    def lock(self, name, timeout=None, **_):
        return _Lock(self, name, timeout)

    def pipeline(self, transaction=True):
        return _Pipeline(self)
