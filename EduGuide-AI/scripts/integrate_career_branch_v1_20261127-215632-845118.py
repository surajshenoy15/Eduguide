import sys
import json
import hashlib
import shutil
from pathlib import Path

ROOT = Path(sys.argv[1])
OUT = Path(sys.argv[2])

changes = {}
originals = {}

def read(name):
    if name in changes:
        return changes[name]
    originals.setdefault(name, (ROOT / name).read_bytes())
    return originals[name].decode("utf-8-sig").replace("\r\n", "\n")

def replace(name, old, new):
    source = read(name)
    assert source.count(old) == 1, (name, old)
    changes[name] = source.replace(old, new)

def create(name, content):
    path = ROOT / name
    assert not path.exists(), name
    changes[name] = content

# Confirm existing independent research implementation.

for relative in (
    "backend/app/features/career/research_engine_v2.py",
    "backend/app/features/career/pipeline.py",
    "backend/app/workers/career_tasks.py",
    "backend/app/workers/celery_app.py"
):
    assert (ROOT / relative).is_file(), relative

print("EXISTING_CAREER_PIPELINE: FOUND")

# ==========================================
# 1. Explainable branch-name classification
# ==========================================

create(
    "backend/app/features/career/branch_discovery.py",
    r'''
"""Academic pathways, not verified course-code equivalence."""

import re
import unicodedata

PATHWAYS = {
    "COMPUTING": {
        "label": "Computing and software",
        "interests": [
            "Software Development", "Artificial Intelligence",
            "Cybersecurity"
        ],
        "examples": [
            "Computer Science and Engineering",
            "Information Science and Engineering"
        ]
    },
    "AI_DATA": {
        "label": "Artificial intelligence and data",
        "interests": [
            "Artificial Intelligence", "Software Development"
        ],
        "examples": [
            "Artificial Intelligence and Machine Learning",
            "Artificial Intelligence and Data Science"
        ]
    },
    "SECURITY": {
        "label": "Cybersecurity and networks",
        "interests": [
            "Cybersecurity", "Software Development"
        ],
        "examples": [
            "Computer Science with Cybersecurity"
        ]
    },
    "ELECTRONICS": {
        "label": "Electronics and embedded systems",
        "interests": [
            "Semiconductors", "Robotics",
            "Electric Vehicles", "Artificial Intelligence"
        ],
        "examples": [
            "Electronics and Communication Engineering",
            "VLSI Design and Technology"
        ]
    },
    "ELECTRICAL": {
        "label": "Electrical and energy systems",
        "interests": [
            "Electric Vehicles", "Robotics",
            "Sustainability", "Semiconductors"
        ],
        "examples": [
            "Electrical and Electronics Engineering"
        ]
    },
    "MECHANICAL": {
        "label": "Mechanical and manufacturing",
        "interests": [
            "Robotics", "Electric Vehicles", "Sustainability"
        ],
        "examples": [
            "Mechanical Engineering",
            "Mechatronics"
        ]
    },
    "AUTOMATION": {
        "label": "Robotics and automation",
        "interests": [
            "Robotics", "Artificial Intelligence",
            "Electric Vehicles"
        ],
        "examples": [
            "Robotics and Automation",
            "Robotics and Artificial Intelligence"
        ]
    },
    "INFRASTRUCTURE": {
        "label": "Civil and infrastructure",
        "interests": ["Sustainability"],
        "examples": ["Civil Engineering"]
    }
}

def normalize_label(value):
    value = unicodedata.normalize(
        "NFKC", str(value or "")
    ).upper()

    value = value.replace("&", " AND ")

    value = re.sub(r"[^A-Z0-9]+", " ", value)

    value = " ".join(value.split())

    value = re.sub(
        r"^(?:B TECH|BTECH|B E|BE)(?: IN)? ",
        "", value
    )

    # Limited spelling repairs for known OCR label patterns.
    # These are not official programme aliases.

    repairs = {
        "COMMUNICATIO N": "COMMUNICATION",
        "COMMUNICAT ION": "COMMUNICATION",
        "ARTIFICIA L": "ARTIFICIAL",
        "ARTIFICAL": "ARTIFICIAL",
        "AR TIFICIAL": "ARTIFICIAL",
        "AR TIFICAL": "ARTIFICIAL",
        "DA TA": "DATA",
        "D ATA": "DATA",
        "DAT A": "DATA",
        "CY BER": "CYBER",
        "C YBER": "CYBER",
        "VL SI": "VLSI",
        "V LSI": "VLSI"
    }

    for old, new in repairs.items():
        value = value.replace(old, new)

    return value


def classify_branch(label):

    name = normalize_label(label)

    if not name:
        return None

    # Prefer specializations over broad computing families.

    if name.startswith("ROBOTICS"):
        return "AUTOMATION"

    if name.startswith("MECHATRONICS"):
        return "AUTOMATION"

    if (
        "CYBER SECURITY" in name
        or "CYBERSECURITY" in name
    ):
        return "SECURITY"

    if (
        "ARTIFICIAL INTELLIGENCE" in name
        or "MACHINE LEARNING" in name
        or "DATA SCIENCE" in name
    ):
        return "AI_DATA"

    if name.startswith((
        "COMPUTER SCIENCE",
        "COMPUTER ENGINEERING",
        "INFORMATION SCIENCE",
        "INFORMATION TECHNOLOGY"
    )):
        return "COMPUTING"

    if name.startswith("ELECTRICAL"):
        return "ELECTRICAL"

    if name.startswith(("ELECTRONICS", "VLSI")):
        return "ELECTRONICS"

    if name.startswith((
        "MECHANICAL", "INDUSTRIAL ENGINEERING",
        "INDUSTRIAL AND PRODUCTION",
        "AUTOMOBILE"
    )):
        return "MECHANICAL"

    if name.startswith("CIVIL ENGINEERING"):
        return "INFRASTRUCTURE"

    return None


def assess_branch(label, interests):

    family = classify_branch(label)

    selected = set(interests or [])

    mapping = PATHWAYS.get(family)

    if not mapping:
        return {
            "career_family": None,
            "matched_interests": [],
            "interest_score": 0,
            "interest_note": (
                "Programme pathway not classified. "
                "Review its actual curriculum."
            ),
            "career_mapping_status": "UNCLASSIFIED"
        }

    hits = sorted(
        selected.intersection(mapping["interests"])
    )

    return {
        "career_family": family,
        "career_family_label": mapping["label"],
        "matched_interests": hits,
        "interest_score": min(len(hits), 3) * 25,
        "interest_note": (
            "Academic pathway aligns with " + ", ".join(hits)
            if hits else
            "Explore the curriculum before selecting this pathway."
        ),
        "career_mapping_status": "CURATED_LABEL_MAPPING"
    }


def discover(interests):

    selected = set(interests or [])

    results = []

    for key, mapping in PATHWAYS.items():

        hits = sorted(
            selected.intersection(mapping["interests"])
        )

        if selected and not hits:
            continue

        results.append({
            "id": key,
            "label": mapping["label"],
            "matched_interests": hits,
            "example_programmes": mapping["examples"],
            "interest_score": min(len(hits), 3) * 25
        })

    results.sort(key=lambda item: (
        -item["interest_score"], item["label"]
    ))

    return {
        "mode": "INTEREST_MATCH" if selected else "EXPLORATION",
        "pathways": results,
        "basis": "CURATED_ACADEMIC_MAPPING",
        "live_market_ranking": False,
        "career_growth_forecast": None,
        "notice": (
            "Academic exploration, not a labour-market ranking. "
            "Check individual programme curricula and eligibility."
        )
    }
'''
)

# ==========================================
# 2. Integrate branch relevance into scoring
# ==========================================

engine = "backend/app/features/predictions/scoped_engine.py"

replace(
    engine,
    "from app.features.career.service import branch_relevance",
    "from app.features.career.branch_discovery import assess_branch"
)

replace(
    engine,
    """        note, score = branch_relevance(
            item.get("branch_code") or "",
            prediction.interests or []
        )""",
    """        pathway = assess_branch(
            item.get("branch"),
            prediction.interests or []
        )"""
)

replace(
    engine,
    """            "interest_note": note,
            "interest_score": score,""",
    """            **pathway,"""
)

# Existing historical-fit priority and Decimal arithmetic
# remain untouched.

# ==========================================
# 3. Research snapshot evidence summary
# ==========================================

create(
    "backend/app/features/career/evidence_digest.py",
    r'''
"""Summarize cached research metadata without forecasting demand."""

import json
import hashlib

from datetime import datetime, timezone, timedelta
from collections import Counter
from urllib.parse import urlsplit

MAX_SNAPSHOT_AGE = timedelta(hours=36)

def safe_link(value):

    if not isinstance(value, str) or len(value) > 2000:
        return False

    try:
        parsed = urlsplit(value)

        return (
            parsed.scheme == "https"
            and bool(parsed.hostname)
            and not parsed.username
            and not parsed.password
            and parsed.port in (None, 443)
        )

    except ValueError:
        return False


def digest(bundle, now=None):

    result = {
        "status": "NO_SNAPSHOT",
        "domains": [],
        "production_approved": False,
        "career_growth_forecast": None,
        "publication": "NONE",
        "automatic_market_ranking": False
    }

    if not bundle:
        return result

    now = now or datetime.now(timezone.utc)

    try:

        snapshot = bundle["snapshot"]

        assert snapshot["production_approved"] is False

        raw = {
            key: value for key, value in snapshot.items()
            if key != "id"
        }

        checksum = hashlib.sha256(
            json.dumps(raw, sort_keys=True).encode()
        ).hexdigest()

        if checksum != snapshot["id"]:
            raise ValueError("Snapshot checksum mismatch")

        observed = datetime.fromisoformat(
            snapshot["observed_at"]
        )

        if observed.tzinfo is None:
            raise ValueError("Missing timezone")

        age = now - observed

        if age < -timedelta(minutes=5):
            raise ValueError("Future snapshot")

        result.update({
            "snapshot_id": snapshot["id"],
            "observed_at": observed.isoformat(),
            "collector_status": snapshot["status"],
            "successful_agents": snapshot["successful_agents"],
            "failed_agents": snapshot["failed_agents"],
            "unique_evidence": snapshot["unique_evidence"],
            "qwen_review_status": bundle.get(
                "qwen_review", {}
            ).get("status", "UNKNOWN")
        })

        if age > MAX_SNAPSHOT_AGE:
            result["status"] = "STALE_SNAPSHOT"
            return result

        evidence = {
            row["id"]: row
            for row in snapshot["evidence"]
        }

        if len(evidence) != snapshot["unique_evidence"]:
            raise ValueError("Evidence count mismatch")

        for domain in snapshot["domains"]:

            ids = set(domain["evidence_ids"])

            if not ids.issubset(evidence):
                raise ValueError("Unknown evidence reference")

            rows = [
                evidence[key] for key in sorted(ids)
                if safe_link(evidence[key].get("url"))
            ]

            counts = Counter(
                row["kind"] for row in rows
            )

            result["domains"].append({
                "domain": domain["domain"],
                "candidate_branches": domain["candidate_branches"],
                "metadata_counts": dict(counts),
                "distinct_providers": len({
                    row["provider"] for row in rows
                }),
                "evidence_examples": [{
                    "id": row["id"],
                    "title": row["title"][:300],
                    "url": row["url"],
                    "provider": row["provider"],
                    "kind": row["kind"],
                    "source_date": row.get("source_date"),
                    "verification": "SOURCE_METADATA_ONLY"
                } for row in rows[:5]]
            })

        result["status"] = "RESEARCH_REVIEW_AVAILABLE"
        result["notice"] = (
            "Collection volume is not employment demand. "
            "Fresh collection does not prove recent publication. "
            "Metadata requires source and relevance review."
        )

    except (KeyError, TypeError, ValueError, AssertionError):

        result["status"] = "INVALID_SNAPSHOT"
        result["domains"] = []

    return result
'''
)

# ==========================================
# 4. Career API integration
# ==========================================

routes = "backend/app/features/career/routes.py"

changes[routes] = read(routes).rstrip() + r'''


from .branch_discovery import discover
from .evidence_digest import digest


class DiscoveryInput(BaseModel):
    interests: list[str] = Field(
        default_factory=list, max_length=5
    )


@router.post("/career/discover")
def discover_pathways(body: DiscoveryInput):

    if any(
        value not in INTERESTS
        for value in body.interests
    ):
        raise HTTPException(422, "Unknown interest")

    return discover(body.interests)


@router.get("/admin/career/evidence-digest")
def career_evidence_digest(
    admin: User = Depends(admin_user)
):

    from .pipeline import redis_client, latest_snapshot
    from redis.exceptions import RedisError

    client = None

    try:

        client = redis_client()

        return digest(latest_snapshot(client))

    except (RedisError, ValueError):

        return {
            "status": "RESEARCH_CACHE_UNAVAILABLE",
            "domains": [],
            "production_approved": False,
            "career_growth_forecast": None,
            "publication": "NONE"
        }

    finally:

        if client is not None:
            client.close()
'''

# ==========================================
# 5. Student branch discovery UI
# ==========================================

predict = "frontend/src/pages/Predict.jsx"

replace(
    predict,
    " const [step,setStep]=useState(0)",
    """ const [pathways,setPathways]=useState(null)
 const [step,setStep]=useState(0)"""
)

replace(
    predict,
    " const update=(name,value)=>",
    """ const interestKey=JSON.stringify(form.interests)
 useEffect(()=>{
   if(step!==1)return
   let active=true
   setPathways(null)
   api('/career/discover',{
     method:'POST',
     body:{interests:JSON.parse(interestKey)}
   }).then(result=>{
     if(active)setPathways(result)
   }).catch(()=>{
     if(active)setPathways({unavailable:true})
   })
   return ()=>{active=false}
 },[step,interestKey])
 const update=(name,value)=>"""
)

replace(
    predict,
    '<div className="form-grid"><Field label="Preferred location">',
    """<section style={{margin:'18px 0'}}>
 <h3>{form.interests.length?'Explore matching engineering pathways':'Not sure which branch to choose?'}</h3>
 <p className="muted">Explore academic options without changing your admission eligibility.</p>
 {pathways?.unavailable?<p className="muted">Branch discovery is temporarily unavailable. You can still continue.</p>:
 pathways?<div className="chip-grid">
 {pathways.pathways.map(item=><div key={item.id} className="choice-chip" style={{display:'block',textAlign:'left'}}>
 <strong>{item.label}</strong>
 <p className="micro">{item.example_programmes.join(' · ')}</p>
 {item.matched_interests.length>0&&<small>{item.matched_interests.join(', ')}</small>}
 </div>)}
 </div>:<p className="muted">Loading academic pathways...</p>}
 <small className="muted">These are curriculum-based suggestions, not current hiring rankings or admission guarantees.</small>
 </section>
 <div className="form-grid"><Field label="Preferred location">"""
)

# ==========================================
# 6. Safe source installation
# ==========================================

for name, content in changes.items():

    if name.endswith(".py"):
        compile(content, name, "exec")

    if name in originals:

        path = ROOT / name

        assert path.read_bytes() == originals[name]

        backup = OUT / "backups" / name

        backup.parent.mkdir(parents=True, exist_ok=True)

        shutil.copy2(path, backup)

written = []

try:

    for name, content in changes.items():

        path = ROOT / name

        if name in originals:
            assert path.read_bytes() == originals[name]
        else:
            assert not path.exists()

        written.append(name)

        path.write_text(content, encoding="utf-8")

except Exception:

    for name in written:

        path = ROOT / name

        if name in originals:
            path.write_bytes(originals[name])
        else:
            path.unlink(missing_ok=True)

    raise

manifest = {
    name: {
        "before": (
            hashlib.sha256(originals[name]).hexdigest()
            if name in originals else None
        ),
        "after": hashlib.sha256(
            (ROOT / name).read_bytes()
        ).hexdigest()
    }
    for name in changes
}

(OUT / "source-change-manifest.json").write_text(
    json.dumps(manifest, indent=2),
    encoding="utf-8"
)

for name in changes:
    print("PATCHED:", name)

print("CHANGED_FILES:", len(changes))
print("CAREER_SOURCE_INTEGRATION: PASS")
print("DATABASE_MIGRATION_REQUIRED: NO")
