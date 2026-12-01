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

def create(name, content):
    path = ROOT / name
    assert not path.exists(), name
    changes[name] = content

def replace_once(source, old, new):
    assert source.count(old) == 1, old
    return source.replace(old, new)

# ==========================================
# 1. Reuse the successful 2026 extractor.
# ==========================================

extractors = sorted(
    (ROOT / "scripts").glob("extract_admission_2026_*.py")
)

assert len(extractors) == 1, (
    "Expected one existing 2026 extractor",
    [p.name for p in extractors]
)

existing = extractors[0]

source = existing.read_text(
    encoding="utf-8-sig"
).replace("\r\n", "\n")

assert source.count("\ndef main():") == 1

# Retain extraction functions, not the historical
# one-time acquisition workflow.

source = source.split("\ndef main():")[0]

source = replace_once(
    source,
    '                            "year": 2026,',
    '                            "year": source["year"],'
)

source = replace_once(
    source,
    '''        assert len(expected_categories) == (
            37 if quota == "GENERAL" else 34
        )''',
    '''        from app.core.admission_scope import CATEGORY_SETS

        known = [
            set(CATEGORY_SETS[f"KCET_{period}_{quota}"])
            for period in ("OLD", "2026")
        ]

        assert set(expected_categories) in known, (
            "Unsupported category vocabulary"
        )'''
)

# Remove document-specific 2026 rank anchors.
# Future documents must not be compared with
# hardcoded numerical values from old PDFs.

start = source.index(
    "    anchor_category, anchor_branch, anchor_rank = ANCHORS[slot]"
)

end = source.index(
    "    csv_path = out /", start
)

source = source[:start] + source[end:]

source = replace_once(
    source,
    '        "pilot_anchor_pass": anchor_pass,\n',
    ''
)

source = replace_once(
    source,
    "and not duplicates and anchor_pass",
    "and not duplicates"
)

source += r'''

# ==========================================
# Uploaded PDF adapter
# ==========================================

from app.core.admission_scope import CATEGORY_SETS

MAX_PAGES = 500
MAX_RECORDS = 150000


def inspect_document(path, exam, year, round_no, quota):

    issues = []

    with pdfplumber.open(path) as pdf:

        pages = len(pdf.pages)

        if not 1 <= pages <= MAX_PAGES:
            raise ValueError("PDF page count outside supported limits")

        first = pdf.pages[0]

        text = clean(first.extract_text())

        if not text:
            raise ValueError("Scanned or unreadable PDF")

        if exam == "COMEDK":

            match = re.search(
                r"round\s+(\d+)\s+allotment",
                text, re.I
            )

            notified = re.search(
                r"notified\s+on\s+(\d{1,2}[./-]\d{1,2}[./-]\d{4})",
                text, re.I
            )

            if not match or int(match.group(1)) != round_no:
                raise ValueError("COMEDK round does not match selection")

            if not notified:
                raise ValueError("COMEDK notification date not identified")

            published = datetime.strptime(
                re.sub(r"[/-]", ".", notified.group(1)),
                "%d.%m.%Y"
            ).date()

            if published.year != year:
                raise ValueError("COMEDK document year mismatch")

            if published > datetime.now(timezone.utc).date():
                raise ValueError("Future publication date")

            if not re.search(r"engineering", text, re.I):
                raise ValueError("Engineering document not identified")

            if re.search(
                r"provisional|mock allotment",
                text[:300], re.I
            ):
                issues.append("DOCUMENT_FINALITY_REVIEW")

            stage = "POST_ROUND_ALLOTMENT"
            category_header = None

        else:

            if "KARNATAKA EXAMINATIONS AUTHORITY" not in text.upper():
                raise ValueError("KEA document heading not identified")

            match = re.search(
                r"UGCET\s*-\s*(\d{4})",
                text, re.I
            )

            if not match or int(match.group(1)) != year:
                raise ValueError("KEA document year mismatch")

            if not re.search(
                r"cut.off ranks for engineering",
                text, re.I
            ):
                raise ValueError("Engineering cutoff document not identified")

            if quota == "GENERAL":

                if not re.search(
                    r"seat type:\s*rest of karnataka",
                    text, re.I
                ):
                    raise ValueError("General quota heading mismatch")

            else:

                if not re.search(
                    r"seat type:.*?(?:kalyana|hyderabad)\s+karnataka",
                    text, re.I
                ):
                    raise ValueError("HK quota heading mismatch")

            heading = re.split(
                r"Seat Type:", text, maxsplit=1, flags=re.I
            )[0]

            detected_round = None

            for pattern, number in (
                (r"\b(?:first round|round\s*1)\b", 1),
                (r"\b(?:second round|round\s*2)\b", 2),
                (r"\b(?:third round|round\s*3)\b", 3)
            ):

                if re.search(pattern, heading, re.I):
                    detected_round = number
                    break

            if detected_round is None:

                issues.append("ROUND_NOT_EXPLICIT_IN_DOCUMENT")

            elif detected_round != round_no:

                raise ValueError("KEA round does not match selection")

            if re.search(r"provisional", heading, re.I):

                stage = "PROVISIONAL"
                issues.append("PROVISIONAL_ALLOTMENT")

            else:

                stage = "ALLOTMENT_FINALITY_REVIEW"
                issues.append("DOCUMENT_FINALITY_REVIEW")

            published = None

            category_header = None

            for table in first.find_tables(SETTINGS):

                matrix = table.extract(
                    x_tolerance=1, y_tolerance=2
                )

                if not matrix:
                    continue

                header = [clean(x) for x in matrix[0]]

                if compact(header[0]) == "coursename":
                    category_header = header
                    break

            if not category_header:
                raise ValueError("KEA category header not identified")

            observed = [
                x.upper() for x in category_header[1:]
            ]

            supported = [
                set(CATEGORY_SETS[f"KCET_{period}_{quota}"])
                for period in ("OLD", "2026")
            ]

            if (
                len(observed) != len(set(observed))
                or set(observed) not in supported
            ):
                raise ValueError("Unrecognized category layout")

    return {
        "path": str(path),
        "sha256": sha(path),
        "pages": pages,
        "year": year,
        "document_stage": stage,
        "publication_date": (
            published.isoformat() if published else None
        ),
        "table_samples": [
            {"header": category_header}
        ] if category_header else [],
        "metadata_issues": issues
    }


def reconcile_cells(rows, raw_path, exam):

    positions = {}
    errors = []

    with raw_path.open(encoding="utf-8") as handle:

        for line in handle:

            item = json.loads(line)
            matrix = item["matrix"]

            if not matrix:
                continue

            header = [clean(x) for x in matrix[0]]

            if exam == "KCET":

                if compact(header[0]) != "coursename":
                    continue

                first_rank_column = 1

            else:

                if [
                    compact(x) for x in header[:3]
                ] != [
                    "collegecode",
                    "collegename",
                    "seatcategory"
                ]:
                    continue

                first_rank_column = 3

            for rn, cells in enumerate(matrix[1:], 2):

                for cn in range(first_rank_column, len(cells)):

                    try:
                        rank = parse_rank(cells[cn], exam)
                    except ValueError:
                        continue

                    if rank is not None:

                        key = (
                            item["page"],
                            item["table"],
                            rn,
                            cn
                        )

                        positions[key] = rank

    extracted = {}

    for row in rows:

        key = (
            row["source_page"],
            row["table_index"],
            row["row_index"],
            row["column_index"]
        )

        if key in extracted:
            errors.append("Duplicate source position")

        extracted[key] = Decimal(row["closing_rank"])

    missing = len(set(positions) - set(extracted))
    extra = len(set(extracted) - set(positions))

    mismatches = sum(
        positions[key] != extracted[key]
        for key in positions.keys() & extracted.keys()
    )

    return {
        "numeric_source_cells": len(positions),
        "missing_cells": missing,
        "extra_cells": extra,
        "rank_mismatches": mismatches,
        "duplicate_positions": len(errors),
        "status": (
            "PASS" if rows and not (
                missing or extra or mismatches or errors
            ) else "FAIL"
        ),
        "independent_pdf_extraction": False
    }


def process_pdf(path, output, exam, year, round_no, quota):

    path = Path(path)
    output = Path(output)

    slot = f"{exam}-{year}-R{round_no}"

    if exam == "KCET":
        slot += "-" + quota

    source = inspect_document(
        path, exam, year, round_no, quota
    )

    report = extract((
        slot, source, str(output)
    ))

    csv_path = output / (slot + ".csv")

    with csv_path.open(
        encoding="utf-8", newline=""
    ) as handle:

        rows = list(csv.DictReader(handle))

    if len(rows) > MAX_RECORDS:
        raise ValueError("Maximum extracted record count exceeded")

    for row in rows:

        row["year"] = int(row["year"])
        row["round"] = int(row["round"])
        row["source_page"] = int(row["source_page"])
        row["table_index"] = int(row["table_index"])
        row["row_index"] = int(row["row_index"])
        row["column_index"] = int(row["column_index"])
        row["branch_code"] = row["branch_code"] or None
        row["production_approved"] = False

        if row["year"] != year or row["round"] != round_no:
            raise ValueError("Extracted scope mismatch")

    review = json.loads(
        (output / (slot + "-review.json")).read_text(
            encoding="utf-8"
        )
    )

    reconciliation = reconcile_cells(
        rows,
        output / (slot + "-raw-tables.jsonl"),
        exam
    )

    issues = list(source["metadata_issues"])

    issues.extend(
        "EXTRACTION: " + str(x)
        for x in report["issues_by_reason"]
    )

    if report["duplicate_keys"]:
        issues.append("DUPLICATE_PROGRAMME_CATEGORY")

    if reconciliation["status"] != "PASS":
        issues.append("NUMERIC_RECONCILIATION_FAILED")

    if not rows:
        issues.append("NO_CUTOFF_RECORDS")

    technical_pass = bool(
        rows
        and report["review_issues"] == 0
        and report["duplicate_keys"] == 0
        and reconciliation["status"] == "PASS"
    )

    summary = {
        "exam": exam,
        "year": year,
        "round_no": round_no,
        "quota": quota,
        "document_stage": source["document_stage"],
        "publication_date": source["publication_date"],
        "pdf_sha256": source["sha256"],
        "pages": source["pages"],
        "records": len(rows),
        "colleges": report["colleges"],
        "category_counts": report["category_counts"],
        "fractional_ranks": report["fractional_ranks"],
        "missing_branch_codes": sum(
            not r["branch_code"] for r in rows
        ),
        "duplicate_keys": report["duplicate_keys"],
        "extraction_issues": report["review_issues"],
        "numeric_reconciliation": reconciliation,
        "technical_validation": (
            "PASS" if technical_pass else "FAIL"
        ),
        "issues": issues,
        "issue_examples": review["issues"][:25],
        "production_approved": False,
        "predictions_updated": False,
        "source_authenticity_verified": False
    }

    summary["status"] = (
        "pdf_candidate"
        if technical_pass and not issues
        else "pdf_needs_review"
    )

    save(output / "result.json", {
        "summary": summary,
        "rows": rows
    })

    return summary


if __name__ == "__main__":

    path, output, exam, year, round_no, quota = sys.argv[1:]

    process_pdf(
        path, output, exam,
        int(year), int(round_no), quota
    )
'''

create(
    "backend/app/features/admissions/pdf_extractor.py",
    source
)

# ==========================================
# 2. PDF upload API
# Existing import and source tables reused.
# ==========================================

create(
    "backend/app/features/admissions/pdf_routes.py",
    r'''
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import uuid

from pathlib import Path
from datetime import date

from fastapi import (
    APIRouter, Depends, File, Form,
    HTTPException, UploadFile
)

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import admin_user
from app.core.models import (
    User, DataImport, AdmissionSource, AuditLog
)

from app.integrations.r2 import store

router = APIRouter(
    prefix="/admin/data",
    tags=["Cutoff PDF ingestion"]
)

MAX_BYTES = 32 * 1024 * 1024

ACTION = "stage_cutoff_pdf_v1"


@router.get("/pdf-imports")
def pdf_imports(
    db: Session = Depends(get_db),
    user: User = Depends(admin_user)
):

    rows = db.execute(
        select(AdmissionSource, AuditLog)
        .join(AuditLog, AuditLog.resource == AdmissionSource.id)
        .where(AuditLog.action == ACTION)
        .order_by(AdmissionSource.created_at.desc())
        .limit(100)
    ).all()

    return [{
        "id": source.id,
        "status": source.status,
        **audit.details
    } for source, audit in rows]


@router.post("/pdf-imports", status_code=201)
def upload_cutoff_pdf(
    file: UploadFile = File(...),
    exam: str = Form(...),
    year: int = Form(...),
    round_no: int = Form(...),
    quota: str = Form(...),
    db: Session = Depends(get_db),
    user: User = Depends(admin_user)
):

    exam = exam.strip().upper()
    quota = quota.strip().upper()

    if exam not in {"KCET", "COMEDK"}:
        raise HTTPException(422, "Unsupported examination")

    if not 2022 <= year <= date.today().year + 2:
        raise HTTPException(422, "Unsupported admission year")

    if not 1 <= round_no <= (4 if exam == "COMEDK" else 3):
        raise HTTPException(422, "Unsupported counselling round")

    if quota not in {"GENERAL", "HK"}:
        raise HTTPException(422, "Invalid quota")

    if exam == "COMEDK" and quota != "GENERAL":
        raise HTTPException(422, "COMEDK does not use the KCET HK quota")

    filename = (
        file.filename or ""
    ).replace("\\", "/").rsplit("/", 1)[-1]

    if (
        not filename.lower().endswith(".pdf")
        or len(filename) > 200
        or not re.fullmatch(r"[\w. ()-]+", filename)
    ):
        raise HTTPException(422, "Select a valid PDF file")

    try:

        raw = file.file.read(MAX_BYTES + 1)

    finally:

        file.file.close()

    if len(raw) > MAX_BYTES:
        raise HTTPException(413, "Maximum PDF size is 32 MB")

    if not raw.startswith(b"%PDF-"):
        raise HTTPException(422, "Invalid PDF content")

    digest = hashlib.sha256(raw).hexdigest()

    previous = db.scalar(
        select(AdmissionSource).where(
            AdmissionSource.upload_sha256 == digest,
            AdmissionSource.exam == exam,
            AdmissionSource.year == year,
            AdmissionSource.round == f"Round {round_no}",
            AdmissionSource.quota == quota,
            AdmissionSource.status.in_([
                "pdf_candidate", "pdf_needs_review"
            ])
        )
    )

    if previous:

        raise HTTPException(
            409, "This exact PDF is already staged for this scope"
        )

    with tempfile.TemporaryDirectory(
        prefix="eduguide-cutoff-"
    ) as directory:

        work = Path(directory)
        path = work / "source.pdf"
        path.write_bytes(raw)

        try:

            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "app.features.admissions.pdf_extractor",
                    str(path),
                    str(work),
                    exam,
                    str(year),
                    str(round_no),
                    quota
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=420,
                check=False
            )

        except subprocess.TimeoutExpired:

            raise HTTPException(
                422,
                "PDF processing exceeded its time limit"
            )

        result_file = work / "result.json"

        if result.returncode != 0 or not result_file.exists():

            raise HTTPException(
                422,
                "PDF layout or document scope not supported. "
                "Check the exam, year, round, quota and original document."
            )

        output = json.loads(
            result_file.read_text(encoding="utf-8")
        )

        summary = output["summary"]
        rows = output["rows"]

        if (
            summary["pdf_sha256"] != digest
            or summary["records"] != len(rows)
            or summary["production_approved"] is not False
        ):
            raise HTTPException(500, "Extraction integrity check failed")

        import_id = uuid.uuid4().hex
        source_id = uuid.uuid4().hex

        prefix = f"imports/cutoff-pdf/{import_id}"

        try:

            object_key = store(
                raw,
                prefix + "/source.pdf",
                "application/pdf"
            )

            evidence_keys = []

            for evidence in sorted(work.glob("*-raw-tables.jsonl")):

                evidence_keys.append(store(
                    evidence.read_bytes(),
                    prefix + "/raw-tables.jsonl",
                    "application/x-ndjson"
                ))

        except Exception:

            raise HTTPException(
                503, "Private document storage unavailable"
            )

        batch = DataImport(
            id=import_id,
            filename=filename,
            object_key=object_key,
            status=summary["status"],
            rows=rows,
            errors=summary["issues"],
            uploaded_by=user.id
        )

        source = AdmissionSource(
            id=source_id,
            import_id=import_id,
            upload_sha256=digest,
            document_sha256=digest,
            exam=exam,
            year=year,
            round=f"Round {round_no}",
            quota=quota,
            publication_date=summary["publication_date"],
            status=summary["status"],
            is_current=False
        )

        summary["filename"] = filename

        db.add(batch)
        db.flush()

        db.add(source)
        db.flush()

        db.add(AuditLog(
            actor_id=user.id,
            action=ACTION,
            resource=source_id,
            details={
                **summary,
                "evidence_keys": evidence_keys
            }
        ))

        db.commit()

        return {
            "id": source_id,
            **summary,
            "preview": rows[:10]
        }
'''
)

main = "backend/app/main.py"

changes[main] = read(main).rstrip() + '''


# Automatic cutoff PDF ingestion.
from app.features.admissions.pdf_routes import router as pdf_import_router

app.include_router(pdf_import_router, prefix="/api/v1")
'''

requirements = "backend/requirements.txt"

req = read(requirements)

if not any(
    line.lower().startswith("pdfplumber")
    for line in req.splitlines()
):

    changes[requirements] = (
        req.rstrip() + "\npdfplumber>=0.11,<0.12\n"
    )

# ==========================================
# 3. Existing main admin page.
# No separate reviewer interface.
# ==========================================

admin = "frontend/src/pages/AdminDataIntegrity.jsx"

old_admin = read(admin)

assert "export default function AdminDataIntegrity" in old_admin

changes[admin] = r'''
import React,{useEffect,useState} from 'react'
import {api} from '../lib/api'
import {Button,Field,notify} from '../components/UI'

export default function AdminDataIntegrity(){

 const [items,setItems]=useState([])
 const [file,setFile]=useState(null)
 const [exam,setExam]=useState('KCET')
 const [year,setYear]=useState(new Date().getFullYear())
 const [round,setRound]=useState('1')
 const [quota,setQuota]=useState('GENERAL')
 const [busy,setBusy]=useState(false)
 const [result,setResult]=useState(null)
 const [error,setError]=useState('')
 const [fileKey,setFileKey]=useState(0)

 const load=async()=>{
   try{
     setItems(await api('/admin/data/pdf-imports'))
   }catch(e){
     setError(e.message)
   }
 }

 useEffect(()=>{load()},[])

 const upload=async e=>{
   e.preventDefault()

   if(!file)return

   if(file.size>32*1024*1024){
     setError('Maximum PDF size is 32 MB.')
     return
   }

   const body=new FormData()

   body.append('file',file)
   body.append('exam',exam)
   body.append('year',String(year))
   body.append('round_no',round)
   body.append('quota',quota)

   setBusy(true)
   setError('')
   setResult(null)

   try{

     const response=await api('/admin/data/pdf-imports',{
       method:'POST',body
     })

     setResult(response)
     setFile(null)
     setFileKey(x=>x+1)

     notify.success('PDF processed and staged')

     await load()

   }catch(e){

     setError(e.message)

   }finally{

     setBusy(false)

   }
 }

 return <div className="admin-panel" style={{padding:24}}>
   <h2>Upload cutoff PDFs</h2>

   <p className="muted">
     Upload official KEA or COMEDK cutoff documents.
     EduGuide extracts and validates admission records automatically.
   </p>

   <form onSubmit={upload}
     style={{display:'grid',gap:16,margin:'24px 0'}}>

     <div className="form-grid">

       <Field label="Entrance examination">
         <select className="input select" value={exam}
           disabled={busy}
           onChange={e=>{
             setExam(e.target.value)
             setQuota('GENERAL')
             setRound('1')
           }}>
           <option value="KCET">KCET / KEA</option>
           <option value="COMEDK">COMEDK</option>
         </select>
       </Field>

       <Field label="Admission year">
         <input className="input" type="number" required
           min="2022" max={new Date().getFullYear()+2}
           value={year} disabled={busy}
           onChange={e=>setYear(e.target.value)}/>
       </Field>

       <Field label="Counselling round">
         <select className="input select" value={round}
           disabled={busy}
           onChange={e=>setRound(e.target.value)}>
           {[1,2,3,...(exam==='COMEDK'?[4]:[])].map(n=>
             <option key={n} value={n}>Round {n}</option>
           )}
         </select>
       </Field>

       <Field label="Quota">
         <select className="input select" value={quota}
           disabled={busy}
           onChange={e=>setQuota(e.target.value)}>
           <option value="GENERAL">General / Rest of Karnataka</option>
           {exam==='KCET'&&
             <option value="HK">Kalyana Karnataka</option>
           }
         </select>
       </Field>

     </div>

     <Field label="Official cutoff document (PDF, up to 32 MB)">
       <input key={fileKey} required
         className="input" type="file"
         accept=".pdf,application/pdf" disabled={busy}
         onChange={e=>setFile(e.target.files?.[0]||null)}/>
     </Field>

     <Button type="submit" loading={busy} disabled={busy}>
       Extract and verify cutoff data
     </Button>

     {busy&&<p role="status">
       Processing the document. Large PDFs may take several minutes.
       Keep this page open.
     </p>}

   </form>

   {error&&<div role="alert" className="validation-errors">
     {error}
   </div>}

   {result&&<section className="admin-panel"
     style={{padding:18,marginBottom:20}}>

     <h3>Extraction results</h3>

     <p>{result.filename}</p>

     <div className="stats-grid">
       {[
         ['Extracted records',result.records],
         ['Colleges',result.colleges],
         ['Pages processed',result.pages],
         ['Duplicate keys',result.duplicate_keys]
       ].map(([label,value])=>
         <div className="stat-card" key={label}>
           <span>{label}</span>
           <strong>{value}</strong>
         </div>
       )}
     </div>

     <p>Technical validation: {result.technical_validation}</p>

     <p>Numeric reconciliation:
       {' '}{result.numeric_reconciliation.status}
     </p>

     <p>Document stage: {result.document_stage}</p>

     {!!result.issues?.length&&<>
       <h4>Outstanding issues</h4>
       {result.issues.map((issue,i)=>
         <p key={i}>{issue.replaceAll('_',' ')}</p>
       )}
     </>}

     <p className="muted">
       Data stored successfully. Source authorization and
       prediction refresh are not enabled yet.
     </p>

     <div className="table-wrap">
       <table className="data-table">
         <thead><tr>
           <th>College</th>
           <th>Branch</th>
           <th>Category</th>
           <th>Closing rank</th>
         </tr></thead>

         <tbody>{result.preview?.map((row,i)=>
           <tr key={i}>
             <td>{row.college}</td>
             <td>{row.branch}</td>
             <td>{row.category}</td>
             <td>{row.closing_rank}</td>
           </tr>
         )}</tbody>
       </table>
     </div>

   </section>}

   <h3>Previously uploaded PDFs</h3>

   {!items.length&&<p className="muted">
     No PDFs uploaded through the new workflow yet.
     Existing historical records remain preserved.
   </p>}

   {items.map(item=>
     <section className="admin-panel" key={item.id}
       style={{padding:16,margin:'12px 0'}}>

       <strong>{item.filename}</strong>

       <p>{item.exam} · {item.year} · Round {item.round_no}
         {' '}· {item.quota}</p>

       <p>{Number(item.records).toLocaleString('en-IN')} records
         {' '}· {item.technical_validation}</p>

       <p>{item.status==='pdf_candidate'
         ?'Extraction passed — source authorization pending'
         :'Staged with unresolved issues'}</p>

       <details>
         <summary>Validation details</summary>

         <p style={{overflowWrap:'anywhere'}}>
           PDF checksum: {item.pdf_sha256}
         </p>

         <p>Numeric reconciliation:
           {' '}{item.numeric_reconciliation?.status}</p>

         {item.issues?.map((x,i)=><p key={i}>{x}</p>)}
       </details>

     </section>
   )}

 </div>
}
'''

# ==========================================
# 4. Safe installation and evidence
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

def checksum(raw):
    return hashlib.sha256(raw).hexdigest()

manifest = {
    name: {
        "before": (
            checksum(originals[name])
            if name in originals else None
        ),
        "after": checksum((ROOT / name).read_bytes())
    }
    for name in changes
}

(OUT / "source-change-manifest.json").write_text(
    json.dumps(manifest, indent=2),
    encoding="utf-8"
)

print("EXISTING_EXTRACTOR:", existing.name)

for name in changes:
    print("PATCHED:", name)

print("PDF_INGESTION_SOURCE_INTEGRATION: PASS")
print("SEPARATE_REVIEWER_UI: NONE")
print("DATABASE_MIGRATION_REQUIRED: NO")
