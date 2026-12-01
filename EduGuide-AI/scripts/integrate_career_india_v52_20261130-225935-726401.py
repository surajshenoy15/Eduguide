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

    records = json.loads(
        manifest.read_text(encoding="utf-8")
    )

    for name, record in records.items():

        path = root / name

        actual = (
            sha(path.read_bytes())
            if path.exists() else None
        )

        if actual == record["before"]:
            continue

        assert actual == record["after"], name

        if record["before"] is None:
            path.unlink()
        else:
            path.write_bytes(
                (out / "backups" / name).read_bytes()
            )

    print("V52_ROLLBACK: PASS")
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
        entry.split("=", 1)
        for entry in info["Config"]["Env"]
        if "=" in entry
    )

# ==========================================
# 1. Existing runtime safeguards
# ==========================================

info = inspect(api)
scheduler = inspect(worker)
env = environment(info)

for key, expected in {
    "ENVIRONMENT": "staging",
    "ADMISSION_MODE": "real",
    "CAREER_INTELLIGENCE_MODE": "live",
    "PAYMENT_MODE": "simulation",
    "EMAIL_MODE": "simulation",
    "ALLOW_SYNTHETIC_DATA": "false"
}.items():

    assert env.get(key) == expected, key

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
        "Unexpected source anchor", old[:180]
    )

    return source.replace(old, new)

base = "backend/app/features/career/"

# ==========================================
# 2. India-specific employer collector
# ==========================================

name = base + "india_opportunities.py"

assert not (root / name).exists()

changes[name] = r'''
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
'''

# ==========================================
# 3. Extend the existing collection engine
# ==========================================

name = base + "opportunity_engine.py"
source = read(name)

source = replace(
    source,
    "def now():",
    """from .india_opportunities import (
    INDIA_SOURCES,
    STAGES,
    career_stage,
    collect_india,
    normalize_location
)

SOURCES.extend(INDIA_SOURCES)


def now():"""
)

source = replace(
    source,
    '    identifier=None\n):',
    '    identifier=None, context=""\n):'
)

source = replace(
    source,
    "    domains = classify(title)",
    '    domains = classify(title + " " + context)'
)

source = replace(
    source,
    '            r"engineer|technical|developer|scientist",\n'
    '            title,',
    '            r"engineer|technical|technician|developer|'
    'scientist|laboratory|research|graduate trainee|'
    'apprentice|\\\\bbim\\\\b",\n'
    '            title + " " + context,'
)

source = replace(
    source,
    '        "location": clean(location),',
    '        "location": clean(normalize_location(location)),'
)

source = replace(
    source,
    '''        raw = request(source["url"])

        parser = {
            "greenhouse": parse_greenhouse,
            "lever": parse_lever,
            "rss": parse_rss
        }[source["type"]]

        rows = parser(source, raw)''',
    '''        if source["type"] == "smartrecruiters":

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
                "lever": parse_lever,
                "rss": parse_rss
            }[source["type"]]

            rows = parser(source, raw)'''
)

source = replace(
    source,
    "    offset=0,\n    limit=30\n):",
    "    offset=0,\n    limit=30,\n    stage=None\n):"
)

source = replace(
    source,
    "    items = list(rows.values())",
    '''    items = list(rows.values())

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
        )'''
)

source = replace(
    source,
    "    location = location.casefold().strip()",
    "    location = normalize_location(location).casefold().strip()"
)

source = replace(
    source,
    '        if domain and domain not in row["domains"]:',
    '''        if stage and row["career_stage"] != stage:
            continue

        if domain and domain not in row["domains"]:'''
)

source = replace(
    source,
    '        "counts": dict(all_counts),',
    '''        "counts": dict(all_counts),

        "career_stages": list(STAGES),

        "configured_sources": len(SOURCES),'''
)

changes[name] = source

# ==========================================
# 4. Add career-stage API filtering
# ==========================================

name = base + "routes.py"
source = read(name)

start = source.index(
    '@router.get("/career/opportunities")'
)

original = source[:start]
section = source[start:]

section = replace(
    section,
    '    offset: int = Query(default=0, ge=0, le=100000),',
    '''    stage: Literal[
        "internship",
        "apprenticeship",
        "entry_level",
        "experienced",
        "unspecified"
    ] | None = None,
    offset: int = Query(default=0, ge=0, le=100000),'''
)

section = replace(
    section,
    "            location=location,\n            offset=offset,",
    "            location=location,\n            stage=stage,\n"
    "            offset=offset,"
)

changes[name] = original + section

# ==========================================
# 5. Add filters to existing dashboard
# ==========================================

name = "frontend/src/components/CareerOpportunities.jsx"
source = read(name)

source = replace(
    source,
    " const [location,setLocation]=useState('')",
    """ const [location,setLocation]=useState('India')
 const [stage,setStage]=useState('')"""
)

source = replace(
    source,
    "  if(domain)params.set('domain',domain)",
    """  if(domain)params.set('domain',domain)
  if(stage&&kind!=='news')params.set('stage',stage)"""
)

source = replace(
    source,
    " },[kind,domain,query,location,page,reload])",
    " },[kind,domain,query,location,stage,page,reload])"
)

source = replace(
    source,
    "onClick={()=>filter(setKind,value)}",
    """onClick={()=>{
      setStage('')
      filter(setKind,value)
     }}"""
)

source = replace(
    source,
    "   {kind!=='news'&&<label>\n    Location",
    """   {kind!=='news'&&<label>
    Career stage
    <select className="input" value={stage}
     onChange={e=>filter(setStage,e.target.value)}>
     <option value="">All experience levels</option>
     <option value="entry_level">Entry-level / graduate</option>
     <option value="apprenticeship">Apprenticeship</option>
     <option value="internship">Internship</option>
     <option value="experienced">Experienced</option>
     <option value="unspecified">Not specified</option>
    </select>
   </label>}

   {kind!=='news'&&<label>
    Location"""
)

source = replace(
    source,
    "      <strong>{item.provider}</strong>",
    """      <strong>{item.provider}</strong>

      {item.kind!=='news'&&<small>
       {{
        internship:'Internship',
        apprenticeship:'Apprenticeship',
        entry_level:'Entry-level / graduate',
        experienced:'Experienced',
        unspecified:'Experience level not specified'
       }[item.career_stage]||'Experience level not specified'}
      </small>}"""
)

source = replace(
    source,
    "? 'Read original article'",
    "? 'Read original article'"
) if "? 'Read original article'" in source else source

source = replace(
    source,
    "?\'Read original article\':\'View official listing\'",
    """?'Read original article':
         item.source_url_type==='source_record'
          ?'View official source record':'View official listing'"""
)

source = replace(
    source,
    "      </a>\n\n     </article>",
    """      </a>

      {item.career_page&&
       item.source_url_type==='source_record'&&
       <a className="eg-source-link"
        href={item.career_page}
        target="_blank"
        rel="noopener noreferrer">
        Employer careers page <ExternalLink size={14}/>
       </a>}

     </article>"""
)

changes[name] = source

# ==========================================
# 6. Backup and install safely
# ==========================================

records = {}

for name, source in changes.items():

    if name.endswith(".py"):
        compile(source, name, "exec")

    path = root / name

    before = (
        path.read_bytes()
        if path.exists() else None
    )

    after = source.encode("utf-8")

    if before is not None:

        backup = out / "backups" / name

        backup.parent.mkdir(
            parents=True,
            exist_ok=True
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

    path = root / name

    path.write_bytes(
        source.encode("utf-8")
    )

    print("UPDATED:", name)

print("CAREER_INDIA_V52_SOURCE: PASS")
print("ADMISSION_ENGINE_MODIFIED: NO")
print("DATABASE_MIGRATION: NOT_REQUIRED")
