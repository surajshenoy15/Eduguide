
"""India-focused public employer posting intelligence."""

import json
import re

from urllib.parse import urlencode, urlsplit, quote

EMPLOYERS = (
    ("Bosch", "RobertBosch"),
    ("AECOM", "AECOM2"),
    ("Ramboll", "Ramboll3"),
    ("Renesas Electronics", "RenesasElectronics"),
    ("Eurofins", "Eurofins")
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

    title = str(title or "").casefold()

    experience = re.sub(
        r"[_-]+",
        " ",
        label(experience).casefold()
    )

    employment = label(employment).casefold()

    if kind == "news":
        return "unspecified"

    if (
        kind == "internship"
        or re.search(
            r"\bintern(ship)?\b|\bco-op\b",
            title + " " + employment
        )
        or "internship" in experience
    ):
        return "internship"

    if re.search(
        r"\bapprentice(ship)?\b",
        title + " " + employment
    ):
        return "apprenticeship"

    if re.search(
        r"\b(senior|principal|staff|lead|director|manager)\b",
        title
    ) or re.search(
        r"mid senior|director|executive",
        experience
    ):
        return "experienced"

    if re.search(
        r"\bentry level\b",
        experience
    ) or re.search(
        r"\bgraduate engineer\b|"
        r"\bgraduate trainee\b|"
        r"\bnew grad(uate)?\b|"
        r"\bfresher\b|"
        r"\bentry[- ]level\b|"
        r"\bgraduate program(me)?\b",
        title
    ):
        return "entry_level"

    return "unspecified"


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

    # Fetch direct employer posting links for a bounded
    # subset, prioritizing student and graduate roles.
    # Other records retain the official API reference.

    priority = {
        "internship": 0,
        "apprenticeship": 1,
        "entry_level": 2,
        "unspecified": 3,
        "experienced": 4
    }

    pending = sorted(
        (
            row for row in results
            if row["source_url_type"] == "source_record"
        ),
        key=lambda row: priority[row["career_stage"]]
    )

    for row in pending[:4]:

        try:

            detail = json.loads(
                request(row["source_record_url"])
            )

            direct = safe_url(
                detail.get("postingUrl")
            )

            if direct:

                row["source_url"] = direct
                row["source_url_type"] = "posting"

        except Exception:

            # A failed detail request must not fabricate
            # an application link or invalidate the board.
            pass

    return results
