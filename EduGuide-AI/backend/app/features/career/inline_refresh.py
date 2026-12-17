"""Keeps career jobs/news fresh without a separate scheduler container.

Started from the API lifespan when CAREER_INLINE_REFRESH is true (default).
Collection runs in a daemon thread; a Redis lock inside refresh() keeps
multiple API workers from collecting at the same time.
"""
import logging
import threading
import time

from app.core.config import get_settings

log = logging.getLogger("eduguide.career")
_started = False
_wake = threading.Event()


def _cycle():
    from app.core.activity import log_event
    from .opportunity_engine import refresh
    started = time.perf_counter()
    result = refresh()
    summary = {k: v for k, v in result.items() if k != "sources"}
    log.info("career collection: %s", summary)
    failed = [s.get("id") for s in result.get("sources") or [] if isinstance(s, dict) and s.get("status") not in (None, "ok", "OK", "cached", "CACHED", "success")]
    log_event("career", "jobs_collected",
              f"Job collection finished in {time.perf_counter() - started:.0f}s",
              level="warning" if failed else "info",
              details={**{k: v for k, v in summary.items() if isinstance(v, (int, float, str, bool))},
                       "failed_sources": failed[:30]})
    global _last_deep
    # Jobs are collected often; the heavier skill sample and AI roadmaps only every few hours.
    deep_due = time.monotonic() - _last_deep >= max(1, get_settings().career_refresh_hours) * 3600
    if result.get("status") == "AVAILABLE" and deep_due:
        _last_deep = time.monotonic()
        try:
            from .career_market import refresh_skill_sample
            refresh_skill_sample()
        except Exception as exc:  # market sample is best effort
            log.warning("career market sample failed: %s", type(exc).__name__)
        if get_settings().ollama_url:
            try:
                from .career_roadmap import refresh_roadmap
                refresh_roadmap()
            except Exception as exc:
                log.warning("career roadmap refresh failed: %s", type(exc).__name__)


_last_deep = float('-inf')


def _loop():
    interval = max(2, get_settings().career_refresh_minutes) * 60
    time.sleep(2)  # let the API finish starting
    while True:
        try:
            _cycle()
        except Exception as exc:
            log.warning("career collection failed: %s", type(exc).__name__)
            from app.core.activity import log_event
            log_event("career", "jobs_collection_failed", f"Job collection failed: {type(exc).__name__}",
                      level="error", details={"message": str(exc)[:300]})
        _wake.wait(interval)
        _wake.clear()


def start():
    global _started
    settings = get_settings()
    if _started or not settings.career_inline_refresh or not settings.career_live:
        return
    _started = True
    threading.Thread(target=_loop, name="career-refresh", daemon=True).start()


def request_refresh():
    """Ask the background loop to collect now (e.g. cache is empty)."""
    _wake.set()
