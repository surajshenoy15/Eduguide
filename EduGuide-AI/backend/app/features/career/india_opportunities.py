
"""India-focused public employer posting intelligence."""

import json
import re

from urllib.parse import urlencode, urlsplit, quote

EMPLOYERS = (
    ("Bosch", "BoschGroup"),
    ("Continental", "Continental"),
    ("AECOM", "AECOM2"),
    ("Ramboll", "Ramboll3"),
    ("Renesas Electronics", "RenesasElectronics"),
    ("Eurofins", "Eurofins"),
    ("ServiceNow", "ServiceNow"),
    ("Experian", "Experian")
)

INDIA_SOURCES = [
    {
        "id": "smartrecruiters-" + board.lower(),
        "provider": name,
        "board": board,
        "type": "smartrecruiters",
        "url": (
            "https://api.smartrecruiters.com/v1/companies/"
            + board + "/postings"
        ),
        "career_page": (
            "https://careers.smartrecruiters.com/" + board
        ),
        "ttl": 21600
    }
    for name, board in EMPLOYERS
]

STAGES = (
    "internship",
    "apprenticeship",
    "entry_level",
    "experienced",
    "unspecified"
)

def normalize_location(value):

    return re.sub(
        r"\bBangalore\b",
        "Bengaluru",
        str(value or ""),
        flags=re.I
    )

def label(value):

    if isinstance(value, dict):

        return " ".join(
            str(value.get(key) or "")
            for key in ("id", "label")
        )

    return str(value or "")

def career_stage(title, kind, experience="", employment=""):
    from .fresher_sources import fresher_stage
    return fresher_stage(
        title, kind, "",
        label(employment), re.sub(r"[_-]+", " ", label(experience))
    )


def collect_india(source, request, item, source_date, safe_url):

    postings = []
    seen = set()
    offset = 0

    # Bounded pagination. Never silently truncate a large
    # board and describe its partial result as complete.

    for attempt in range(10):

        url = source["url"] + "?" + urlencode({
            "country": "in",
            "destination": "PUBLIC",
            "limit": 100,
            "offset": offset
        })

        payload = json.loads(request(url))

        entries = payload["content"]

        if not isinstance(entries, list):
            raise ValueError("Invalid posting response")

        total = int(payload["totalFound"])

        if total > 1000:
            raise ValueError("Board exceeds pagination limit")

        for entry in entries:

            identity = str(entry.get("id") or "")

            if identity and identity not in seen:

                seen.add(identity)
                postings.append(entry)

        offset += len(entries)

        if offset >= total:
            break

        if not entries:
            raise ValueError("Incomplete pagination")

    else:
        raise ValueError("Pagination did not complete")

    results = []

    for posting in postings:

        location = posting.get("location") or {}

        country = str(
            location.get("country") or ""
        ).casefold()

        # Confirm India from each posting rather than
        # trusting the query filter alone.

        if country not in ("in", "india"):
            continue

        place = ", ".join(
            dict.fromkeys(
                str(value).strip()
                for value in (
                    location.get("city"),
                    location.get("region"),
                    "India"
                )
                if value
            )
        )

        title = posting.get("name", "")

        employment = label(
            posting.get("typeOfEmployment")
        )

        experience = label(
            posting.get("experienceLevel")
        )

        function = label(
            posting.get("function")
        )

        kind = (
            "internship"
            if re.search(
                r"\bintern(ship)?\b|\bco-op\b",
                title + " " + employment,
                re.I
            )
            else "job"
        )

        # Reject clearly unrelated business vacancies.

        context = " ".join((
            title,
            function,
            label(posting.get("department"))
        ))

        if not re.search(
            r"engineer|technical|technician|"
            r"developer|scientist|research|"
            r"software|laboratory|\bbim\b|"
            r"semiconductor|firmware|"
            r"structural|electrical|mechanical|"
            r"graduate trainee|apprentice",
            context,
            re.I
        ):
            continue

        pid = str(posting["id"])

        reference = (
            source["url"] + "/" + quote(pid, safe="")
        )

        listing = safe_url(
            posting.get("postingUrl")
        )

        row = item(
            source,
            title,
            listing or reference,
            kind,
            location=normalize_location(place),
            date=source_date(
                posting.get("releasedDate")
            ),
            date_type="published",
            identifier=pid,
            context=function
        )

        if row is None:
            continue

        row.update({
            "country_code": "IN",
            "career_stage": career_stage(
                title, kind, experience, employment
            ),
            "experience_label": experience.strip() or None,
            "employment_type": employment.strip() or None,
            "career_page": source["career_page"],
            "source_record_url": reference,
            "source_url_type": (
                "posting" if listing else "source_record"
            )
        })

        results.append(row)

    verify_with_descriptions(
        [row for row in results if row["career_stage"] != "experienced"],
        request, safe_url
    )

    return results


DETAIL_LIMIT = 300      # per board, per refresh
DETAIL_WORKERS = 8


def posting_text(detail):
    """Job description + qualifications from a SmartRecruiters posting."""
    from .fresher_sources import plain

    sections = ((detail.get("jobAd") or {}).get("sections") or {})
    return plain(" ".join(
        str((sections.get(key) or {}).get("text") or "")
        for key in ("jobDescription", "qualifications", "additionalInformation")
    ))


def verify_with_descriptions(rows, request, safe_url):
    """Re-classify each posting from its full description.

    The board's own experienceLevel tag is often wrong (a "Structural
    Engineer" tagged entry level that asks for 6-10 years), so a role only
    counts as fresher-suitable when its description agrees. Postings whose
    description can't be read lose the employer's tag and fall back to the
    title alone.
    """
    from concurrent.futures import ThreadPoolExecutor
    from .fresher_sources import fresher_stage

    def fetch(row):
        try:
            return row, json.loads(request(row["source_record_url"]))
        except Exception:
            return row, None

    checked = rows[:DETAIL_LIMIT]
    with ThreadPoolExecutor(max_workers=DETAIL_WORKERS) as pool:
        for row, detail in pool.map(fetch, checked):
            if detail is None:
                row["career_stage"] = fresher_stage(
                    row["title"], row["kind"], "", row.get("employment_type") or ""
                )
                row["experience_verified"] = False
                continue

            text = posting_text(detail)
            row["career_stage"] = fresher_stage(
                row["title"], row["kind"], text,
                row.get("employment_type") or "",
                re.sub(r"[_-]+", " ", row.get("experience_label") or "")
            )
            row["experience_verified"] = bool(text)

            direct = safe_url(detail.get("postingUrl"))
            if direct and row["source_url_type"] == "source_record":
                row["source_url"] = direct
                row["source_url_type"] = "posting"

    for row in rows[DETAIL_LIMIT:]:
        row["career_stage"] = fresher_stage(
            row["title"], row["kind"], "", row.get("employment_type") or ""
        )
        row["experience_verified"] = False
