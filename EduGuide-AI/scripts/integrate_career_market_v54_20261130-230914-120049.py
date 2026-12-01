import sys
import json
import subprocess
import hashlib

from pathlib import Path
from urllib.parse import urlsplit

root, out = map(Path, sys.argv[1:3])
mode, api, worker = sys.argv[3:6]
manifest = out / "manifest.json"

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

if mode == "rollback":
    for name, entry in json.loads(
        manifest.read_text(encoding="utf-8")
    ).items():
        path = root / name
        actual = sha(path.read_bytes()) if path.exists() else None
        if actual == entry["before"]:
            continue
        assert actual == entry["after"], name
        if entry["before"] is None:
            path.unlink()
        else:
            path.write_bytes((out / "backups" / name).read_bytes())
    print("ROLLBACK: PASS")
    sys.exit(0)

def inspect(name):
    return json.loads(subprocess.check_output(
        ["docker", "inspect", name], encoding="utf-8"
    ))[0]

a, w = inspect(api), inspect(worker)

def environment(info):
    return dict(
        row.split("=", 1)
        for row in info["Config"]["Env"] if "=" in row
    )

env = environment(a)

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
assert a["State"]["Running"] and w["State"]["Running"]
assert environment(w)["REDIS_URL"] == env["REDIS_URL"]
assert w["Config"]["Labels"].get(
    "com.eduguide.role"
) == "career-refresh-v51"

print("ISOLATED_RUNTIME: PASS")

changes = {}
base = "backend/app/features/career/"

def read(name):
    return (root / name).read_text(encoding="utf-8-sig")

def replace(source, old, new):
    assert source.count(old) == 1, old
    return source.replace(old, new)

def create(name, source):
    assert not (root / name).exists(), name
    changes[name] = source

# ==========================================
# 1. Evidence-backed career market engine
# ==========================================

create(base + "career_market.py", r'''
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
''')

# ==========================================
# 2. Public career market API
# ==========================================

name = base + "routes.py"
source = read(name)

assert '"/career/market-intelligence"' not in source

source += '''

@router.get("/career/market-intelligence")
def career_market_intelligence(
    response: Response,
    domain: str | None = Query(default=None, max_length=100)
):
    from app.core.config import get_settings
    from .career_market import market_summary
    from .opportunity_engine import DOMAINS
    from redis.exceptions import RedisError

    response.headers["Cache-Control"] = "no-store"

    if not get_settings().real_staging:
        raise HTTPException(503, "Release review required")

    if domain is not None and domain not in DOMAINS:
        raise HTTPException(422, "Unknown engineering domain")

    try:
        return market_summary(domain)

    except RedisError:
        raise HTTPException(503, "Career evidence unavailable")
'''

changes[name] = source

# ==========================================
# 3. Reuse automatic research scheduler
# ==========================================

name = base + "opportunity_scheduler.py"
source = read(name)

source = replace(
    source,
    '            status = result.get("status")',
    '''            status = result.get("status")

            if status == "AVAILABLE":
                try:
                    from .career_market import refresh_skill_sample

                    skill_result = refresh_skill_sample()

                    log("SKILL_RESEARCH_COMPLETE", **skill_result)

                except Exception as skill_error:
                    log(
                        "SKILL_RESEARCH_ERROR",
                        error_type=type(skill_error).__name__
                    )'''
)

changes[name] = source

# ==========================================
# 4. Professional career market dashboard
# ==========================================

create("frontend/src/components/CareerMarket.jsx", r'''
import React,{useEffect,useState} from 'react'
import {ChartNoAxesCombined,BriefcaseBusiness,Code2} from 'lucide-react'
import {api} from '../lib/api'

export default function CareerMarket(){

 const [data,setData]=useState(null)
 const [error,setError]=useState(false)

 useEffect(()=>{
  let active=true

  api('/career/market-intelligence')
   .then(value=>{if(active)setData(value)})
   .catch(()=>{if(active)setError(true)})

  return ()=>{active=false}
 },[])

 return <section className="career-hub">
  <div className="career-hub-heading">
   <div>
    <span className="career-free-tag">INDIA CAREER INTELLIGENCE</span>
    <h2>Skills and hiring insights</h2>
    <p>Explore observed employer requirements and opportunities.</p>
   </div>
   <ChartNoAxesCombined size={28}/>
  </div>

  {error?<p>Market evidence is temporarily unavailable.</p>
   :!data?<p>Loading market evidence...</p>:<>

   <div className="career-hub-results">

    <article className="career-result-card">
     <BriefcaseBusiness size={22}/>
     <h3>{data.listings} Indian listings</h3>
     <p>Across {data.employer_count} represented employers</p>
     <strong>
      {data.career_stages.entry_level||0} entry-level listings
     </strong>
     <p>{data.career_stages.internship||0} internships</p>
    </article>

    <article className="career-result-card">
     <Code2 size={22}/>
     <h3>{data.skill_sample_size} job descriptions analyzed</h3>
     <p>Across {data.skill_sample_employers} employers</p>
     <small>
      Skill analysis uses a bounded, non-representative sample.
     </small>
    </article>

   </div>

   <h3 style={{marginTop:24}}>Employers in the collected inventory</h3>

   <div className="career-hub-results">
    {data.top_employers.map(row=>
     <article key={row.name} className="career-result-card">
      <strong>{row.name}</strong>
      <p>{row.count} collected listings</p>
     </article>
    )}
   </div>

   <h3 style={{marginTop:24}}>Technical skills mentioned</h3>

   {!data.skills.length&&
    <p>No qualification evidence has been collected yet.</p>}

   <div className="career-hub-results">
    {data.skills.map(skill=>
     <article className="career-result-card" key={skill.name}>
      <h3>{skill.name}</h3>
      <p>{skill.mentions} sampled listings mention this skill</p>

      <div role="img" aria-label={`${skill.mentions} skill mentions`}
       style={{
        height:8,background:'#e5eee8',borderRadius:6
       }}>
       <div style={{
        height:8,background:'#087a4c',borderRadius:6,
        width:`${100*skill.mentions/Math.max(1,data.skill_sample_size)}%`
       }}/>
      </div>

      <small>
       {skill.qualification_mentions} mentions in qualifications
      </small>

      {skill.evidence.map(row=>
       <a key={row.source_url}
        href={row.source_url}
        target="_blank"
        rel="noopener noreferrer"
        className="eg-source-link">
        {row.provider}: {row.title}
       </a>
      )}
     </article>
    )}
   </div>

   <p className="micro">{data.notice}</p>

  </>}
 </section>
}
''')

name = "frontend/src/pages/CareerIntelligence.jsx"
source = read(name)

assert "CareerMarket" not in source
assert source.count("<CareerOpportunities/>") == 1

changes[name] = (
    "import CareerMarket from '../components/CareerMarket'\n"
    + source.replace(
        "<CareerOpportunities/>",
        "<CareerMarket/>\n    <CareerOpportunities/>"
    )
)

# ==========================================
# 5. Validate and backup before installation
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
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_bytes(before)

    records[name] = {
        "before": sha(before) if before is not None else None,
        "after": sha(after)
    }

manifest.write_text(
    json.dumps(records, indent=2), encoding="utf-8"
)

for name, source in changes.items():
    (root / name).write_bytes(source.encode("utf-8"))
    print("UPDATED:", name)

print("CAREER_MARKET_V54_SOURCE: PASS")
