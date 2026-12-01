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
    records = json.loads(manifest.read_text(encoding="utf-8"))

    for name, record in records.items():
        path = root / name

        actual = sha(path.read_bytes()) if path.exists() else None

        if actual == record["before"]:
            continue

        assert actual == record["after"], name

        if record["before"] is None:
            path.unlink()
        else:
            path.write_bytes((out / "backups" / name).read_bytes())

    print("V55_ROLLBACK: PASS")
    sys.exit(0)

def inspect(name):
    return json.loads(subprocess.check_output(
        ["docker", "inspect", name],
        encoding="utf-8"
    ))[0]

def environment(info):
    return dict(
        row.split("=", 1)
        for row in info["Config"]["Env"]
        if "=" in row
    )

a, w = inspect(api), inspect(worker)
env = environment(a)

for key, expected in {
    "ENVIRONMENT": "staging",
    "ADMISSION_MODE": "real",
    "CAREER_INTELLIGENCE_MODE": "live",
    "AI_MODE": "local",
    "PAYMENT_MODE": "simulation",
    "EMAIL_MODE": "simulation",
    "ALLOW_SYNTHETIC_DATA": "false"
}.items():
    assert env.get(key) == expected, key

db = urlsplit(env["DATABASE_URL"])

assert db.hostname == "eduguide-candidate-db"
assert db.username == "candidate_test"
assert db.path == "/candidate_admission_test"

assert a["State"]["Running"]
assert w["State"]["Running"]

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
# 1. Career intelligence and learning roadmap
# ==========================================

create(base + "career_roadmap.py", r'''
"""Evidence-backed career roadmaps with bounded local AI."""

import json
import hashlib

from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx

from app.core.config import get_settings

from .pipeline import redis_client
from .career_market import market_summary
from .opportunity_engine import PREFIX, DOMAINS, browse

VERSION = "career-roadmap-v55"
KEY = PREFIX + "roadmap:v55:"
AI_TTL = 86400


def iso():
    return datetime.now(timezone.utc).isoformat()


def candidates(market):

    # Use only skills observed in the selected domain.

    skills = sorted(
        market["skills"],
        key=lambda item: (
            -item["qualification_mentions"],
            -item["mentions"],
            item["name"]
        )
    )

    return [
        item for item in skills
        if item["mentions"] > 0 and item["evidence"]
    ][:6]


def fingerprint(domain, skills):

    payload = {
        "version": VERSION,
        "domain": domain,
        "model": get_settings().qwen_model,
        "skills": [
            {
                "name": item["name"],
                "mentions": item["mentions"],
                "qualification_mentions":
                    item["qualification_mentions"]
            }
            for item in skills
        ]
    }

    return hashlib.sha256(json.dumps(
        payload, sort_keys=True
    ).encode()).hexdigest()


def valid_order(order, size):

    return (
        isinstance(order, list)
        and len(order) == size
        and all(type(index) is int for index in order)
        and sorted(order) == list(range(size))
    )


def cached_order(client, signature, size):

    raw = client.get(KEY + signature)

    if not raw:
        return None

    try:
        result = json.loads(raw)

        if (
            result["signature"] == signature
            and valid_order(result["order"], size)
        ):
            return result

    except (ValueError, TypeError, KeyError):
        pass

    return None


def local_order(domain, skills):

    settings = get_settings()

    endpoint = settings.ollama_url.rstrip("/")
    parsed = urlsplit(endpoint)

    # Configuration-controlled local endpoint.
    # Never accept an endpoint from student input.

    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise RuntimeError("Local Ollama URL is unavailable")

    if not settings.qwen_model:
        raise RuntimeError("Local Qwen model is not configured")

    evidence = [
        {
            "index": index,
            "skill": item["name"],
            "mentions": item["mentions"],
            "qualification_mentions":
                item["qualification_mentions"]
        }
        for index, item in enumerate(skills)
    ]

    prompt = {
        "engineering_domain": domain,
        "observed_skills": evidence,
        "task": (
            "Arrange every supplied skill index exactly once "
            "in a sensible beginner-to-advanced learning order. "
            "Return only JSON with the key order. "
            "Do not add skills, salaries, statistics or claims."
        )
    }

    with httpx.Client(
        timeout=httpx.Timeout(90.0, connect=5.0),
        follow_redirects=False,
        trust_env=False
    ) as client:

        response = client.post(
            endpoint + "/api/chat",
            json={
                "model": settings.qwen_model,
                "stream": False,
                "think": False,
                "format": "json",
                "keep_alive": "5m",
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "You sequence only the supplied "
                            "skill indices. Output JSON only."
                        )
                    },
                    {
                        "role": "user",
                        "content": json.dumps(prompt)
                    }
                ],
                "options": {
                    "temperature": 0.0,
                    "num_ctx": 2048,
                    "num_predict": 100
                }
            }
        )

        response.raise_for_status()

        output = response.json()["message"]["content"]

    if len(output) > 2000:
        raise ValueError("Unexpected AI output length")

    result = json.loads(output)

    if not isinstance(result, dict) or set(result) != {"order"}:
        raise ValueError("Unexpected AI schema")

    order = result["order"]

    if not valid_order(order, len(skills)):
        raise ValueError("AI returned invalid skill indices")

    return order


def refresh_roadmap():

    # Only the background worker and local CLI invoke this.
    # The public API never calls Ollama.

    assert get_settings().real_staging

    client = redis_client()

    lock = client.lock(
        KEY + "inference-lock",
        timeout=300
    )

    acquired = False

    try:
        acquired = lock.acquire(blocking=False)

        if not acquired:
            return {"status": "ALREADY_RUNNING"}

        pending = []

        for domain in DOMAINS:

            market = market_summary(domain)
            skills = candidates(market)

            if len(skills) < 2:
                continue

            signature = fingerprint(domain, skills)

            if cached_order(client, signature, len(skills)):
                continue

            if client.exists(KEY + "retry:" + signature):
                continue

            pending.append((
                market["skill_sample_size"],
                domain,
                skills,
                signature
            ))

        if not pending:
            return {"status": "NO_PENDING_ELIGIBLE_DOMAIN"}

        # One bounded inference per scheduler cycle.
        # Prioritize the domains with stronger evidence.

        pending.sort(key=lambda row: (-row[0], row[1]))

        sample_n, domain, skills, signature = pending[0]

        try:
            order = local_order(domain, skills)

        except Exception as exc:

            client.setex(
                KEY + "retry:" + signature,
                3600,
                "1"
            )

            return {
                "status": "LOCAL_AI_UNAVAILABLE",
                "domain": domain,
                "error_type": type(exc).__name__
            }

        result = {
            "signature": signature,
            "order": order,
            "model": get_settings().qwen_model,
            "generated_at": iso()
        }

        client.setex(
            KEY + signature,
            AI_TTL,
            json.dumps(result)
        )

        return {
            "status": "AI_ROADMAP_GENERATED",
            "domain": domain,
            "sample_size": sample_n,
            "skills": len(order),
            "model": result["model"]
        }

    finally:

        if acquired:
            try:
                lock.release()
            except Exception:
                pass

        client.close()


def compact_items(kind, domain, location=""):

    result = browse(
        kind=kind,
        domain=domain,
        location=location,
        limit=5
    )

    return {
        "total": result["total"],
        "items": [
            {
                "title": row["title"],
                "provider": row["provider"],
                "source_url": row["source_url"],
                "source_date": row.get("source_date"),
                "observed_at": row["observed_at"],
                "location": row.get("location"),
                "career_stage": row.get("career_stage"),
                "source_url_type": row.get("source_url_type")
            }
            for row in result["items"]
        ]
    }


def roadmap(domain):

    market = market_summary(domain)
    skills = candidates(market)

    signature = fingerprint(domain, skills)

    client = redis_client()

    try:
        ai = cached_order(client, signature, len(skills))
    finally:
        client.close()

    order = ai["order"] if ai else list(range(len(skills)))

    steps = []

    for position, index in enumerate(order, start=1):

        skill = skills[index]

        steps.append({
            "step": position,
            "skill": skill["name"],
            "mentions": skill["mentions"],
            "qualification_mentions":
                skill["qualification_mentions"],
            "activities": [
                "Learn the basic concepts and terminology.",
                "Complete a small practical exercise.",
                "Build and document a relevant example project."
            ],
            "evidence": skill["evidence"]
        })

    return {
        "version": VERSION,
        "domain": domain,
        "domains": list(DOMAINS),

        "free_access": True,
        "payment_required": False,
        "production_approved": False,

        "roadmap_mode": (
            "LOCAL_AI_VALIDATED" if ai
            else "EVIDENCE_ORDERED" if steps
            else "INSUFFICIENT_SKILL_EVIDENCE"
        ),

        "ai_model": ai["model"] if ai else None,
        "ai_generated_at": ai["generated_at"] if ai else None,

        "sample_size": market["skill_sample_size"],
        "sample_employers": market["skill_sample_employers"],

        "market": {
            "indian_listings": market["listings"],
            "employers": market["employer_count"],
            "career_stages": market["career_stages"],
            "top_employers": market["top_employers"]
        },

        "learning_steps": steps,

        "jobs": compact_items("job", domain, "India"),
        "internships": compact_items("internship", domain, "India"),
        "news": compact_items("news", domain),
        "research": compact_items("research", domain),

        "salary_status": market["salary_status"],

        "notice": (
            "Learning activities are suggested exercises, "
            "not employer requirements. Skill frequencies "
            "come from a limited sample. AI sequences only "
            "observed skills. No employment or salary guarantee."
        )
    }


if __name__ == "__main__":
    print(json.dumps(refresh_roadmap(), indent=2))
''')

# ==========================================
# 2. Free public career roadmap API
# ==========================================

name = base + "routes.py"
source = read(name)

assert '"/career/roadmap"' not in source

source += '''

@router.get("/career/roadmap")
def career_roadmap(
    response: Response,
    domain: str = Query(
        default="Software Engineering",
        max_length=100
    )
):
    from app.core.config import get_settings
    from .career_roadmap import roadmap
    from .opportunity_engine import DOMAINS
    from redis.exceptions import RedisError

    response.headers["Cache-Control"] = "no-store"

    if not get_settings().real_staging:
        raise HTTPException(503, "Release review required")

    if domain not in DOMAINS:
        raise HTTPException(422, "Unknown engineering domain")

    try:
        return roadmap(domain)

    except RedisError:
        raise HTTPException(503, "Career evidence unavailable")
'''

changes[name] = source

# ==========================================
# 3. Integrate the existing research scheduler
# ==========================================

name = base + "opportunity_scheduler.py"
source = read(name)

source = replace(
    source,
    '            if status == "AVAILABLE":\n\n                next_run = (',
    '''            if status == "AVAILABLE":

                try:
                    from .career_roadmap import refresh_roadmap

                    ai_result = refresh_roadmap()

                    log("CAREER_AI_COMPLETE", **ai_result)

                except Exception as ai_error:
                    log(
                        "CAREER_AI_ERROR",
                        error_type=type(ai_error).__name__
                    )

                next_run = ('''
)

changes[name] = source

# ==========================================
# 4. Career roadmap dashboard
# ==========================================

create("frontend/src/components/CareerRoadmap.jsx", r'''
import React,{useEffect,useState} from 'react'
import {BrainCircuit,Route,ExternalLink} from 'lucide-react'
import {api} from '../lib/api'

export default function CareerRoadmap(){

 const [domain,setDomain]=useState('Software Engineering')
 const [data,setData]=useState(null)
 const [domains,setDomains]=useState(['Software Engineering'])
 const [loading,setLoading]=useState(true)
 const [error,setError]=useState(false)

 useEffect(()=>{
  let active=true

  setLoading(true)
  setError(false)

  api('/career/roadmap?domain='+encodeURIComponent(domain))
   .then(value=>{
    if(active){
     setData(value)
     setDomains(value.domains)
    }
   })
   .catch(()=>{if(active)setError(true)})
   .finally(()=>{if(active)setLoading(false)})

  return ()=>{active=false}
 },[domain])

 const sections=[
  ['Jobs',data?.jobs],
  ['Internships',data?.internships],
  ['Technology news',data?.news],
  ['Academic research',data?.research]
 ]

 return <section className="career-hub">

  <div className="career-hub-heading">
   <div>
    <span className="career-free-tag">FREE CAREER INTELLIGENCE</span>
    <h2>Explore your career roadmap</h2>
    <p>Learning priorities grounded in employer evidence.</p>
   </div>
   <BrainCircuit size={28}/>
  </div>

  <label>
   Engineering domain
   <select className="input" value={domain}
    onChange={e=>setDomain(e.target.value)}>
    {domains.map(name=>
     <option key={name} value={name}>{name}</option>
    )}
   </select>
  </label>

  {loading?<p>Loading career evidence...</p>
   :error?<p>Career intelligence is temporarily unavailable.</p>
   :data&&<>

    <div className="career-hub-results"
     style={{marginTop:20}}>

     <article className="career-result-card">
      <h3>{data.market.indian_listings} Indian listings</h3>
      <p>{data.market.employers} represented employers</p>
      <strong>
       {data.market.career_stages.entry_level||0} entry-level listings
      </strong>
     </article>

     <article className="career-result-card">
      <h3>{data.sample_size} sampled descriptions</h3>
      <p>From {data.sample_employers} employers</p>
      <small>
       {data.roadmap_mode==='LOCAL_AI_VALIDATED'
        ?`Sequenced by local AI: ${data.ai_model}`
        :data.roadmap_mode==='EVIDENCE_ORDERED'
        ?'Evidence-ordered learning priorities'
        :'Insufficient skill evidence'}
      </small>
     </article>
    </div>

    <h3 style={{marginTop:24}}>
     <Route size={20}/> Learning sequence
    </h3>

    {!data.learning_steps.length&&
     <p>
      There is not enough employer skill evidence for this
      domain yet. Explore the available jobs and research below.
     </p>}

    <div className="career-hub-results">
     {data.learning_steps.map(step=>
      <article className="career-result-card" key={step.skill}>
       <span className="career-result-type">
        STEP {step.step}
       </span>
       <h3>{step.skill}</h3>
       <p>
        Mentioned in {step.mentions} sampled listings
       </p>
       <small>
        {step.qualification_mentions} qualification mentions
       </small>
       <ol style={{paddingLeft:20}}>
        {step.activities.map(activity=>
         <li key={activity}>{activity}</li>
        )}
       </ol>
       {step.evidence.map(row=>
        <a key={row.source_url}
         className="eg-source-link"
         href={row.source_url}
         target="_blank" rel="noopener noreferrer">
         {row.provider}: {row.title}
        </a>
       )}
      </article>
     )}
    </div>

    {sections.map(([label,section])=>
     <div key={label} style={{marginTop:24}}>
      <h3>{label} ({section?.total||0})</h3>
      {!section?.items?.length&&
       <p className="muted">No matching evidence available.</p>}
      <div className="career-hub-results">
       {(section?.items||[]).map(row=>
        <article className="career-result-card" key={row.source_url}>
         <h3>{row.title}</h3>
         <strong>{row.provider}</strong>
         {row.location&&<p>{row.location}</p>}
         {row.source_date&&<small>
          Source date: {row.source_date.slice(0,10)}
         </small>}
         <a className="eg-source-link"
          href={row.source_url}
          target="_blank" rel="noopener noreferrer">
          View original source <ExternalLink size={14}/>
         </a>
        </article>
       )}
      </div>
     </div>
    )}

    <p className="micro">{data.notice}</p>

   </>}

 </section>
}
''')

name = "frontend/src/pages/CareerIntelligence.jsx"
source = read(name)

assert "CareerRoadmap" not in source

changes[name] = (
    "import CareerRoadmap from '../components/CareerRoadmap'\n"
    + replace(
        source,
        "<CareerMarket/>",
        "<CareerRoadmap/>\n    <CareerMarket/>"
    )
)

# ==========================================
# 5. Validate and install with backups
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
    json.dumps(records, indent=2),
    encoding="utf-8"
)

for name, source in changes.items():
    (root / name).write_bytes(source.encode("utf-8"))
    print("UPDATED:", name)

print("CAREER_AI_V55_SOURCE: PASS")
