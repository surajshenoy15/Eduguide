"""Fresher-focused engineering jobs and internships in India.

Sources are official employer job-board APIs (Greenhouse, Lever) filtered to
Indian locations, plus the Adzuna India search API when keys are configured.
Every posting is classified by career stage; roles that ask for 2+ years of
experience or carry senior titles are tagged "experienced" and hidden from
students.
"""
import html
import json
import re
from urllib.parse import urlencode

from app.core.config import get_settings

INDIA = re.compile(
    r"\bindia\b|bengaluru|bangalore|hyderabad|pune|chennai|mumbai|gurgaon|gurugram|noida|"
    r"new delhi|\bdelhi\b|kolkata|ahmedabad|kochi|mysuru|mysore|coimbatore|mangalore|mangaluru|"
    r"hubli|belgaum|belagavi|jaipur|chandigarh|trivandrum|thiruvananthapuram|indore|vadodara",
    re.I,
)

# Employers with active India engineering hiring on public board APIs.
GREENHOUSE_BOARDS = (
    ("Razorpay", "razorpaysoftwareprivatelimited"),
    ("Groww", "groww"),
    ("HackerRank", "hackerrank"),
    ("Rubrik", "rubrik"),
    ("MongoDB", "mongodb"),
    ("Okta", "okta"),
    ("Zscaler", "zscaler"),
    ("Stripe", "stripe"),
    ("Pure Storage", "purestorage"),
    ("Twilio", "twilio"),
    ("Elastic", "elastic"),
    ("Netskope", "netskope"),
    ("Sumo Logic", "sumologic"),
    ("Druva", "druva"),
    ("GitLab", "gitlab"),
    ("Databricks", "databricks"),
)
LEVER_BOARDS = (
    ("Paytm", "paytm"),
    ("Zeta", "zeta"),
    ("FamPay", "fampay"),
    ("CRED", "cred"),
)

# Searches run against Adzuna India; each is a fresher-oriented query.
ADZUNA_QUERIES = (
    ("job", "fresher engineer"),
    ("job", "graduate engineer trainee"),
    ("job", "junior software developer"),
    ("job", "entry level engineer"),
    ("job", "associate software engineer"),
    ("internship", "engineering intern"),
    ("internship", "software intern"),
)

SENIOR_TITLE = re.compile(
    r"\b(senior|sr\.?|principal|staff|leads?|leader|directors?|managers?|heads?|architects?|vp|vice president|"
    r"chief|expert|consultant|ii|iii|iv|sde[- ]?(2|3)|l[4-9]|mts\s*(2|3)|specialist\s*(2|3)|"
    r"in[- ]?charge|supervisors?|superintendent|foreman|experienced)\b",
    re.I,
)
FRESHER_TITLE = re.compile(
    r"\b(graduate|fresher|freshers|trainee|new grad|entry[- ]level|junior|jr\.?|associate|campus|"
    r"early career|university|apprentice|sde[- ]?1|engineer\s*i|engineer\s*1|get)\b",
    re.I,
)
FRESHER_TEXT = re.compile(
    r"\bfreshers?\b|recent graduates?|new grads?|0\s*(?:-|–|to)\s*[12]\s*(?:years|yrs)|"
    r"\b20(?:25|26|27)\s*(?:batch|pass[- ]?outs?|graduates?)\b|no prior experience|entry[- ]level",
    re.I,
)
ENGINEERING_TITLE = re.compile(
    r"engineer|engineering|developer|\bsde\b|software|programmer|technical|technician|scientist|"
    r"research|\bdata\b|machine learning|\bml\b|\bai\b|devops|cloud|cyber|security engineer|\bqa\b|"
    r"\btest|firmware|hardware|embedded|vlsi|asic|\brtl\b|verification|\bcad\b|\bbim\b|civil|"
    r"mechanical|electrical|electronics|structural|automation|robotics|network|\bsre\b|"
    r"site reliability|full.?stack|front.?end|back.?end|android|\bios\b|web|mobile|graduate trainee|"
    r"\bget\b|apprentice|design engineer|quality|manufacturing|process|production|maintenance|"
    r"laboratory|\blab\b|chemist|analytics",
    re.I,
)


NON_ENGINEERING_TITLE = re.compile(
    r"\b(writer|content|copywriter|sales|marketing|recruit\w*|talent acquisition|human resources|hr|"
    r"accountant|accounts|finance|legal|customer support|customer service|business development)\b",
    re.I,
)


def engineering_role(title):
    title = re.sub(r"[_/|]+", " ", str(title or ""))
    return bool(ENGINEERING_TITLE.search(title)) and not NON_ENGINEERING_TITLE.search(title)


YEARS = re.compile(r"(\d{1,2})\s*\+?\s*(?:(?:-|–|to|/)\s*\d{1,2}\s*\+?\s*)?(?:years?|yrs?)\b"
                   r"(?![\s-]*(?:degree|program|programme|course|b\.?\s?tech|bachelor|diploma|integrated))", re.I)
# Wording that asks for prior professional experience without stating years.
EXPERIENCED_TEXT = re.compile(
    r"proven (?:experience|knowledge|track record)|extensive experience|significant experience|"
    r"strong (?:professional |industry |hands-on )?experience|solid experience|seasoned|"
    r"(?:seeking|looking for|hiring) an? (?:[\w-]+ ){0,4}experienced",
    re.I,
)
CLEAR_FRESHER_TITLE = re.compile(r"\b(graduate|fresher|trainee|new grad|intern|apprentice|campus)\b", re.I)
TAGS = re.compile(r"<[^>]+>")


def plain(value, limit=20000):
    text = html.unescape(str(value or ""))
    text = TAGS.sub(" ", html.unescape(text))
    return " ".join(text.split())[:limit]


def min_years(text):
    """Smallest experience requirement mentioned near the word 'experience'."""
    found = []
    for m in YEARS.finditer(text):
        window = text[max(0, m.start() - 90): m.end() + 90].lower()
        if "experience" in window or "exp" in window:
            found.append(int(m.group(1)))
    return min(found) if found else None


def fresher_stage(title, kind, text="", employment="", experience_label=""):
    title = re.sub(r"[_/|]+", " ", str(title or ""))
    blob = " ".join((title, employment, experience_label))
    if kind == "internship" or re.search(r"\bintern(ship)?s?\b|\bco-op\b", blob, re.I) \
            or "internship" in experience_label.lower():
        return "internship"
    if re.search(r"\bapprentice(ship)?\b", blob, re.I):
        return "apprenticeship"
    if SENIOR_TITLE.search(title) or re.search(r"mid[ _-]?senior|director|executive", experience_label, re.I):
        return "experienced"
    years = min_years(text) if text else None
    # Freshers have no work experience: any required minimum of 1+ year rules the role out.
    if years is not None and years >= 1:
        return "experienced"
    if text and EXPERIENCED_TEXT.search(text) and not CLEAR_FRESHER_TITLE.search(title):
        return "experienced"
    if FRESHER_TITLE.search(title) or FRESHER_TEXT.search(text or "") \
            or re.search(r"entry", experience_label, re.I) or years == 0:
        return "entry_level"
    return "unspecified"


def in_india(location):
    return bool(INDIA.search(str(location or "")))


def kind_of(title, extra=""):
    return "internship" if re.search(r"\bintern(ship)?s?\b|\bco-op\b", f"{title} {extra}", re.I) else "job"


def greenhouse_sources():
    return [{
        "id": "greenhouse-" + board,
        "provider": company,
        "type": "greenhouse",
        "url": f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true",
        "career_page": f"https://boards.greenhouse.io/{board}",
        "ttl": 21600,
    } for company, board in GREENHOUSE_BOARDS]


def lever_sources():
    return [{
        "id": "lever-" + board,
        "provider": company,
        "type": "lever",
        "url": f"https://api.lever.co/v0/postings/{board}?mode=json",
        "career_page": f"https://jobs.lever.co/{board}",
        "ttl": 21600,
    } for company, board in LEVER_BOARDS]


def adzuna_sources():
    settings = get_settings()
    if not (settings.adzuna_app_id and settings.adzuna_app_key):
        return []
    return [{
        "id": "adzuna-in-fresher",
        "provider": "Adzuna India",
        "type": "adzuna",
        "url": "https://api.adzuna.com/v1/api/jobs/in/search/1",
        "ttl": 10800,
    }]


def _finish(row, stage, extra=None):
    row.update({"country_code": "IN", "career_stage": stage, **(extra or {})})
    return row


def parse_greenhouse(source, raw, item, source_date):
    results = []
    for job in json.loads(raw)["jobs"]:
        location = (job.get("location") or {}).get("name", "")
        if not in_india(location):
            continue
        title = job.get("title", "")
        text = plain(job.get("content"))
        kind = kind_of(title)
        row = item(source, title, job.get("absolute_url"), kind, location=location,
                   date=source_date(job.get("updated_at")), date_type="updated",
                   identifier=job.get("id"), context=text[:400])
        if row:
            results.append(_finish(row, fresher_stage(title, kind, text),
                                   {"career_page": source.get("career_page")}))
    return results


def parse_lever(source, raw, item, source_date):
    results = []
    for job in json.loads(raw):
        cats = job.get("categories") or {}
        location = " / ".join(cats.get("allLocations") or [cats.get("location", "")])
        if not in_india(location) and str(job.get("country", "")).upper() != "IN":
            continue
        title = job.get("text", "")
        commitment = str(cats.get("commitment", ""))
        text = plain(" ".join(str(job.get(k) or "") for k in ("descriptionPlain", "additionalPlain"))
                     + " " + " ".join(plain(l.get("content")) for l in job.get("lists") or []))
        kind = kind_of(title, commitment)
        created = job.get("createdAt")
        date = None
        if isinstance(created, (int, float)):
            from datetime import datetime, timezone
            date = datetime.fromtimestamp(created / 1000, timezone.utc).isoformat()
        row = item(source, title, job.get("hostedUrl"), kind, location=location or "India",
                   date=date, date_type="published" if date else None,
                   identifier=job.get("id"), context=f"{cats.get('team', '')} {cats.get('department', '')} {text[:300]}")
        if row:
            results.append(_finish(row, fresher_stage(title, kind, text, commitment),
                                   {"employment_type": commitment or None, "career_page": source.get("career_page")}))
    return results


def collect_adzuna(source, request, item, source_date):
    settings = get_settings()
    results = []
    for kind_hint, what in ADZUNA_QUERIES:
        query = urlencode({
            "app_id": settings.adzuna_app_id, "app_key": settings.adzuna_app_key,
            "what": what, "results_per_page": 50, "max_days_old": 30,
            "sort_by": "date", "content-type": "application/json",
        })
        payload = json.loads(request(source["url"] + "?" + query))
        for job in payload.get("results", []):
            title = plain(job.get("title"), 300)
            text = plain(job.get("description"), 2000)
            kind = "internship" if kind_hint == "internship" or kind_of(title) == "internship" else "job"
            company = (job.get("company") or {}).get("display_name") or "Employer"
            location = (job.get("location") or {}).get("display_name") or "India"
            row = item({**source, "provider": company}, title, job.get("redirect_url"), kind,
                       location=location, date=source_date(job.get("created")), date_type="published",
                       identifier=job.get("id"), context=text[:400])
            if row:
                results.append(_finish(row, fresher_stage(title, kind, text, str(job.get("contract_time") or "")),
                                       {"via": "Adzuna"}))
    return results
