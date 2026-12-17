
"""Bounded, source-linked academic metadata collection."""

import json
import re
import time
import threading

from datetime import datetime, timezone, date, timedelta
from urllib.parse import urlencode, quote
from urllib.error import HTTPError

RESEARCH_TTL = 172800
RESEARCH_INTERVAL = 300   # look for new papers every 5 minutes

TOPICS = (
    ("computing",
     "artificial intelligence software engineering data science cybersecurity"),

    ("emerging-computing",
     "quantum computing blockchain cloud computing"),

    ("electronics",
     "semiconductor VLSI embedded systems telecommunications"),

    ("automation",
     "robotics industrial automation internet of things"),

    ("mechanical",
     "mechanical engineering manufacturing materials science"),

    ("automotive",
     "electric vehicle automotive engineering battery technology"),

    ("energy",
     "renewable energy electrical engineering power electronics"),

    ("aerospace",
     "aerospace engineering satellite spacecraft"),

    ("infrastructure",
     "civil engineering structural engineering environmental engineering"),

    ("life-sciences",
     "biomedical engineering biotechnology chemical engineering")
)

RESEARCH_SOURCES = [
    {
        "id": "crossref-" + identifier,
        "provider": "Crossref",
        "type": "crossref",
        "topic": topic,
        "url": "https://api.crossref.org/v1/works",
        "ttl": RESEARCH_TTL
    }
    for identifier, topic in TOPICS
]

# Crossref public queries require concurrency of one.
# All queries within the process share this lock.

_request_lock = threading.Lock()
_next_request = 0.0
_backoff_until = 0.0


def fetch(request, url):

    global _next_request, _backoff_until

    with _request_lock:

        if time.monotonic() < _backoff_until:
            raise RuntimeError("Crossref cooldown active")

        delay = _next_request - time.monotonic()

        if delay > 0:
            time.sleep(delay)

        try:

            return request(url)

        except HTTPError as exc:

            if exc.code in (403, 429):

                _backoff_until = time.monotonic() + 120

            raise

        finally:

            _next_request = time.monotonic() + 1.1


def first_text(values):

    if not isinstance(values, list):
        return ""

    return str(values[0]) if values else ""


def publication_date(work):

    parts = (
        (work.get("published") or {})
        .get("date-parts") or []
    )

    if not parts or len(parts[0]) != 3:

        # Do not invent a month or day.

        return None

    try:

        return date(*map(int, parts[0]))

    except (ValueError, TypeError):

        return None


def collect_research(source, request, item):

    today = datetime.now(timezone.utc).date()
    start = today - timedelta(days=90)

    params = {
        "query.bibliographic": source["topic"],
        "filter": (
            "from-pub-date:" + start.isoformat()
            + ",until-pub-date:" + today.isoformat()
        ),
        "rows": 80
    }

    raw = fetch(
        request,
        source["url"] + "?" + urlencode(params)
    )

    payload = json.loads(raw)

    works = payload["message"]["items"]

    if not isinstance(works, list):
        raise ValueError("Invalid Crossref response")

    results = []

    for work in works:

        if work.get("type") not in (
            "journal-article",
            "proceedings-article",
            "posted-content"
        ):
            continue

        doi = str(
            work.get("DOI") or ""
        ).strip().lower()

        if not re.fullmatch(
            r"10\.\d{4,9}/\S+",
            doi
        ) or len(doi) > 300:
            continue

        title = first_text(
            work.get("title")
        )

        venue = first_text(
            work.get("container-title")
        )

        published = publication_date(work)

        if not published:
            continue

        if not start <= published <= today:
            continue

        link = "https://doi.org/" + quote(
            doi, safe="/"
        )

        row = item(
            source,
            title,
            link,
            "research",
            date=published.isoformat(),
            date_type="published",
            identifier=doi,
            context=venue
        )

        # No inferred domain if the current
        # classifier cannot identify one.

        if not row or not row["domains"]:
            continue

        authors = []

        for author in work.get("author") or []:

            if not isinstance(author, dict):
                continue

            name = " ".join(
                str(author.get(field) or "").strip()
                for field in ("given", "family")
            ).strip()

            if not name:
                name = str(
                    author.get("name") or ""
                ).strip()

            if name:
                authors.append(name[:180])

        row.update({
            "doi": doi,
            "authors": authors[:8],
            "author_count": len(authors),
            "venue": venue[:300],
            "publisher": str(
                work.get("publisher") or ""
            )[:200],
            "publication_type": work["type"],
            "publication_date": published.isoformat(),
            "source_url_type": "doi",
            "career_stage": "unspecified"
        })

        results.append(row)

    return results
