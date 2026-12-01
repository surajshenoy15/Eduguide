import sys
import json
import hashlib
import subprocess

from pathlib import Path
from urllib.parse import urlsplit

root, out = map(Path, sys.argv[1:3])
mode, api, worker = sys.argv[3:6]

manifest = out / "manifest.json"

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

if mode == "rollback":

    for name, record in json.loads(
        manifest.read_text(encoding="utf-8")
    ).items():

        path = root / name

        actual = sha(path.read_bytes()) if path.exists() else None

        if actual == record["before"]:
            continue

        assert actual == record["after"], name

        if record["before"] is None:
            path.unlink()
        else:
            path.write_bytes(
                (out / "backups" / name).read_bytes()
            )

    print("V53_ROLLBACK: PASS")
    sys.exit(0)


def inspect(name):

    return json.loads(
        subprocess.check_output(
            ["docker", "inspect", name],
            encoding="utf-8"
        )
    )[0]


def environment(info):

    return dict(
        value.split("=", 1)
        for value in info["Config"]["Env"]
        if "=" in value
    )


info = inspect(api)
scheduler = inspect(worker)
env = environment(info)

for key, value in {
    "ENVIRONMENT": "staging",
    "ADMISSION_MODE": "real",
    "CAREER_INTELLIGENCE_MODE": "live",
    "PAYMENT_MODE": "simulation",
    "EMAIL_MODE": "simulation",
    "ALLOW_SYNTHETIC_DATA": "false"
}.items():
    assert env.get(key) == value, key

db = urlsplit(env["DATABASE_URL"])

assert db.hostname == "eduguide-candidate-db"
assert db.username == "candidate_test"
assert db.path == "/candidate_admission_test"

assert info["State"]["Running"]
assert scheduler["State"]["Running"]

assert scheduler["Config"]["Labels"].get(
    "com.eduguide.role"
) == "career-refresh-v51"

assert environment(scheduler)["REDIS_URL"] == env["REDIS_URL"]

print("EXISTING_RUNTIME: PASS")

changes = {}

def read(name):

    return (root / name).read_text(
        encoding="utf-8-sig"
    ).replace("\r\n", "\n")


def replace(source, old, new):

    assert source.count(old) == 1, (
        "Unexpected source anchor", old[:160]
    )

    return source.replace(old, new)


base = "backend/app/features/career/"

# ==========================================
# 1. Academic research intelligence
# ==========================================

name = base + "academic_research.py"

assert not (root / name).exists()

changes[name] = r'''
"""Bounded, source-linked academic metadata collection."""

import json
import re
import time
import threading

from datetime import datetime, timezone, date, timedelta
from urllib.parse import urlencode, quote
from urllib.error import HTTPError

RESEARCH_TTL = 172800
RESEARCH_INTERVAL = 43200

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
        "rows": 40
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
'''

# ==========================================
# 2. Extend the existing collector
# ==========================================

name = base + "opportunity_engine.py"
source = read(name)

source = replace(
    source,
    "SOURCES.extend(INDIA_SOURCES)",
    """SOURCES.extend(INDIA_SOURCES)

from .academic_research import (
    RESEARCH_SOURCES,
    RESEARCH_TTL,
    RESEARCH_INTERVAL,
    collect_research
)

SOURCES.extend(RESEARCH_SOURCES)"""
)

source = replace(
    source,
    '''        if source["type"] == "smartrecruiters":''',
    '''        if source["type"] == "crossref":

            cache = redis_client()

            try:

                ttl = cache.ttl(
                    PREFIX + source["id"]
                )

                if ttl > RESEARCH_TTL - RESEARCH_INTERVAL:

                    return source, {
                        "status": "CACHED",
                        "observed_at": iso()
                    }

            finally:

                cache.close()

            rows = collect_research(
                source,
                request,
                item
            )

        elif source["type"] == "smartrecruiters":'''
)

# Allow a longer bounded collection lock because
# academic queries are intentionally serialized.

source = replace(
    source,
    'PREFIX + "collection-lock",\n        timeout=300',
    'PREFIX + "collection-lock",\n        timeout=900'
)

source = replace(
    source,
    '            *row["domains"]',
    '''            *row["domains"],
            *row.get("authors", []),
            row.get("venue", ""),
            row.get("publisher", ""),
            row.get("doi", "")'''
)

source = replace(
    source,
    '        "failed_sources": sum(',
    '''        "cached_sources": sum(
            row["status"] == "CACHED"
            for row in statuses
        ),

        "failed_sources": sum('''
)

changes[name] = source

# ==========================================
# 3. Extend the existing free public API
# ==========================================

name = base + "routes.py"
source = read(name)

source = replace(
    source,
    'kind: Literal["job", "internship", "news"] | None = None,',
    'kind: Literal["job", "internship", "news", "research"] | None = None,'
)

changes[name] = source

# ==========================================
# 4. Research dashboard integration
# ==========================================

name = "frontend/src/components/CareerOpportunities.jsx"
source = read(name)

source = replace(
    source,
    "BriefcaseBusiness,GraduationCap,Newspaper,",
    "BriefcaseBusiness,GraduationCap,Newspaper,FlaskConical,"
)

source = replace(
    source,
    "['news','Technology news',Newspaper]",
    """['news','Technology news',Newspaper],
 ['research','Academic research',FlaskConical]"""
)

source = replace(
    source,
    "location:kind==='news'?'':location,",
    "location:['job','internship'].includes(kind)?location:'',"
)

source = replace(
    source,
    "if(stage&&kind!=='news')params.set('stage',stage)",
    "if(stage&&['job','internship'].includes(kind))params.set('stage',stage)"
)

old = "{kind!=='news'&&<label>"

assert source.count(old) == 2

source = source.replace(
    old,
    "{['job','internship'].includes(kind)&&<label>"
)

source = replace(
    source,
    "{item.kind!=='news'&&<small>",
    "{['job','internship'].includes(item.kind)&&<small>"
)

source = replace(
    source,
    "item.kind==='internship'?'Internship':'News'",
    "item.kind==='internship'?'Internship':item.kind==='research'?'Research paper':'News'"
)

source = replace(
    source,
    "      <strong>{item.provider}</strong>",
    """      <strong>{item.provider}</strong>

      {item.kind==='research'&&<>
       {item.venue&&<p>{item.venue}</p>}
       {item.publisher&&<small>{item.publisher}</small>}
       {item.authors?.length>0&&
        <small>Authors: {item.authors.join(', ')}</small>}
       <small>{item.publication_type}</small>
       <small>DOI: {item.doi}</small>
      </>}"""
)

source = replace(
    source,
    "       {item.source_date\n",
    """       {item.publication_date
        ?`Published: ${item.publication_date}`
        :item.source_date
"""
)

source = replace(
    source,
    """       {item.kind==='news'
        ?'Read original article':""",
    """       {item.kind==='research'
        ?'View publication / DOI':
        item.kind==='news'
        ?'Read original article':"""
)

source = replace(
    source,
    "    {data.failed_sources} unavailable sources",
    """    {data.failed_sources} unavailable sources
    </span>
    <span>
     {data.cached_sources||0} cached research queries"""
)

source = source.replace(
    "Career opportunities and industry news",
    "Career opportunities, news and research"
)

source = source.replace(
    'placeholder="Role, company or keyword"',
    'placeholder="Role, company, author, DOI or keyword"'
)

source = replace(
    source,
    '  <p className="micro">{data?.notice}</p>',
    '''  <p className="micro">{data?.notice}</p>
  {kind==='research'&&<p className="micro">
   Research metadata is source-linked. Publication does
   not independently establish scientific validity,
   commercial adoption or future career demand.
   Full-text access depends on the publisher.
  </p>}'''
)

changes[name] = source

name = "frontend/src/components/career-opportunities.css"
source = read(name)

source = replace(
    source,
    """ .career-hub-tabs{padding:16px}""",
    """ .career-hub-tabs{padding:16px}"""
) if " .career-hub-tabs{padding:16px}" in source else source

source = replace(
    source,
    """.career-hub-tabs {
 display:grid;
 grid-template-columns:repeat(3,minmax(0,1fr));""",
    """.career-hub-tabs {
 display:grid;
 grid-template-columns:repeat(4,minmax(0,1fr));"""
)

source += """
@media(min-width:721px) and (max-width:1100px){
 .career-hub-tabs{
  grid-template-columns:repeat(2,minmax(0,1fr));
 }
}
"""

changes[name] = source

# ==========================================
# 5. Compile, backup and install
# ==========================================

records = {}

for name, source in changes.items():

    if name.endswith(".py"):
        compile(source, name, "exec")

    path = root / name

    before = path.read_bytes() if path.exists() else None
    after = source.encode("utf-8")

    if before is not None:

        backup = out / "backups" / name
        backup.parent.mkdir(
            parents=True, exist_ok=True
        )
        backup.write_bytes(before)

    records[name] = {
        "before": sha(before) if before is not None else None,
        "after": sha(after)
    }

manifest.write_text(
    json.dumps(records, indent=2),
    encoding="utf-8"
)

for name, source in changes.items():

    (root / name).write_bytes(
        source.encode("utf-8")
    )

    print("UPDATED:", name)

print("CAREER_RESEARCH_V53_SOURCE: PASS")
print("ADMISSION_ENGINE_MODIFIED: NO")
print("DATABASE_MIGRATION_REQUIRED: NO")
