
"""Source-linked jobs and engineering news.

No fabricated listings, no paid LLM dependencies,
and no external collection in student requests.
"""

import json
import re
import time
import hashlib
import urllib.request
import xml.etree.ElementTree as ET

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from collections import Counter
from urllib.parse import urlsplit
from email.utils import parsedate_to_datetime

from .pipeline import redis_client

VERSION = "career-opportunities-v1"
PREFIX = "eduguide:career:opportunities:v1:"

DOMAINS = {

    "Software Engineering":
        r"software|backend|frontend|full.stack|developer|programming",

    "Artificial Intelligence":
        r"\bai\b|artificial intelligence|machine learning|llm|deep learning",

    "Data Science":
        r"data science|data engineer|analytics|statistic",

    "Cybersecurity":
        r"cyber|information security|security engineer|infosec",

    "Cloud and DevOps":
        r"cloud|devops|kubernetes|site reliability|\bsre\b",

    "Blockchain":
        r"blockchain|web3|distributed ledger|cryptograph",

    "Quantum Computing":
        r"quantum|qubit",

    "Semiconductors":
        r"semiconductor|chip design|silicon|fabrication",

    "VLSI":
        r"\bvlsi\b|asic|physical design|rtl|verilog|fpga",

    "Embedded Systems":
        r"embedded|firmware|microcontroller|rtos",

    "Telecommunications":
        r"telecom|wireless|radio frequency|\b5g\b|\b6g\b",

    "Internet of Things":
        r"internet of things|\biot\b|connected device",

    "Robotics":
        r"robotic|autonomous robot|robot operating",

    "Mechanical Engineering":
        r"mechanical|mechanics|thermal|cad design",

    "Industrial Automation":
        r"industrial automation|\bplc\b|scada|control system",

    "Advanced Manufacturing":
        r"manufacturing|production engineer|additive manufacturing|3d print",

    "Materials Engineering":
        r"materials science|materials engineer|metallurg|composite",

    "Electric Vehicles":
        r"electric vehicle|ev charging|electric mobility",

    "Automotive Engineering":
        r"automotive|automobile|vehicle engineer",

    "Aerospace":
        r"aerospace|aeronautical|aircraft|aviation",

    "Space Technology":
        r"satellite|spacecraft|space technology|rocket|orbital",

    "Renewable Energy":
        r"renewable|solar energy|wind energy|photovoltaic",

    "Electrical Engineering":
        r"electrical|power system|power electronics|electric grid",

    "Battery Technology":
        r"battery|batteries|energy storage|lithium",

    "Civil Engineering":
        r"civil engineer|structural engineer|geotechnical",

    "Infrastructure":
        r"construction|transport infrastructure|urban planning|infrastructure",

    "Environmental Engineering":
        r"environmental|water treatment|waste management|climate tech",

    "Biotechnology":
        r"biotech|biotechnology|bioengineering|genomics",

    "Biomedical Engineering":
        r"biomedical|medical device|medical engineering",

    "Chemical Engineering":
        r"chemical engineer|process engineer|petrochemical"
}

# Source candidates: each endpoint must succeed before
# its records are accepted. Failed boards are reported.

SOURCES = []

from .fresher_sources import (
    greenhouse_sources,
    lever_sources,
    adzuna_sources,
    parse_greenhouse as fresher_greenhouse,
    parse_lever as fresher_lever,
    collect_adzuna,
    engineering_role
)

SOURCES.extend(greenhouse_sources())
SOURCES.extend(lever_sources())
SOURCES.extend(adzuna_sources())

for name, url in (
    (
        "IEEE Spectrum",
        "https://spectrum.ieee.org/feeds/feed.rss"
    ),
    (
        "NASA",
        "https://www.nasa.gov/rss/dyn/breaking_news.rss"
    ),
    (
        "MIT Technology Review",
        "https://www.technologyreview.com/feed/"
    ),
    (
        "Semiconductor Engineering",
        "https://semiengineering.com/feed/"
    ),
    (
        "electrive",
        "https://www.electrive.com/feed/"
    ),
    (
        "NIST",
        "https://www.nist.gov/news-events/news/rss.xml"
    )
):

    SOURCES.append({
        "id": "rss-" + re.sub(
            r"[^a-z0-9]+", "-", name.lower()
        ),
        "provider": name,
        "type": "rss",
        "url": url,
        "ttl": 172800
    })

from .india_opportunities import (
    INDIA_SOURCES,
    STAGES,
    career_stage,
    collect_india,
    normalize_location
)

SOURCES.extend(INDIA_SOURCES)

from .academic_research import (
    RESEARCH_SOURCES,
    RESEARCH_TTL,
    RESEARCH_INTERVAL,
    collect_research
)

SOURCES.extend(RESEARCH_SOURCES)


def now():
    return datetime.now(timezone.utc)

def iso():
    return now().isoformat()

def classify(text):

    return [
        name
        for name, pattern in DOMAINS.items()
        if re.search(pattern, text, re.I)
    ]

def safe_url(value):

    if not isinstance(value, str):
        return None

    try:
        parsed = urlsplit(value)
    except ValueError:
        return None

    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
    ):
        return None

    return value[:2000]

def clean(value, limit=300):

    if not isinstance(value, str):
        return ""

    return " ".join(value.split())[:limit]

def source_date(value):

    if not value:
        return None

    try:

        dt = datetime.fromisoformat(
            str(value).replace("Z", "+00:00")
        )

    except ValueError:

        try:
            dt = parsedate_to_datetime(str(value))
        except (ValueError, TypeError):
            return None

    if dt.tzinfo is None:
        return None

    return dt.astimezone(
        timezone.utc
    ).isoformat()

def request(url):

    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "EduGuideCareerResearch/1.0",
            "Accept": (
                "application/json, application/rss+xml,"
                " application/xml, text/xml"
            )
        }
    )

    with urllib.request.urlopen(
        req, timeout=15
    ) as response:

        if urlsplit(
            response.geturl()
        ).scheme != "https":
            raise ValueError("Non-HTTPS response")

        raw = response.read(
            16 * 1024 * 1024 + 1
        )

        if len(raw) > 16 * 1024 * 1024:
            raise ValueError("Response too large")

        return raw

def item(
    source, title, url, kind,
    location="", date=None, date_type=None,
    identifier=None, context=""
):

    title = clean(title)
    if kind in ("job", "internship"):
        # Employer ATS codes like "IN_Bosch_Engineer_2026" -> "Bosch Engineer 2026"
        title = re.sub(r"\s*_+\s*", " ", title)
        title = re.sub(r"^IN\s+", "", title).strip(" -")
    url = safe_url(url)

    if not title or not url:
        return None

    domains = classify(title + " " + context)

    # Keep unclassified news visible, but do not
    # label unrelated job listings as engineering.

    if kind in ("job", "internship") and not domains:

        if not re.search(
            r"engineer|technical|technician|developer|scientist|laboratory|research|graduate trainee|apprentice|\bbim\b",
            title + " " + context,
            re.I
        ):
            return None

    key = (
        source["id"]
        + ":"
        + str(identifier or url)
    )

    return {
        "id": hashlib.sha256(
            key.encode()
        ).hexdigest()[:24],

        "title": title,
        "provider": source["provider"],
        "kind": kind,
        "domains": domains,
        "location": clean(normalize_location(location)),
        "source_url": url,

        "source_date": date,
        "source_date_type": date_type,

        "observed_at": iso(),

        "listing_status": (
            "listed_at_collection"
            if kind in ("job", "internship")
            else None
        )
    }

def parse_greenhouse(source, raw):

    payload = json.loads(raw)
    jobs = payload["jobs"]

    assert isinstance(jobs, list)

    results = []

    for job in jobs:

        title = job.get("title", "")

        kind = (
            "internship"
            if re.search(
                r"\bintern(ship)?\b|\bco-op\b",
                title, re.I
            )
            else "job"
        )

        row = item(
            source,
            title,
            job.get("absolute_url"),
            kind,
            location=(
                job.get("location") or {}
            ).get("name", ""),
            date=source_date(
                job.get("updated_at")
            ),
            date_type="updated",
            identifier=job.get("id")
        )

        if row:
            results.append(row)

    return results

def parse_lever(source, raw):

    payload = json.loads(raw)

    assert isinstance(payload, list)

    results = []

    for job in payload:

        title = job.get("text", "")
        categories = job.get("categories") or {}

        kind = (
            "internship"
            if re.search(
                r"\bintern(ship)?\b|\bco-op\b",
                title + " " + str(
                    categories.get("commitment", "")
                ),
                re.I
            )
            else "job"
        )

        row = item(
            source,
            title,
            job.get("hostedUrl"),
            kind,
            location=categories.get(
                "location", ""
            ),
            identifier=job.get("id")
        )

        if row:
            results.append(row)

    return results

def parse_rss(source, raw):

    if (
        b"<!DOCTYPE" in raw.upper()
        or b"<!ENTITY" in raw.upper()
    ):
        raise ValueError("Unsafe XML declarations")

    tree = ET.fromstring(raw)

    results = []

    nodes = tree.findall(".//item")

    if not nodes:
        raise ValueError(
            "Unsupported or empty RSS response"
        )

    for entry in nodes:

        date = source_date(
            entry.findtext("pubDate")
        )

        # Do not invent publication dates.

        row = item(
            source,
            entry.findtext("title"),
            entry.findtext("link"),
            "news",
            date=date,
            date_type=(
                "published" if date else None
            )
        )

        if row:
            results.append(row)

    return results

def collect_source(source):

    try:

        if source["type"] == "crossref":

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

        elif source["type"] == "adzuna":

            rows = collect_adzuna(
                source,
                request,
                item,
                source_date
            )

        elif source["type"] in ("greenhouse", "lever"):

            parser = (
                fresher_greenhouse
                if source["type"] == "greenhouse"
                else fresher_lever
            )

            rows = parser(
                source,
                request(source["url"]),
                item,
                source_date
            )

        elif source["type"] == "smartrecruiters":

            rows = collect_india(
                source,
                request,
                item,
                source_date,
                safe_url
            )

        else:

            raw = request(source["url"])

            parser = {
                "greenhouse": parse_greenhouse,
                "rss": parse_rss
            }[source["type"]]

            rows = parser(source, raw)

        deduplicated = {
            row["id"]: row
            for row in rows
        }

        rows = list(
            deduplicated.values()
        )

        return source, {
            "status": "SUCCESS",
            "observed_at": iso(),
            "items": rows
        }

    except Exception as exc:

        return source, {
            "status": "FAILED",
            "observed_at": iso(),
            "error_type": type(exc).__name__
        }

def refresh():

    client = redis_client()

    lock = client.lock(
        PREFIX + "collection-lock",
        timeout=900
    )

    acquired = False

    try:

        acquired = lock.acquire(
            blocking=False
        )

        if not acquired:
            return {"status": "ALREADY_RUNNING"}

        status = []

        with ThreadPoolExecutor(
            max_workers=4
        ) as pool:

            for source, result in pool.map(
                collect_source, SOURCES
            ):

                rows = result.pop("items", None)

                if rows is not None:

                    client.setex(
                        PREFIX + source["id"],
                        source["ttl"],
                        json.dumps(rows)
                    )

                    result["count"] = len(rows)

                status.append({
                    "source": source["id"],
                    "provider": source["provider"],
                    **result
                })

        client.setex(
            PREFIX + "status",
            172800,
            json.dumps(status)
        )

        counts = Counter()

        for row in status:
            counts[row["status"]] += 1

        return {
            "status": (
                "AVAILABLE"
                if counts["SUCCESS"]
                else "NO_SUCCESSFUL_SOURCES"
            ),
            "successful_sources":
                counts["SUCCESS"],
            "failed_sources":
                counts["FAILED"],
            "items_collected": sum(
                row.get("count", 0)
                for row in status
            ),
            "sources": status
        }

    finally:

        if acquired:
            try:
                lock.release()
            except Exception:
                pass

        client.close()

def browse(
    kind=None,
    domain=None,
    query="",
    location="",
    offset=0,
    limit=30,
    stage=None
):

    client = redis_client()

    try:

        values = client.mget([
            PREFIX + source["id"]
            for source in SOURCES
        ])

        rows = {}

        for raw in values:

            if raw is None:
                continue

            for row in json.loads(raw):

                key = (
                    row["kind"],
                    row["source_url"]
                )

                rows[key] = row

        status = client.get(
            PREFIX + "status"
        )

        statuses = (
            json.loads(status)
            if status else []
        )

    finally:
        client.close()

    items = list(rows.values())

    # Apply classification to older cached rows too.

    for row in items:

        row["location"] = normalize_location(
            row["location"]
        )

        if "career_stage" not in row:

            row["career_stage"] = career_stage(
                row["title"], row["kind"]
            )

        row.setdefault(
            "source_url_type", "posting"
        )

    all_counts = Counter(
        row["kind"] for row in items
        if row["career_stage"] != "experienced"
        and (
            row["kind"] not in ("job", "internship")
            or engineering_role(row["title"])
        )
    )

    query = query.casefold().strip()
    location = normalize_location(location).casefold().strip()

    filtered = []

    for row in items:

        if kind and row["kind"] != kind:
            continue

        # Students see fresher-friendly engineering roles only.
        if row["career_stage"] == "experienced":
            continue

        if row["kind"] in ("job", "internship") and not engineering_role(row["title"]):
            continue

        if stage == "fresher":
            if row["career_stage"] not in (
                "internship", "apprenticeship", "entry_level"
            ):
                continue

        elif stage and row["career_stage"] != stage:
            continue

        if domain and domain not in row["domains"]:
            continue

        # Every collected job is India-based (country_code IN), so "India"
        # must not hide rows whose location only names a city.
        india_row = row.get("country_code") == "IN"
        if location and not (location == "india" and india_row) and location not in (
            row["location"].casefold()
        ):
            continue

        searchable = " ".join([
            row["title"],
            row["provider"],
            row["location"],
            *row["domains"],
            *row.get("authors", []),
            row.get("venue", ""),
            row.get("publisher", ""),
            row.get("doi", "")
        ]).casefold()

        if query and query not in searchable:
            continue

        filtered.append(row)

    filtered.sort(
        key=lambda row: (
            row["source_date"] or
            row["observed_at"],
            row["id"]
        ),
        reverse=True
    )

    # Fresher roles first, newest first within each group.
    filtered.sort(key=lambda row: {
        "internship": 0,
        "entry_level": 0,
        "apprenticeship": 1,
        "unspecified": 2
    }.get(row["career_stage"], 3))

    return {

        "version": VERSION,

        "free_access": True,
        "payment_required": False,
        "production_approved": False,

        "status": (
            "AVAILABLE" if items
            else "NO_CURRENT_EVIDENCE"
        ),

        "domains": list(DOMAINS),

        "counts": dict(all_counts),

        "career_stages": list(STAGES),

        "configured_sources": len(SOURCES),

        "total": len(filtered),

        "items": filtered[
            offset:offset + limit
        ],

        "successful_sources": sum(
            row["status"] == "SUCCESS"
            for row in statuses
        ),

        "cached_sources": sum(
            row["status"] == "CACHED"
            for row in statuses
        ),

        "failed_sources": sum(
            row["status"] == "FAILED"
            for row in statuses
        ),

        "last_collection": max(
            (
                row["observed_at"]
                for row in statuses
            ),
            default=None
        ),

        "notice": (
            "Listings reflect the last successful "
            "collection. Confirm availability on "
            "the employer website. Updated dates "
            "are not necessarily posting dates."
        )
    }

if __name__ == "__main__":

    result = refresh()

    print(json.dumps(
        result, indent=2
    ))

    if result["status"] != "AVAILABLE":
        raise SystemExit(2)
