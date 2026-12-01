
"""Indian career market and sampled employer skill evidence."""

import json
import re
import time
import hashlib

from collections import Counter, defaultdict, deque
from html.parser import HTMLParser
from urllib.parse import urlsplit
from datetime import datetime, timezone

from .pipeline import redis_client
from .opportunity_engine import PREFIX, SOURCES, request
from .india_opportunities import career_stage

KEY = PREFIX + "market:v54:"
SAMPLE_TTL = 604800
SAMPLE_LIMIT = 12

SKILLS = {
    "Python": r"\bpython\b",
    "Java": r"\bjava\b",
    "JavaScript": r"\bjavascript\b",
    "TypeScript": r"\btypescript\b",
    "C++": r"(?<!\w)c\+\+(?!\w)",
    "C#": r"(?<!\w)c#(?!\w)",
    "SQL": r"\bsql\b",
    "PostgreSQL": r"\bpostgres(?:ql)?\b",
    "React": r"\breact(?:\.js|js)?\b",
    "Node.js": r"\bnode\.?js\b",
    "Spring Boot": r"\bspring boot\b",
    "FastAPI": r"\bfastapi\b",
    "Linux": r"\blinux\b",
    "Git": r"\bgit\b",
    "Docker": r"\bdocker\b",
    "Kubernetes": r"\bkubernetes\b|\bk8s\b",
    "AWS": r"\baws\b|amazon web services",
    "Azure": r"\bazure\b",
    "Google Cloud": r"\bgcp\b|google cloud",
    "Terraform": r"\bterraform\b",
    "CI/CD": r"\bci\s*/\s*cd\b",
    "Machine Learning": r"\bmachine learning\b",
    "Deep Learning": r"\bdeep learning\b",
    "PyTorch": r"\bpytorch\b",
    "TensorFlow": r"\btensorflow\b",
    "LLMs": r"\bllms?\b|large language models?",
    "MATLAB": r"\bmatlab\b",
    "Simulink": r"\bsimulink\b",
    "AutoCAD": r"\bautocad\b",
    "SolidWorks": r"\bsolidworks\b",
    "CATIA": r"\bcatia\b",
    "ANSYS": r"\bansys\b",
    "Revit": r"\brevit\b",
    "Civil 3D": r"\bcivil 3d\b",
    "STAAD.Pro": r"\bstaad(?:\.?pro)?\b",
    "ETABS": r"\betabs\b",
    "BIM": r"\bbim\b|building information model",
    "GIS": r"\bgis\b|geographic information system",
    "PLC": r"\bplcs?\b|programmable logic controller",
    "SCADA": r"\bscada\b",
    "Verilog": r"\bverilog\b",
    "SystemVerilog": r"\bsystemverilog\b",
    "VHDL": r"\bvhdl\b",
    "FPGA": r"\bfpgas?\b",
    "ASIC": r"\basics?\b".replace("asics?", "asic(?:s)?"),
    "RTL": r"\brtl\b",
    "UVM": r"\buvm\b",
    "Embedded C": r"\bembedded c\b",
    "RTOS": r"\brtos\b",
    "AUTOSAR": r"\bautosar\b",
    "CAN bus": r"\bcan bus\b|\bcan protocol\b",
    "PCB design": r"\bpcb design\b",
    "Power electronics": r"\bpower electronics\b",
    "Finite element analysis": r"\bfea\b|finite element analysis",
    "CFD": r"\bcfd\b|computational fluid dynamics",
    "GD&T": r"\bgd\s*&\s*t\b",
    "Six Sigma": r"\bsix sigma\b",
    "GMP": r"\bgmp\b|good manufacturing practice",
    "HPLC": r"\bhplc\b",
    "PCR": r"\bpcr\b|polymerase chain reaction",
    "Bioinformatics": r"\bbioinformatics\b",
    "SIEM": r"\bsiem\b",
    "Penetration testing": r"\bpenetration testing\b",
    "Network security": r"\bnetwork security\b",
    "ROS": r"\bros2?\b|robot operating system"
}

class TextParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)

def plain(value):
    parser = TextParser()
    parser.feed(str(value or "")[:200000])
    return " ".join(parser.parts)

def extract(text):
    return sorted(
        name for name, pattern in SKILLS.items()
        if re.search(pattern, text, re.I)
    )

def iso():
    return datetime.now(timezone.utc).isoformat()

def india_rows(client):
    values = client.mget([
        PREFIX + source["id"]
        for source in SOURCES
    ])

    unique = {}

    for raw in values:
        if not raw:
            continue

        for row in json.loads(raw):
            if row["kind"] not in ("job", "internship"):
                continue

            if not (
                row.get("country_code") == "IN"
                or re.search(
                    r"\bindia\b",
                    row.get("location", ""), re.I
                )
            ):
                continue

            row["career_stage"] = row.get(
                "career_stage"
            ) or career_stage(row["title"], row["kind"])

            unique[row["source_url"]] = row

    return list(unique.values())

def sample_key(row):
    signature = row["id"] + "|" + str(row.get("source_date"))
    return KEY + hashlib.sha256(signature.encode()).hexdigest()

def eligible_reference(row):
    value = row.get("source_record_url", "")

    try:
        parsed = urlsplit(value)
        return (
            parsed.scheme == "https"
            and parsed.netloc == "api.smartrecruiters.com"
            and not parsed.query
            and not parsed.fragment
            and bool(re.fullmatch(
                r"/v1/companies/[A-Za-z0-9_-]+/postings/[A-Za-z0-9_-]+",
                parsed.path
            ))
        )
    except ValueError:
        return False

def refresh_skill_sample():
    client = redis_client()
    lock = client.lock(KEY + "lock", timeout=600)
    acquired = False

    try:
        acquired = lock.acquire(blocking=False)
        if not acquired:
            return {"status": "ALREADY_RUNNING"}

        rows = [
            row for row in india_rows(client)
            if eligible_reference(row)
        ]

        keys = [sample_key(row) for row in rows]
        cached = client.mget(keys) if keys else []

        priority = {
            "internship": 0,
            "apprenticeship": 1,
            "entry_level": 2,
            "unspecified": 3,
            "experienced": 4
        }

        pending = [
            row for row, raw in zip(rows, cached)
            if raw is None
        ]

        pending.sort(key=lambda row: (
            priority.get(row["career_stage"], 5),
            row["id"]
        ))

        groups = defaultdict(deque)

        for row in pending:
            groups[row["provider"]].append(row)

        # Round-robin employer sampling.
        chosen = []

        while len(chosen) < SAMPLE_LIMIT:
            added = False
            for group in groups.values():
                if group and len(chosen) < SAMPLE_LIMIT:
                    chosen.append(group.popleft())
                    added = True
            if not added:
                break

        success, failed = 0, 0

        for row in chosen:
            try:
                detail = json.loads(
                    request(row["source_record_url"])
                )

                sections = (
                    detail.get("jobAd", {}).get("sections", {})
                )

                qualifications = plain(
                    (sections.get("qualifications") or {}).get("text")
                )

                description = plain(
                    (sections.get("jobDescription") or {}).get("text")
                )

                if not qualifications.strip() and not description.strip():
                    raise ValueError("No usable job text")

                result = {
                    "status": "SUCCESS",
                    "observed_at": iso(),
                    "qualification_skills": extract(qualifications),
                    "description_skills": extract(description)
                }

                client.setex(
                    sample_key(row),
                    SAMPLE_TTL,
                    json.dumps(result)
                )

                success += 1

            except Exception:
                client.setex(
                    sample_key(row),
                    21600,
                    json.dumps({"status": "FAILED"})
                )
                failed += 1

            time.sleep(1)

        return {
            "status": "COMPLETE",
            "eligible_jobs": len(rows),
            "attempted": len(chosen),
            "successful": success,
            "failed": failed
        }

    finally:
        if acquired:
            try:
                lock.release()
            except Exception:
                pass
        client.close()

def market_summary(domain=None):
    client = redis_client()

    try:
        rows = india_rows(client)

        if domain:
            rows = [
                row for row in rows
                if domain in row.get("domains", [])
            ]

        eligible = [
            row for row in rows
            if eligible_reference(row)
        ]

        keys = [sample_key(row) for row in eligible]
        samples = client.mget(keys) if keys else []

    finally:
        client.close()

    employers = Counter(row["provider"] for row in rows)
    stages = Counter(row["career_stage"] for row in rows)
    locations = Counter(
        row["location"] for row in rows if row.get("location")
    )

    skills = Counter()
    qualifications = Counter()
    evidence = defaultdict(list)

    sample_n = 0
    sample_employers = set()

    for row, raw in zip(eligible, samples):
        if not raw:
            continue

        sample = json.loads(raw)

        if sample["status"] != "SUCCESS":
            continue

        sample_n += 1
        sample_employers.add(row["provider"])

        required = set(sample["qualification_skills"])
        mentioned = required | set(sample["description_skills"])

        skills.update(mentioned)
        qualifications.update(required)

        for skill in mentioned:
            if len(evidence[skill]) < 3:
                evidence[skill].append({
                    "title": row["title"],
                    "provider": row["provider"],
                    "source_url": row["source_url"],
                    "observed_at": sample["observed_at"]
                })

    return {
        "free_access": True,
        "payment_required": False,
        "scope": "INDIA",
        "domain": domain,
        "listings": len(rows),
        "employer_count": len(employers),
        "career_stages": dict(stages),
        "top_employers": [
            {"name": name, "count": count}
            for name, count in employers.most_common(10)
        ],
        "top_locations": [
            {"name": name, "count": count}
            for name, count in locations.most_common(10)
        ],
        "skill_sample_size": sample_n,
        "skill_sample_employers": len(sample_employers),
        "eligible_detail_listings": len(eligible),
        "skills": [
            {
                "name": name,
                "mentions": count,
                "qualification_mentions": qualifications[name],
                "evidence": evidence[name]
            }
            for name, count in skills.most_common(20)
        ],
        "salary_status": "NO_VERIFIED_SALARY_DATA",
        "production_approved": False,
        "notice": (
            "Observed listings and sampled skill mentions "
            "are not national employment statistics. "
            "Skill mentions do not establish mandatory "
            "requirements or future demand."
        )
    }

if __name__ == "__main__":
    print(json.dumps(refresh_skill_sample(), indent=2))
