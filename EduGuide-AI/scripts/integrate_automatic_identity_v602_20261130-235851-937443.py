import sys
import json
import gzip
import hashlib
import subprocess
import runpy
import unicodedata

from pathlib import Path
from collections import defaultdict, Counter
from urllib.parse import urlsplit

root, out = map(Path, sys.argv[1:3])
mode, api = sys.argv[3:5]

manifest = out / "manifest.json"

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def load(path):
    return json.loads(
        path.read_text(encoding="utf-8-sig")
    )

def save(path, value):
    path.write_text(
        json.dumps(
            value,
            indent=2,
            ensure_ascii=False,
            allow_nan=False
        ),
        encoding="utf-8"
    )

def norm(value):
    return " ".join(
        unicodedata.normalize(
            "NFC", str(value or "")
        ).upper().split()
    )

if mode == "rollback":

    for name, entry in load(manifest).items():

        path = root / name

        actual = (
            sha(path.read_bytes())
            if path.exists() else None
        )

        if actual == entry["before"]:
            continue

        assert actual == entry["after"], name

        if entry["before"] is None:
            path.unlink()
        else:
            path.write_bytes(
                (out / "backups" / name).read_bytes()
            )

    print("ROLLBACK: PASS")
    sys.exit(0)

# ==========================================
# 1. Existing runtime protection
# ==========================================

info = json.loads(
    subprocess.check_output(
        ["docker", "inspect", api],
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
assert db.username == "candidate_test"
assert db.path == "/candidate_admission_test"
assert info["State"]["Running"]

print("ISOLATED_RUNTIME: PASS")

# ==========================================
# 2. Reuse completed historical intelligence
# ==========================================

v = root / "data/verification"

identity = v / (
    "production-identity-v1-20261127-211043-356694"
)

sources = v / (
    "source-provenance-v58-20261130-233945-203288"
)

comedk = v / (
    "comedk-identity-v59-20261130-234435-024475"
)

kcet = v / (
    "kcet-identity-v591-20261130-234847-818826"
)

for directory in (sources, comedk, kcet):
    assert load(
        directory / "summary.json"
    )["production_approved"] is False

with gzip.open(
    identity / "programme-registry.json.gz",
    "rt",
    encoding="utf-8"
) as stream:
    registry = json.load(stream)

assert registry["production_approved"] is False

P = {}

for entry in registry["programmes"]:

    row = dict(entry["identity"])

    pid = row["internal_programme_id"]

    row["records"] = entry["records"]
    row["recovered_course_codes"] = []
    row["proposed_kea_codes"] = []

    P[pid] = row

assert len(P) == 12851

assert sum(
    row["records"] for row in P.values()
) == 261778

overlay = load(
    sources / "resolved-source-overlay.json"
)

assert overlay["production_approved"] is False

D = {
    row["slot"]: row
    for row in overlay["datasets"]
}

assert len(D) == 44

def programme_key(row):

    return (
        int(row["year"]),
        norm(row["college_code"]),
        norm(row["college"]),
        norm(row["branch"]),
        norm(row.get("source_branch_code"))
    )

comedk_index = defaultdict(list)

for pid, row in P.items():

    if row["exam"] == "COMEDK":
        comedk_index[
            programme_key(row)
        ].append(pid)

recovered = defaultdict(set)
course_rows = 0

with (
    comedk / "course-evidence.jsonl"
).open(encoding="utf-8") as stream:

    for line in stream:

        row = json.loads(line)

        assert row["production_approved"] is False

        dataset = D[row["slot"]]

        assert dataset["exam"] == "COMEDK"

        assert row["csv_sha256"] == dataset["csv_sha256"]

        assert row["pdf_sha256"] in {
            p["sha256"]
            for p in dataset["matched_pdf_snapshots"]
        }

        course_rows += 1

        if not row["official_code"]:
            continue

        key = programme_key({
            **row,
            "source_branch_code": row["branch_code"]
        })

        ids = comedk_index[key]

        assert len(ids) == 1, key

        recovered[ids[0]].add(
            row["official_code"]
        )

assert course_rows == 9724

for pid, codes in recovered.items():
    P[pid]["recovered_course_codes"] = sorted(codes)

matrix = load(
    kcet / "kea-course-code-candidates.json"
)

assert len(matrix) == 1027

for row in matrix:

    assert row["production_approved"] is False
    assert row["official_kea_code"] is None

    for pid in row["linked_internal_programme_ids"]:

        assert P[pid]["exam"] == "KCET"
        assert P[pid]["year"] == 2025

        P[pid]["proposed_kea_codes"].append(
            row["proposed_kea_code"]
        )

# ==========================================
# 3. Exact historical rank reference index
# ==========================================

ranks = defaultdict(list)
counts = Counter()
samples = {}

with gzip.open(
    identity / "candidate-programme-references.jsonl.gz",
    "rt",
    encoding="utf-8"
) as stream:

    for line in stream:

        row = json.loads(line)

        pid = row["internal_programme_id"]
        programme = P[pid]
        dataset = D[row["slot"]]

        assert row["csv_sha256"] == dataset["csv_sha256"]
        assert programme["exam"] == dataset["exam"]
        assert programme["year"] == dataset["year"]
        assert row["round"] == dataset["round"]
        assert row["quota"] == dataset["quota"]

        ranks[pid].append([
            row["round"],
            row["quota"],
            row["category"],
            row["closing_rank"],
            row["slot"]
        ])

        counts[row["slot"]] += 1

        if programme["exam"] not in samples:

            samples[programme["exam"]] = {
                "programme": programme,
                "reference": row,
                "dataset": dataset
            }

assert sum(counts.values()) == 261778

assert all(
    counts[slot] == dataset["records"]
    for slot, dataset in D.items()
)

bundle = {
    "version": "automatic-identity-v602",
    "production_approved": False,
    "programmes": list(P.values()),
    "ranks": ranks,
    "sources": [
        {
            "slot": row["slot"],
            "exam": row["exam"],
            "year": row["year"],
            "round": row["round"],
            "quota": row["quota"],
            "document_stage": row["document_stage"],
            "pdf_hashes": sorted({
                item["sha256"]
                for item in row["matched_pdf_snapshots"]
            })
        }
        for row in D.values()
    ]
}

raw = gzip.compress(
    json.dumps(
        bundle,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":")
    ).encode("utf-8"),
    mtime=0
)

print("HISTORICAL_PROGRAMMES:", len(P))
print("HISTORICAL_RANK_REFERENCES:", sum(counts.values()))

changes = {}

base = "backend/app/features/admissions/"

def create(name, value):

    assert not (root / name).exists(), name

    changes[name] = (
        value.encode("utf-8")
        if isinstance(value, str)
        else value
    )

def read(name):
    return (root / name).read_text(
        encoding="utf-8-sig"
    )

def replace(source, old, new):
    assert source.count(old) == 1, old
    return source.replace(old, new)

create(base + "identity_registry_v602.json.gz", raw)

create(
    base + "identity_registry_v602.sha256",
    sha(raw) + "\n"
)

# ==========================================
# 4. Automatic identity comparison engine
# ==========================================

engine = r'''
"""Historical identity checks for newly staged admission PDFs."""

import gzip
import json
import hashlib
import unicodedata

from pathlib import Path
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from collections import defaultdict, Counter

BASE = Path(__file__).resolve().parent
VERSION = "automatic-identity-v602"

def norm(value):
    return " ".join(
        unicodedata.normalize(
            "NFC", str(value or "")
        ).upper().split()
    )

@lru_cache(maxsize=1)
def registry():

    raw = (
        BASE / "identity_registry_v602.json.gz"
    ).read_bytes()

    expected = (
        BASE / "identity_registry_v602.sha256"
    ).read_text(encoding="utf-8").strip()

    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("Identity registry checksum mismatch")

    data = json.loads(gzip.decompress(raw))

    if (
        data["version"] != VERSION
        or data["production_approved"] is not False
    ):
        raise ValueError("Invalid identity registry state")

    colleges = defaultdict(list)

    for row in data["programmes"]:

        colleges[
            row["exam"],
            norm(row["college_code"])
        ].append(row)

    return data, colleges, expected

def programme_identity(row):

    return (
        norm(row["college_code"]),
        norm(row["college"]),
        norm(row["branch_code"]),
        norm(row["branch"])
    )

def compare_identity(exam, year, identity, colleges):

    code, name, course, branch = identity

    # Never use a future-year identity to resolve an
    # earlier historical upload.

    history = [
        row for row in colleges.get((exam, code), [])
        if row["year"] <= year
    ]

    if not history:
        return "NEW_COLLEGE_CODE", [], []

    latest_year = max(
        row["year"] for row in history
    )

    recent = [
        row for row in history
        if row["year"] == latest_year
    ]

    names = sorted({
        norm(row["college"]) for row in recent
    })

    if len(names) != 1:

        return "AMBIGUOUS_CAMPUS", [], names

    if name not in names:

        return "CAMPUS_NAME_CHANGE", [], names

    matches = [
        row for row in recent
        if norm(row["branch"]) == branch
    ]

    if not matches:

        return "NEW_OR_CHANGED_BRANCH", [], names

    if course:

        verified_code_matches = [
            row for row in matches
            if course in {
                norm(row.get("source_branch_code")),
                *map(
                    norm,
                    row["recovered_course_codes"]
                )
            }
        ]

        if verified_code_matches:

            matches = verified_code_matches

        elif any(
            row.get("source_branch_code")
            or row["recovered_course_codes"]
            or row["proposed_kea_codes"]
            for row in matches
        ):

            return "COURSE_CODE_REVIEW", [], names

        else:

            return "COURSE_CODE_UNCONFIRMED", [], names

    if len(matches) != 1:

        return "AMBIGUOUS_PROGRAMME", [], names

    selected = matches[0]

    if len(selected["recovered_course_codes"]) > 1:

        return "HISTORICAL_CODE_CONFLICT", [], names

    return "EXACT_IDENTITY_CANDIDATE", matches, names

def validate(rows, summary):

    data, colleges, checksum = registry()

    exam = summary["exam"]
    year = int(summary["year"])
    round_no = int(summary["round_no"])
    quota = summary["quota"]
    digest = summary["pdf_sha256"]

    expected_scope = (
        exam, year, round_no, quota
    )

    known_sources = [
        row for row in data["sources"]
        if digest in row["pdf_hashes"]
    ]

    source_scope_match = any(
        (
            row["exam"],
            row["year"],
            row["round"],
            row["quota"]
        ) == expected_scope
        for row in known_sources
    )

    errors = Counter()
    examples = []
    grouped = defaultdict(list)
    duplicate_keys = set()

    def record_error(reason, row=None):

        errors[reason] += 1

        if len(examples) < 50:

            examples.append({
                "reason": reason,
                "college_code": (
                    row.get("college_code")
                    if row else None
                ),
                "branch": (
                    row.get("branch")
                    if row else None
                ),
                "source_page": (
                    row.get("source_page")
                    if row else None
                )
            })

    if known_sources and not source_scope_match:
        record_error("KNOWN_PDF_SCOPE_MISMATCH")

    if len(rows) != summary["records"]:
        record_error("RECORD_COUNT_MISMATCH")

    if not rows:
        record_error("EMPTY_EXTRACTION")

    for row in rows:

        try:

            scope = (
                row["exam"],
                int(row["year"]),
                int(row["round"]),
                row["quota"]
            )

            if (
                scope != expected_scope
                or row["source_sha256"] != digest
            ):
                record_error("ROW_SCOPE_MISMATCH", row)
                continue

            rank = Decimal(str(row["closing_rank"]))

            if not rank.is_finite() or rank <= 0:
                raise ValueError("Invalid rank")

            if exam == "COMEDK":
                if rank != rank.to_integral_value():
                    raise ValueError("Fractional COMEDK rank")

            elif rank.as_tuple().exponent < -6:
                raise ValueError("KCET rank precision exceeded")

            identity = programme_identity(row)

            if not (
                identity[0]
                and identity[1]
                and identity[3]
                and norm(row["category"])
            ):
                raise ValueError("Incomplete identity")

            key = (
                *identity,
                norm(row["category"])
            )

            if key in duplicate_keys:
                record_error("DUPLICATE_CUTOFF_KEY", row)

            duplicate_keys.add(key)
            grouped[identity].append(row)

        except (
            ValueError, KeyError,
            TypeError, InvalidOperation
        ):

            record_error("INVALID_CUTOFF_ROW", row)

    programme_counts = Counter()
    affected_records = Counter()
    review = []
    same_scope_compared = 0

    for identity, programme_rows in grouped.items():

        status, matches, names = compare_identity(
            exam, year, identity, colleges
        )

        programme_counts[status] += 1
        affected_records[status] += len(programme_rows)

        if status != "EXACT_IDENTITY_CANDIDATE":

            if len(review) < 100:

                review.append({
                    "status": status,
                    "college_code": identity[0],
                    "college": identity[1],
                    "course_code": identity[2],
                    "branch": identity[3],
                    "records": len(programme_rows),
                    "historical_campus_names": names[:5]
                })

            continue

        historical = matches[0]

        # Compare ranks only within the identical
        # year, round, quota, category and candidate
        # programme identity.

        if historical["year"] != year:
            continue

        pid = historical["internal_programme_id"]

        previous = defaultdict(set)

        for rnd, q, category, rank, slot in (
            data["ranks"].get(pid, [])
        ):

            if rnd == round_no and q == quota:

                previous[category].add(
                    Decimal(rank)
                )

        for row in programme_rows:

            old = previous.get(row["category"])

            if not old:
                continue

            same_scope_compared += 1

            if len(old) != 1:

                record_error(
                    "HISTORICAL_RANK_CONFLICT",
                    row
                )

            elif Decimal(
                str(row["closing_rank"])
            ) not in old:

                record_error(
                    "SAME_SCOPE_RANK_CHANGE",
                    row
                )

    technical_pass = (
        summary.get("technical_validation") == "PASS"
        and summary.get(
            "independent_cell_verification", {}
        ).get("status") == "PASS"
        and summary.get(
            "numeric_reconciliation", {}
        ).get("status") == "PASS"
    )

    if not technical_pass:
        record_error("TECHNICAL_VALIDATION_NOT_PASSED")

    exceptions = sum(
        count for status, count in programme_counts.items()
        if status != "EXACT_IDENTITY_CANDIDATE"
    )

    return {
        "version": VERSION,
        "registry_sha256": checksum,

        "status": (
            "VALIDATION_REVIEW_REQUIRED" if errors
            else "IDENTITY_REVIEW_REQUIRED" if exceptions
            else "READY_FOR_SOURCE_AUTHORIZATION"
        ),

        "records_examined": len(rows),
        "programme_count": len(grouped),

        "programme_status_counts": dict(
            programme_counts
        ),

        "affected_record_counts": dict(
            affected_records
        ),

        "identity_exception_programmes": exceptions,

        "same_scope_rank_comparisons":
            same_scope_compared,

        "source_status": (
            "KNOWN_ARCHIVED_PDF"
            if source_scope_match
            else "KNOWN_PDF_SCOPE_MISMATCH"
            if known_sources
            else "NEW_SOURCE_AUTHENTICITY_PENDING"
        ),

        "validation_errors": dict(errors),
        "validation_examples": examples,
        "identity_review_examples": review,

        "examples_truncated": (
            exceptions > len(review)
            or sum(errors.values()) > len(examples)
        ),

        "category_fallback": False,
        "round_fallback": False,

        "source_authorized": False,
        "cross_year_equivalence_approved": False,
        "production_approved": False,
        "predictions_updated": False
    }
'''

create(base + "automatic_identity.py", engine)

# ==========================================
# 5. Connect existing PDF ingestion
# ==========================================

name = base + "pdf_routes.py"
source = read(name)

assert "automatic_identity" not in source

anchor = '''        import_id = uuid.uuid4().hex
        source_id = uuid.uuid4().hex'''

source = replace(
    source,
    anchor,
    '''        # Automatic identity checks before staging.
        if get_settings().real_staging:

            from .automatic_identity import validate

            try:
                summary["identity_validation"] = validate(
                    rows, summary
                )

            except (OSError, ValueError, KeyError, TypeError):

                raise HTTPException(
                    503,
                    "Historical identity registry unavailable"
                )

            # New uploads must not enter student forecasts
            # until the source release workflow authorizes them.

            issues = list(summary["issues"])

            issues.append(
                "IDENTITY_RELEASE_AUTHORIZATION_REQUIRED"
            )

            if summary["identity_validation"]["status"] != (
                "READY_FOR_SOURCE_AUTHORIZATION"
            ):

                issues.append(
                    "AUTOMATIC_IDENTITY_REVIEW_REQUIRED"
                )

            summary["issues"] = list(dict.fromkeys(issues))
            summary["status"] = "pdf_needs_review"

''' + anchor
)

source += '''

# Read-only inspection of existing and newly staged PDFs.

from fastapi import Response

@router.get("/pdf-imports/{source_id}/identity-validation")
def inspect_pdf_identity(
    source_id: str,
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(admin_user)
):

    from .automatic_identity import validate

    response.headers["Cache-Control"] = "no-store"

    if not get_settings().real_staging:
        raise HTTPException(503, "Identity workspace unavailable")

    result = db.execute(
        select(AdmissionSource, DataImport, AuditLog)
        .join(
            DataImport,
            DataImport.id == AdmissionSource.import_id
        )
        .join(
            AuditLog,
            AuditLog.resource == AdmissionSource.id
        )
        .where(
            AdmissionSource.id == source_id,
            AuditLog.action == ACTION
        )
        .limit(1)
    ).first()

    if result is None:
        raise HTTPException(404, "PDF import not found")

    source, batch, audit = result

    details = audit.details

    try:

        if "identity_validation" in details:

            report = details["identity_validation"]
            stored = True

        else:

            report = validate(batch.rows, details)
            stored = False

    except (OSError, ValueError, KeyError, TypeError):

        raise HTTPException(
            503, "Identity evidence unavailable"
        )

    return {
        "id": source.id,
        "report_stored_at_ingestion": stored,
        "inspection_read_only": True,
        **report
    }
'''

changes[name] = source.encode("utf-8")

# ==========================================
# 6. Admin upload interface
# ==========================================

create(
    "frontend/src/components/PdfIdentityReview.jsx",
    r'''
import React,{useState} from 'react'
import {api} from '../lib/api'

function label(value){
 return String(value||'').replaceAll('_',' ')
}

export default function PdfIdentityReview({item}){

 const [report,setReport]=useState(
  item.identity_validation||null
 )
 const [busy,setBusy]=useState(false)
 const [error,setError]=useState('')

 async function inspect(){
  setBusy(true)
  setError('')
  try{
   setReport(await api(
    '/admin/data/pdf-imports/'+
    encodeURIComponent(item.id)+
    '/identity-validation'
   ))
  }catch(err){
   setError(err.message)
  }finally{
   setBusy(false)
  }
 }

 return <section className="admin-panel"
  style={{padding:16,margin:'16px 0'}}>

  <h3>Automatic identity validation</h3>

  {!report&&<button type="button"
   className="btn btn-outline btn-sm"
   disabled={busy}
   onClick={inspect}>
   {busy?'Checking historical evidence...':'Inspect programme identities'}
  </button>}

  {error&&<p role="alert">{error}</p>}

  {report&&<>

   <strong>{label(report.status)}</strong>

   <div className="stats-grid" style={{margin:'16px 0'}}>
    {[
     ['Records checked',report.records_examined],
     ['Programmes',report.programme_count],
     ['Identity exceptions',report.identity_exception_programmes],
     ['Same-scope rank comparisons',
      report.same_scope_rank_comparisons]
    ].map(([name,value])=>
     <div key={name} className="stat-card">
      <span>{name}</span>
      <strong>{Number(value||0).toLocaleString('en-IN')}</strong>
     </div>
    )}
   </div>

   <p>Source: {label(report.source_status)}</p>

   <h4>Identity classification</h4>

   {Object.entries(report.programme_status_counts||{}).map(
    ([status,count])=>
     <p key={status}>{label(status)}: {count}</p>
   )}

   {!!Object.keys(report.validation_errors||{}).length&&<>
    <h4>Validation exceptions</h4>
    {Object.entries(report.validation_errors).map(
     ([reason,count])=>
      <p key={reason}>{label(reason)}: {count}</p>
    )}
   </>}

   {!!report.identity_review_examples?.length&&
    <details>
     <summary>Programme review examples</summary>
     <div className="table-wrap">
      <table className="data-table">
       <thead><tr>
        <th>College</th>
        <th>Branch</th>
        <th>Review reason</th>
       </tr></thead>
       <tbody>
        {report.identity_review_examples.map((row,i)=>
         <tr key={i}>
          <td>{row.college_code} — {row.college}</td>
          <td>{row.branch}</td>
          <td>{label(row.status)}</td>
         </tr>
        )}
       </tbody>
      </table>
     </div>
    </details>}

   {!!report.validation_examples?.length&&
    <details>
     <summary>Validation error examples</summary>
     {report.validation_examples.map((row,i)=>
      <p key={i}>
       {label(row.reason)} — {row.college_code||'Document'}
       {row.branch?` / ${row.branch}`:''}
       {row.source_page?` / Page ${row.source_page}`:''}
      </p>
     )}
    </details>}

   {report.examples_truncated&&<p className="muted">
    Examples are limited. The counts include all detected cases.
   </p>}

   <p className="muted">
    Identity candidates are not approved equivalences.
    Source authorization is pending. Student predictions
    have not been updated by this check.
   </p>

  </>}

 </section>
}
'''
)

name = "frontend/src/pages/AdminDataIntegrity.jsx"
source = read(name)

assert "PdfIdentityReview" not in source

source = (
    "import PdfIdentityReview from "
    "'../components/PdfIdentityReview'\n"
    + source
)

source = replace(
    source,
    "     <p>Document stage: {result.document_stage}</p>",
    """     <p>Document stage: {result.document_stage}</p>

     <PdfIdentityReview key={result.id} item={result}/>"""
)

source = replace(
    source,
    "         <summary>Validation details</summary>",
    """         <summary>Validation details</summary>

         <PdfIdentityReview item={item}/>"""
)

changes[name] = source.encode("utf-8")

# ==========================================
# 7. Test engine against real historical data
# ==========================================

test_dir = out / "engine-test"
test_dir.mkdir(exist_ok=True)

(test_dir / "automatic_identity.py").write_text(
    engine, encoding="utf-8"
)

(test_dir / "identity_registry_v602.json.gz").write_bytes(
    raw
)

(test_dir / "identity_registry_v602.sha256").write_text(
    sha(raw), encoding="utf-8"
)

validate = runpy.run_path(
    str(test_dir / "automatic_identity.py")
)["validate"]

from decimal import Decimal

for exam, sample in samples.items():

    p = sample["programme"]
    r = sample["reference"]
    d = sample["dataset"]

    digest = d["matched_pdf_snapshots"][0]["sha256"]

    row = {
        "exam": exam,
        "year": p["year"],
        "round": r["round"],
        "quota": r["quota"],
        "college_code": p["college_code"],
        "college": p["college"],
        "branch": p["branch"],
        "branch_code": p["source_branch_code"],
        "category": r["category"],
        "closing_rank": r["closing_rank"],
        "source_sha256": digest
    }

    summary = {
        "exam": exam,
        "year": p["year"],
        "round_no": r["round"],
        "quota": r["quota"],
        "pdf_sha256": digest,
        "records": 1,

        # Isolated unit-test inputs, not a claim
        # of new document verification.

        "technical_validation": "PASS",
        "independent_cell_verification": {
            "status": "PASS"
        },
        "numeric_reconciliation": {
            "status": "PASS"
        }
    }

    result = validate([row], summary)

    assert result["records_examined"] == 1
    assert result["source_status"] == "KNOWN_ARCHIVED_PDF"
    assert result["production_approved"] is False

    wrong_scope = dict(row)

    wrong_scope["year"] += 1

    rejected = validate([wrong_scope], summary)

    assert rejected["validation_errors"][
        "ROW_SCOPE_MISMATCH"
    ] == 1

    duplicate = validate(
        [row, row],
        {**summary, "records": 2}
    )

    assert duplicate["validation_errors"][
        "DUPLICATE_CUTOFF_KEY"
    ] == 1

    print("HISTORICAL_REFERENCE_TEST:", exam, "PASS")

# ==========================================
# 8. Backup and install
# ==========================================

records = {}

for name, content in changes.items():

    if name.endswith(".py"):
        compile(content.decode("utf-8"), name, "exec")

    path = root / name

    before = (
        path.read_bytes()
        if path.exists() else None
    )

    if before is not None:

        backup = out / "backups" / name
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_bytes(before)

    records[name] = {
        "before": sha(before) if before is not None else None,
        "after": sha(content)
    }

save(manifest, records)

for name, content in changes.items():

    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)

    print("UPDATED:", name)

print("AUTOMATIC_IDENTITY_SOURCE: PASS")
print("FORECAST_RELEASE_AUTHORIZATION: REQUIRED")
