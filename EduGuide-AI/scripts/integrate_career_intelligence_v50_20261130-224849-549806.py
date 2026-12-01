import sys
import json
import hashlib
import subprocess

from pathlib import Path
from urllib.parse import urlsplit

root, out = map(Path, sys.argv[1:3])
mode, api = sys.argv[3:5]

manifest = out / "manifest.json"

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

if mode == "rollback":

    for name, item in json.loads(
        manifest.read_text(encoding="utf-8")
    ).items():

        path = root / name

        actual = (
            sha(path.read_bytes())
            if path.exists() else None
        )

        if actual == item["before"]:
            continue

        assert actual == item["after"], name

        if item["before"] is None:
            path.unlink()
        else:
            path.write_bytes(
                (out / "backups" / name).read_bytes()
            )

    print("ROLLBACK: PASS")
    sys.exit(0)

# ==========================================
# 1. Isolated runtime verification
# ==========================================

info = json.loads(
    subprocess.check_output(
        ["docker", "inspect", api],
        text=True,
        encoding="utf-8"
    )
)[0]

env = dict(
    entry.split("=", 1)
    for entry in info["Config"]["Env"]
    if "=" in entry
)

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
assert db.path == "/candidate_admission_test"
assert info["State"]["Running"]

print("REAL_STAGING_SAFETY: PASS")

changes = {}

def read(name):
    return (root / name).read_text(
        encoding="utf-8-sig"
    ).replace("\r\n", "\n")

def create(name, source):
    assert not (root / name).exists(), name
    changes[name] = source


# ==========================================
# 2. Advanced career research collector
# ==========================================

create(
    "backend/app/features/career/opportunity_engine.py",
    r'''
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

for company, board in (
    ("Cloudflare", "cloudflare"),
    ("Databricks", "databricks"),
    ("Stripe", "stripe"),
    ("SpaceX", "spacex"),
    ("Rocket Lab", "rocketlab"),
    ("Astera Labs", "asteralabs"),
    ("Canonical", "canonical"),
    ("Fivetran", "fivetran"),
    ("Rubrik", "rubrik"),
    ("Nutanix", "nutanix")
):

    SOURCES.append({
        "id": "greenhouse-" + board,
        "provider": company,
        "type": "greenhouse",
        "url": (
            "https://boards-api.greenhouse.io/v1/boards/"
            + board + "/jobs"
        ),
        "ttl": 21600
    })

for company, board in (
    ("Boeing subsidiary Wisk", "wisk"),
    ("Kong", "kong"),
    ("OpenAI", "openai")
):

    SOURCES.append({
        "id": "lever-" + board,
        "provider": company,
        "type": "lever",
        "url": (
            "https://api.lever.co/v0/postings/"
            + board + "?mode=json"
        ),
        "ttl": 21600
    })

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
            8 * 1024 * 1024 + 1
        )

        if len(raw) > 8 * 1024 * 1024:
            raise ValueError("Response too large")

        return raw

def item(
    source, title, url, kind,
    location="", date=None, date_type=None,
    identifier=None
):

    title = clean(title)
    url = safe_url(url)

    if not title or not url:
        return None

    domains = classify(title)

    # Keep unclassified news visible, but do not
    # label unrelated job listings as engineering.

    if kind in ("job", "internship") and not domains:

        if not re.search(
            r"engineer|technical|developer|scientist",
            title,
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
        "location": clean(location),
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

        raw = request(source["url"])

        parser = {
            "greenhouse": parse_greenhouse,
            "lever": parse_lever,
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
        timeout=300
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
    limit=30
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

    all_counts = Counter(
        row["kind"] for row in items
    )

    query = query.casefold().strip()
    location = location.casefold().strip()

    filtered = []

    for row in items:

        if kind and row["kind"] != kind:
            continue

        if domain and domain not in row["domains"]:
            continue

        if location and location not in (
            row["location"].casefold()
        ):
            continue

        searchable = " ".join([
            row["title"],
            row["provider"],
            row["location"],
            *row["domains"]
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

        "total": len(filtered),

        "items": filtered[
            offset:offset + limit
        ],

        "successful_sources": sum(
            row["status"] == "SUCCESS"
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
'''
)

# ==========================================
# 3. Free public opportunity API
# ==========================================

name = "backend/app/features/career/routes.py"
source = read(name)

assert '"/career/opportunities"' not in source

source += '''

from typing import Literal
from fastapi import Query

@router.get("/career/opportunities")
def career_opportunities(
    response: Response,
    kind: Literal["job", "internship", "news"] | None = None,
    domain: str | None = Query(default=None, max_length=100),
    query: str = Query(default="", max_length=150),
    location: str = Query(default="", max_length=100),
    offset: int = Query(default=0, ge=0, le=100000),
    limit: int = Query(default=30, ge=1, le=100)
):
    from app.core.config import get_settings
    from .opportunity_engine import browse, DOMAINS
    from redis.exceptions import RedisError

    response.headers["Cache-Control"] = "no-store"

    if not get_settings().real_staging:
        raise HTTPException(
            503, "Career source release review required"
        )

    if domain is not None and domain not in DOMAINS:
        raise HTTPException(422, "Unknown domain")

    try:
        return browse(
            kind=kind,
            domain=domain,
            query=query,
            location=location,
            offset=offset,
            limit=limit
        )

    except RedisError:
        raise HTTPException(
            503, "Career evidence cache unavailable"
        )


@router.get("/admin/career/opportunity-sources")
def career_opportunity_sources(
    admin: User = Depends(admin_user)
):
    import json
    from .opportunity_engine import PREFIX
    from .pipeline import redis_client

    client = redis_client()

    try:
        raw = client.get(PREFIX + "status")

        return {
            "sources": json.loads(raw) if raw else [],
            "production_approved": False
        }

    finally:
        client.close()
'''

changes[name] = source


# ==========================================
# 4. New professional frontend component
# ==========================================

create(
    "frontend/src/components/CareerOpportunities.jsx",
    r'''
import React,{useEffect,useState} from 'react'
import {
 BriefcaseBusiness,GraduationCap,Newspaper,
 Search,MapPin,RefreshCw,ExternalLink,Clock
} from 'lucide-react'
import {api} from '../lib/api'
import './career-opportunities.css'

const tabs=[
 ['job','Engineering jobs',BriefcaseBusiness],
 ['internship','Internships',GraduationCap],
 ['news','Technology news',Newspaper]
]

export default function CareerOpportunities(){

 const [kind,setKind]=useState('job')
 const [domain,setDomain]=useState('')
 const [query,setQuery]=useState('')
 const [location,setLocation]=useState('')
 const [page,setPage]=useState(0)
 const [reload,setReload]=useState(0)
 const [data,setData]=useState(null)
 const [loading,setLoading]=useState(true)
 const [error,setError]=useState('')

 const limit=24

 function filter(setter,value){
  setter(value)
  setPage(0)
 }

 useEffect(()=>{

  let active=true
  setLoading(true)
  setError('')

  const params=new URLSearchParams({
   kind,
   query,
   location:kind==='news'?'':location,
   offset:String(page*limit),
   limit:String(limit)
  })

  if(domain)params.set('domain',domain)

  const timer=setTimeout(()=>{

   api('/career/opportunities?'+params.toString())
    .then(value=>{
     if(active)setData(value)
    })
    .catch(()=>{
     if(active){
      setData(null)
      setError('Career evidence is temporarily unavailable.')
     }
    })
    .finally(()=>{
     if(active)setLoading(false)
    })

  },250)

  return ()=>{
   active=false
   clearTimeout(timer)
  }

 },[kind,domain,query,location,page,reload])

 return <section className="career-hub">

  <div className="career-hub-heading">
   <div>
    <span className="career-free-tag">FREE ACCESS</span>
    <h2>Career opportunities and industry news</h2>
    <p>Discover source-linked engineering opportunities.</p>
   </div>

   <button type="button"
    className="btn btn-outline btn-sm"
    onClick={()=>setReload(x=>x+1)}>
    <RefreshCw size={16}/> Reload results
   </button>
  </div>

  <div className="career-hub-tabs">
   {tabs.map(([value,label,Icon])=>
    <button type="button" key={value}
     aria-pressed={kind===value}
     className={kind===value?'active':''}
     onClick={()=>filter(setKind,value)}>
     <Icon size={20}/>
     <span>{label}</span>
     <strong>{data?.counts?.[value]??'-'}</strong>
    </button>
   )}
  </div>

  <div className="career-hub-filters">

   <label>
    Search
    <div className="career-search">
     <Search size={17}/>
     <input value={query}
      placeholder="Role, company or keyword"
      onChange={e=>filter(setQuery,e.target.value)}/>
    </div>
   </label>

   <label>
    Engineering domain
    <select className="input" value={domain}
     onChange={e=>filter(setDomain,e.target.value)}>
     <option value="">All domains</option>
     {(data?.domains||[]).map(name=>
      <option key={name} value={name}>{name}</option>
     )}
    </select>
   </label>

   {kind!=='news'&&<label>
    Location
    <div className="career-search">
     <MapPin size={17}/>
     <input value={location}
      placeholder="India, Bengaluru, remote..."
      onChange={e=>filter(setLocation,e.target.value)}/>
    </div>
   </label>}

  </div>

  {data&&<div className="career-hub-status">
   <span>
    {data.successful_sources} successful sources
   </span>
   <span>
    {data.failed_sources} unavailable sources
   </span>
   <span>
    Last collection: {data.last_collection
     ?new Date(data.last_collection).toLocaleString()
     :'Not yet collected'}
   </span>
  </div>}

  {loading?<p role="status">Loading career evidence...</p>
   :error?<p role="alert">{error}</p>
   :<>

   <p className="muted">
    {data?.total||0} matching results
   </p>

   {!data?.items?.length&&
    <p>No matching evidence is currently available.</p>}

   <div className="career-hub-results">
    {(data?.items||[]).map(item=>
     <article key={item.id} className="career-result-card">

      <span className="career-result-type">
       {item.kind==='job'?'Job opening':
        item.kind==='internship'?'Internship':'News'}
      </span>

      <h3>{item.title}</h3>
      <strong>{item.provider}</strong>

      {item.location&&<p>
       <MapPin size={14}/> {item.location}
      </p>}

      <p className="career-result-date">
       <Clock size={14}/>
       {item.source_date
        ?`${item.source_date_type||'Source date'}: ${new Date(item.source_date).toLocaleDateString()}`
        :'Publication date unavailable'}
      </p>

      <div className="eg-tags">
       {item.domains.map(name=>
        <span className="eg-tag" key={name}>{name}</span>
       )}
      </div>

      <small>
       Collected {new Date(item.observed_at).toLocaleString()}
      </small>

      <a className="eg-source-link"
       href={item.source_url}
       target="_blank"
       rel="noopener noreferrer">
       {item.kind==='news'
        ?'Read original article':'View official listing'}
       <ExternalLink size={15}/>
      </a>

     </article>
    )}
   </div>

   <div className="career-pagination">
    <button className="btn btn-outline btn-sm"
     disabled={page===0}
     onClick={()=>setPage(x=>Math.max(0,x-1))}>
     Previous
    </button>

    <span>Page {page+1}</span>

    <button className="btn btn-outline btn-sm"
     disabled={(page+1)*limit>=(data?.total||0)}
     onClick={()=>setPage(x=>x+1)}>
     Next
    </button>
   </div>

  </>}

  <p className="micro">{data?.notice}</p>

 </section>
}
'''
)

create(
    "frontend/src/components/career-opportunities.css",
    r'''
.career-hub {
 margin: 32px 0;
 padding: 26px;
 border: 1px solid #dce7df;
 border-radius: 20px;
 background: #fff;
 color: #173328;
}
.career-hub-heading {
 display:flex;
 align-items:flex-start;
 justify-content:space-between;
 gap:20px;
 margin-bottom:24px;
}
.career-hub-heading h2 {
 margin:10px 0 6px;
 font-size:clamp(22px,3vw,30px);
}
.career-hub-heading p {
 color:#5e7065;
}
.career-free-tag,.career-result-type {
 font-size:11px;
 font-weight:700;
 letter-spacing:.05em;
 color:#087a4c;
}
.career-hub-tabs {
 display:grid;
 grid-template-columns:repeat(3,minmax(0,1fr));
 gap:12px;
 margin-bottom:24px;
}
.career-hub-tabs button {
 display:flex;
 align-items:center;
 gap:10px;
 text-align:left;
 padding:16px;
 border:1px solid #dce7df;
 border-radius:12px;
 background:#fff;
 color:#294538;
 cursor:pointer;
}
.career-hub-tabs button.active {
 border-color:#087a4c;
 background:#edf8f1;
 color:#087a4c;
}
.career-hub-tabs strong {
 margin-left:auto;
}
.career-hub-filters {
 display:grid;
 grid-template-columns:repeat(3,minmax(0,1fr));
 gap:16px;
}
.career-hub-filters label {
 display:flex;
 flex-direction:column;
 gap:7px;
 font-size:13px;
 font-weight:600;
 min-width:0;
}
.career-search {
 display:flex;
 align-items:center;
 gap:8px;
 border:1px solid #dce7df;
 border-radius:10px;
 padding:0 12px;
 min-height:44px;
}
.career-search input {
 width:100%;
 min-width:0;
 border:0;
 background:transparent;
 outline:none;
 color:inherit;
}
.career-search:focus-within {
 border-color:#087a4c;
}
.career-hub-status {
 display:flex;
 flex-wrap:wrap;
 gap:12px 20px;
 font-size:12px;
 color:#5e7065;
 margin:18px 0;
}
.career-hub-results {
 display:grid;
 grid-template-columns:repeat(2,minmax(0,1fr));
 gap:14px;
}
.career-result-card {
 display:flex;
 flex-direction:column;
 gap:10px;
 border:1px solid #dce7df;
 border-radius:14px;
 padding:18px;
 min-width:0;
}
.career-result-card h3 {
 font-size:17px;
 line-height:1.45;
 overflow-wrap:anywhere;
 margin:0;
}
.career-result-card p {
 display:flex;
 align-items:center;
 gap:6px;
 margin:0;
 color:#5e7065;
 font-size:13px;
}
.career-result-card small {
 color:#65766b;
 font-size:11px;
}
.career-result-card .eg-source-link {
 margin-top:auto;
}
.career-pagination {
 display:flex;
 justify-content:space-between;
 align-items:center;
 gap:12px;
 margin:20px 0;
}
@media(max-width:720px){
 .career-hub{padding:16px}
 .career-hub-heading{flex-direction:column}
 .career-hub-tabs,.career-hub-filters,
 .career-hub-results{grid-template-columns:1fr}
}
'''
)

# Integrate without replacing existing career features.

name = "frontend/src/pages/CareerIntelligence.jsx"
source = read(name)

assert "CareerOpportunities" not in source

assert source.count(
    "export default function CareerIntelligence(){"
) == 1

source = (
    "import CareerOpportunities from "
    "'../components/CareerOpportunities'\n"
    + source
)

anchor = '<div className="shell">'

assert source.count(anchor) == 1, (
    "Career dashboard layout changed"
)

# Place the new panel immediately after the page heading
# when the original layout is present.

start = source.index("<PageHeading")
end = source.index("/>", start) + 2

source = (
    source[:end]
    + "\n    <CareerOpportunities/>\n"
    + source[end:]
)

changes[name] = source

# Update homepage feature copy if the previous label exists.

name = "frontend/src/pages/Home.jsx"
source = read(name)

updated = source.replace(
    "Eight technology domains and personalized updates",
    "Engineering jobs, internships and technology news"
)

if updated != source:
    changes[name] = updated


# ==========================================
# 5. Backup and install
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
        "before": (
            sha(before)
            if before is not None else None
        ),
        "after": sha(after)
    }

manifest.write_text(
    json.dumps(records, indent=2),
    encoding="utf-8"
)

for name, source in changes.items():

    path = root / name
    path.parent.mkdir(
        parents=True, exist_ok=True
    )

    path.write_bytes(
        source.encode("utf-8")
    )

    print("UPDATED:", name)

print("CAREER_INTELLIGENCE_V50_SOURCE: PASS")
print("ADMISSION_ENGINE_MODIFIED: NO")
print("DATABASE_MIGRATION_REQUIRED: NO")
