"""In-memory copy of published cutoff data. Cutoffs change only when an admin publishes or
withdraws a list, which calls clear(); the time limit is only a safety net."""
import copy
import threading
import time

TTL_SECONDS = 6 * 3600
_store: dict = {}
_lock = threading.Lock()


def memo(key, load, *, copy_result=False):
    hit = _store.get(key)
    if hit and hit[0] > time.monotonic():
        return copy.deepcopy(hit[1]) if copy_result else hit[1]
    value = load()
    if value is None:          # "no data yet" is never remembered
        return value
    with _lock:
        if len(_store) > 400:
            _store.clear()
        _store[key] = (time.monotonic() + TTL_SECONDS, value)
    return copy.deepcopy(value) if copy_result else value


def clear():
    with _lock:
        _store.clear()
