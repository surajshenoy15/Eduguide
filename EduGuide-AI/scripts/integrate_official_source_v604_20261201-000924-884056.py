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

def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def save(path, value):
    path.write_text(
        json.dumps(value, indent=2, ensure_ascii=False),
        encoding="utf-8"
    )

if mode == "rollback":
    entries = load(manifest)

    for name, entry in entries.items():
        path = root / name
        actual = sha(path.read_bytes()) if path.exists() else None
        assert actual in (entry["before"], entry["after"]), name

    for name, entry in entries.items():
        path = root / name
        actual = sha(path.read_bytes()) if path.exists() else None

        if actual == entry["before"]:
            continue

        if entry["before"] is None:
            path.unlink()
        else:
            path.write_bytes(
                (out / "backups" / name).read_bytes()
            )

    print("ROLLBACK: PASS")
    sys.exit(0)

# ==========================================
# 1. Protect isolated staging environment
# ==========================================

info = json.loads(subprocess.check_output(
    ["docker", "inspect", api],
    encoding="utf-8"
))[0]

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
assert db.username == "candidate_test"
assert db.path == "/candidate_admission_test"
assert info["State"]["Running"]

print("ISOLATED_RUNTIME: PASS")

base = "backend/app/features/admissions/"
changes = {}

def read(name):
    return (root / name).read_text(encoding="utf-8-sig")

def replace(source, old, new):
    assert source.count(old) == 1, old
    return source.replace(old, new, 1)

def create(name, value):
    assert not (root / name).exists(), name
    changes[name] = value

# ==========================================
# 2. Build official source reference catalogue
# ==========================================

v = root / "data/verification"

acquisition = (
    v / "admission-2026-acquisition-v1-20261126-192043-934266"
    / "source-manifest.json"
)

overlay = load(
    v / "source-provenance-v58-20261130-233945-203288"
    / "resolved-source-overlay.json"
)

datasets = {
    row["slot"]: row
    for row in overlay["datasets"]
}

catalogue = []

for slot, row in load(acquisition).items():

    if row["status"] != "SOURCE_CANDIDATE_ACQUIRED":
        continue

    dataset = datasets[slot]
    url = row["final_url"]
    parsed = urlsplit(url)

    allowed_host = (
        "www.comedk.org"
        if dataset["exam"] == "COMEDK"
        else "cetonline.karnataka.gov.in"
    )

    assert parsed.scheme == "https"
    assert parsed.hostname == allowed_host
    assert parsed.port in (None, 443)
    assert not parsed.username
    assert not parsed.password
    assert not parsed.query
    assert not parsed.fragment
    assert parsed.path.lower().endswith(".pdf")

    assert row["sha256"] in {
        x["sha256"]
        for x in dataset["matched_pdf_snapshots"]
    }

    catalogue.append({
        "slot": slot,
        "exam": dataset["exam"],
        "year": dataset["year"],
        "round": "Round " + str(dataset["round"]),
        "quota": dataset["quota"],
        "url": url,
        "sha256": row["sha256"],
        "document_stage": row["document_stage"]
    })

assert len(catalogue) == 8

create(
    base + "official_sources_v604.json",
    json.dumps(catalogue, indent=2)
)

print("OFFICIAL_SOURCE_REFERENCES:", len(catalogue))

# ==========================================
# 3. Narrow same-year identity improvement
# ==========================================

name = base + "automatic_identity.py"
source = read(name)

assert "VALIDATION_REVISION" not in source

source = replace(
    source,
    "import unicodedata",
    "import unicodedata\nimport re"
)

source = replace(
    source,
    'VERSION = "automatic-identity-v602"',
    '''VERSION = "automatic-identity-v602"
VALIDATION_REVISION = "v604-same-year-layout-v1"'''
)

source = replace(
    source,
    "def compare_identity(exam, year, identity, colleges):",
    """def compare_identity(
    exam, year, identity, colleges,
    known_source_scope=False
):"""
)

source = replace(
    source,
    '''    if len(names) != 1:

        return "AMBIGUOUS_CAMPUS", [], names''',
    '''    if len(names) != 1:

        # Restricted to an already archived COMEDK PDF
        # and exact same-year programme identity.
        # This does not merge campuses across years.

        layout_names = {
            re.sub(r"\\s*-\\s*", "-", n)
            for n in names
        }

        if (
            exam == "COMEDK"
            and known_source_scope
            and latest_year == year
            and len(layout_names) == 1
            and name in names
            and course
        ):
            exact = [
                row for row in recent
                if norm(row["college"]) == name
                and norm(row["branch"]) == branch
                and norm(row.get("source_branch_code")) == course
                and len(row["recovered_course_codes"]) <= 1
            ]

            if len(exact) == 1:
                return "EXACT_IDENTITY_CANDIDATE", exact, names

        return "AMBIGUOUS_CAMPUS", [], names'''
)

source = replace(
    source,
    """            exam, year, identity, colleges
        )""",
    """            exam, year, identity, colleges,
            known_source_scope=source_scope_match
        )"""
)

source = replace(
    source,
    """            if not old:
                continue

            same_scope_compared += 1""",
    """            if not old:
                if source_scope_match:
                    record_error("ARCHIVED_SCOPE_RANK_MISSING", row)
                continue

            same_scope_compared += 1"""
)

source = replace(
    source,
    '        "version": VERSION,',
    '''        "version": VERSION,
        "validation_revision": VALIDATION_REVISION,'''
)

changes[name] = source

print("SAME_YEAR_IDENTITY_RULE: PREPARED")

# ==========================================
# 4. Recalculate old PDF validation reports
# ==========================================

name = base + "pdf_routes.py"
source = read(name)

source = replace(
    source,
    '''        if "identity_validation" in details:

            report = details["identity_validation"]
            stored = True

        else:

            report = validate(batch.rows, details)
            stored = False''',
    '''        # Preserve the original ingestion report, but
        # calculate inspection using the current rules.
        stored = "identity_validation" in details
        report = validate(batch.rows, details)'''
)

changes[name] = source

# ==========================================
# 5. Official PDF checksum verification engine
# ==========================================

create(base + "official_source_verification.py", r'''
"""Verify a staged PDF against a recorded official source."""

import json
import time
import hashlib

from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx

BASE = Path(__file__).resolve().parent

MAX_BYTES = 32 * 1024 * 1024

ALLOWED = {
    "COMEDK": "www.comedk.org",
    "KCET": "cetonline.karnataka.gov.in"
}

def now():
    return datetime.now(timezone.utc).isoformat()

def find_reference(scope, document_hash):

    catalogue = json.loads(
        (BASE / "official_sources_v604.json").read_text(
            encoding="utf-8"
        )
    )

    matches = [
        row for row in catalogue
        if all(
            row[key] == scope[key]
            for key in ("exam", "year", "round", "quota")
        )
        and row["sha256"] == document_hash
    ]

    if len(matches) != 1:
        return None

    return matches[0]

def verify(scope, document_hash):

    reference = find_reference(scope, document_hash)

    result = {
        "status": "REFERENCE_NOT_AVAILABLE",
        "checked_at": now(),
        "official_url": None,
        "expected_sha256": document_hash,
        "observed_sha256": None,
        "bytes": 0,
        "source_authorized": False,
        "production_approved": False
    }

    if reference is None:
        return result

    url = reference["url"]
    parsed = urlsplit(url)

    if not (
        parsed.scheme == "https"
        and parsed.hostname == ALLOWED.get(scope["exam"])
        and parsed.port in (None, 443)
        and not parsed.username
        and not parsed.password
        and not parsed.query
        and not parsed.fragment
        and parsed.path.lower().endswith(".pdf")
    ):
        result["status"] = "SOURCE_URL_REJECTED"
        return result

    result["official_url"] = url

    started = time.monotonic()
    digest = hashlib.sha256()
    prefix = bytearray()
    count = 0

    try:
        with httpx.Client(
            timeout=httpx.Timeout(20.0, connect=10.0),
            follow_redirects=False,
            trust_env=False,
            headers={
                "User-Agent": "EduGuide-Source-Verification/1.0",
                "Accept": "application/pdf",
                "Accept-Encoding": "identity"
            }
        ) as client:

            with client.stream("GET", url) as response:

                result["http_status"] = response.status_code

                if response.status_code != 200:
                    result["status"] = "OFFICIAL_SOURCE_HTTP_ERROR"
                    return result

                for block in response.iter_bytes(
                    chunk_size=65536
                ):

                    count += len(block)

                    if count > MAX_BYTES:
                        result["status"] = "DOCUMENT_TOO_LARGE"
                        return result

                    if time.monotonic() - started > 60:
                        result["status"] = "SOURCE_FETCH_TIMEOUT"
                        return result

                    if len(prefix) < 5:
                        prefix.extend(block[:5-len(prefix)])

                    digest.update(block)

    except httpx.HTTPError:

        result["status"] = "OFFICIAL_SOURCE_FETCH_FAILED"
        return result

    result["bytes"] = count
    result["observed_sha256"] = digest.hexdigest()

    if bytes(prefix) != b"%PDF-":
        result["status"] = "INVALID_OFFICIAL_PDF"
    elif digest.hexdigest() != document_hash:
        result["status"] = "OFFICIAL_DOCUMENT_HASH_MISMATCH"
    else:
        result["status"] = "OFFICIAL_PDF_HASH_MATCH"

    return result
''')

# ==========================================
# 6. Connect source verification to release review
# ==========================================

name = base + "release_governance.py"
source = read(name)

source = replace(
    source,
    'REVIEW_ACTION = "admission_release_review_v603"',
    '''REVIEW_ACTION = "admission_release_review_v603"
SOURCE_CHECK_ACTION = "official_pdf_verification_v604"'''
)

# Changed validation rules must invalidate old fingerprints.

source = replace(
    source,
    '''            "registry_sha256": identity["registry_sha256"]
        })''',
    '''            "registry_sha256": identity["registry_sha256"],
            "identity_report_sha256": digest(identity),
            "validation_revision": identity["validation_revision"]
        })'''
)

source = replace(
    source,
    '''        "identity_status": identity["status"],''',
    '''        "identity_status": identity["status"],
        "validation_revision": identity["validation_revision"],'''
)

source = replace(
    source,
    '''    result["can_record_review"] = (
        user.role == "super_admin"
    )''',
    '''    result["can_record_review"] = (
        user.role == "super_admin"
    )

    result["official_verification"] = latest_source_check(
        db, source_id, result["version_fingerprint"]
    )'''
)

source += r'''

def latest_source_check(db, source_id, fingerprint):

    events = db.scalars(
        select(AuditLog)
        .where(
            AuditLog.resource == source_id,
            AuditLog.action == SOURCE_CHECK_ACTION
        )
        .order_by(
            AuditLog.created_at.desc(),
            AuditLog.id.desc()
        )
        .limit(100)
    ).all()

    for event in events:
        if event.details.get("version_fingerprint") == fingerprint:
            return event.details

    return None


class OfficialSourceRequest(BaseModel):

    version_fingerprint: str = Field(
        pattern=r"^[a-f0-9]{64}$"
    )


@router.post("/pdf-imports/{source_id}/official-source-check")
def check_official_source(
    source_id: str,
    body: OfficialSourceRequest,
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(super_admin)
):

    from .official_source_verification import verify

    require_staging()
    response.headers["Cache-Control"] = "no-store"

    actor_id = user.id

    source, batch, audit = source_record(db, source_id)

    before = snapshot(source, batch, audit)

    if body.version_fingerprint != before["version_fingerprint"]:
        raise HTTPException(409, "Evidence version changed")

    # No database lock is held during the network fetch.
    db.rollback()

    result = verify(
        before["scope"],
        before["document_sha256"]
    )

    source, batch, audit = source_record(
        db, source_id, lock=True
    )

    after = snapshot(source, batch, audit)

    if before["version_fingerprint"] != after["version_fingerprint"]:
        raise HTTPException(409, "Evidence changed during verification")

    result["version_fingerprint"] = after["version_fingerprint"]

    event = AuditLog(
        actor_id=actor_id,
        action=SOURCE_CHECK_ACTION,
        resource=source_id,
        details=result
    )

    db.add(event)
    db.commit()

    return result
'''

changes[name] = source

# ==========================================
# 7. Add official verification to existing UI
# ==========================================

name = "frontend/src/components/PdfReleaseReview.jsx"
source = read(name)

source = replace(
    source,
    " async function review(decision){",
    """ async function verifyOfficial(){

  if(!data)return

  setBusy(true)
  setError('')
  setMessage('')

  try{

   const result=await api(
    '/admin/data/pdf-imports/'+
    encodeURIComponent(item.id)+
    '/official-source-check',{
     method:'POST',
     body:{
      version_fingerprint:data.version_fingerprint
     }
    }
   )

   setMessage('Official source check: '+readable(result.status))
   setData(await api(path))

  }catch(err){
   setError(err.message)
  }finally{
   setBusy(false)
  }
 }

 async function review(decision){"""
)

source = replace(
    source,
    "   <h4>Outstanding requirements</h4>",
    """   <h4>Official document verification</h4>

   {data.can_record_review&&
    <button type="button"
     className="btn btn-outline btn-sm"
     disabled={busy}
     onClick={verifyOfficial}>
     {busy?'Processing...':'Verify original official PDF'}
    </button>}

   {data.official_verification?<>
    <p>
     Result: {readable(data.official_verification.status)}
    </p>
    <p>
     Checked: {data.official_verification.checked_at}
    </p>

    {data.official_verification.official_url&&
     <p>
      <a href={data.official_verification.official_url}
       target="_blank" rel="noopener noreferrer">
       View recorded official source
      </a>
     </p>}

    <small style={{overflowWrap:'anywhere'}}>
     {data.official_verification.observed_sha256||
      'Remote checksum not available'}
    </small>
   </>:<p>No verification recorded for this evidence version.</p>}

   <p className="muted">
    A matching PDF checksum verifies document bytes only.
    It does not authorize publication.
   </p>

   <h4>Outstanding requirements</h4>"""
)

changes[name] = source

# ==========================================
# 8. Validate source syntax, backup and install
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

save(manifest, records)

for name, source in changes.items():
    (root / name).write_bytes(source.encode("utf-8"))
    print("UPDATED:", name)

print("OFFICIAL_SOURCE_V604_SOURCE: PASS")
print("PRODUCTION_APPROVED: NO")
