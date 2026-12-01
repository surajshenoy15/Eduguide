import csv
import json
import hashlib
import sys
import re
from pathlib import Path
from datetime import datetime, timezone
from collections import Counter, defaultdict

root = Path(sys.argv[1])
verify = root / "data/verification"
csv_file = root / "data/historical/COMEDK_2023_Round2.csv"

pdf_name = (
    "Round2 Phase2 Cut-Off Ranks After Engineering "
    "Allotment Notified on 09.08.2023.pdf"
)

pdf_sha = "ec419027b97926a7d37b21b68189b6bb1c9a2abf46b720107df2a8a3a99e2126"
csv_sha = "f6fe5ef42af71cff2bb3f9a1b4a54318da547f4cad75aecd2700ebc352077b7d"

audit_file = verify / "comedk-2023-r2-right-edge-audit-20261123-223432-200602.csv"
heading_file = verify / "comedk-2023-r2-official-heading-evidence-20261123-223747-420329.csv"
db_file = verify / "comedk-2023-r2-db-check-20261123-224706-171159.json"
failed_file = verify / "comedk-2023-r2-provenance-20261123-231616-484347.json"

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def load_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))

def normalized(text):
    return re.sub(r"[^a-z0-9]", "", str(text).lower())

for path in (csv_file, audit_file, heading_file, db_file, failed_file):
    if not path.is_file():
        raise RuntimeError("Missing evidence: " + str(path))

pdfs = [
    p for p in (root / "data/pdfs").rglob("*.pdf")
    if p.name.casefold() == pdf_name.casefold()
]

if len(pdfs) != 1:
    raise RuntimeError("Expected exactly one official Phase 2 PDF.")

if digest(pdfs[0]) != pdf_sha or digest(csv_file) != csv_sha:
    raise RuntimeError("Source checksum mismatch.")

rows = load_csv(csv_file)
audit = load_csv(audit_file)
headings = load_csv(heading_file)

db = json.loads(db_file.read_text(encoding="utf-8-sig"))
previous = json.loads(failed_file.read_text(encoding="utf-8-sig"))

print("\n========== VERIFY PREVIOUS EVIDENCE ==========")

if len(rows) != 583 or len(audit) != 583 or len(headings) != 90:
    raise RuntimeError("Unexpected source or evidence count.")

if not all([
    db.get("database_equivalence") == "PASS",
    db.get("matched_records") == 583,
    db.get("missing_in_database") == 0,
    db.get("extra_in_database") == 0,
    db.get("csv_sha256") == csv_sha,
    db.get("pdf_sha256") == pdf_sha,
    db.get("source_status") == "staged",
    db.get("import_status") == "staged",
    db.get("published_cutoffs") == 0
]):
    raise RuntimeError("Prior database verification is not valid.")

anchors = Counter()

for row in headings:
    if row["official_code_anchor_found"].lower() != "true":
        raise RuntimeError("Official heading anchor missing.")
    anchors[row["course_code"]] += 1

if len(anchors) != 45 or any(n != 2 for n in anchors.values()):
    raise RuntimeError("Official heading coverage incomplete.")

previous_issues = previous.get("issues", [])

if (
    len(previous_issues) != 583
    or any(
        issue[1] != "COURSE_CODE_MISMATCH"
        for issue in previous_issues
    )
):
    raise RuntimeError(
        "Previous manifest contains issues beyond the incorrect "
        "direct code comparison. Review manually."
    )

print("PDF_SOURCE: PASS")
print("CSV_SOURCE: PASS")
print("PDF_COLUMN_AUDIT: 583")
print("DB_EQUIVALENCE: 583")
print("OFFICIAL_HEADING_ANCHORS: 45")
print("PREVIOUS_FALSE_ASSUMPTION_ERRORS:", len(previous_issues))

print("\n========== VALIDATE SOURCE-TO-AUDIT RECORDS ==========")

by_line = {}

for r in audit:
    line = int(r["csv_line"])
    if line in by_line:
        raise RuntimeError("Duplicate audit line.")
    by_line[line] = r

internal_to_pdf = defaultdict(set)
pdf_to_internal = defaultdict(set)
code_and_name_to_pdf = defaultdict(set)
pdf_to_names = defaultdict(set)

records = []
used_pdf_codes = set()

previous_by_line = {}

for issue in previous_issues:
    line = int(issue[0])
    if line in previous_by_line:
        raise RuntimeError("Duplicate previous issue line.")
    previous_by_line[line] = issue

for line, row in enumerate(rows, 2):
    a = by_line.get(line)

    if a is None or a["status"] != "EDGE_COLUMN_ASSIGNED":
        raise RuntimeError("Missing or unresolved PDF column at line " + str(line))

    internal = row["branch_code"].strip().upper()
    official = a["pdf_course_code"].strip().upper()
    branch = row["branch"].strip()

    if (
        row["exam"] != "COMEDK"
        or row["year"] != "2023"
        or row["round"] != "Round 2"
        or row["category"].strip().upper() != "GM"
    ):
        raise RuntimeError("Invalid CSV metadata at line " + str(line))

    if (
        row["college_code"].strip().upper()
        != a["college_code"].strip().upper()
        or int(row["closing_rank"]) != int(a["rank"])
        or normalized(branch) != normalized(a["csv_branch"])
    ):
        raise RuntimeError("PDF-to-CSV mismatch at line " + str(line))

    issue = previous_by_line.get(line)

    if (
        issue is None
        or issue[2] != internal
        or issue[3] != official
    ):
        raise RuntimeError("Previous error does not match actual identifiers.")

    if official not in anchors:
        raise RuntimeError("Unrecognized PDF course code: " + official)

    used_pdf_codes.add(official)
    internal_to_pdf[internal].add(official)
    pdf_to_internal[official].add(internal)
    code_and_name_to_pdf[(internal, normalized(branch))].add(official)
    pdf_to_names[official].add(normalized(branch))

    records.append({
        "csv_line": line,
        "college_code": row["college_code"],
        "rank": row["closing_rank"],
        "csv_branch": branch,
        "internal_branch_code": internal,
        "official_pdf_course_code": official,
        "pdf_page": a["pdf_page"],
        "relationship": "DISTINCT_CODE_NAMESPACES"
    })

if len(used_pdf_codes) != 45:
    raise RuntimeError("PDF course-code coverage is incomplete.")

print("ALL_CSV_PDF_RECORDS: 583/583")
print("OFFICIAL_PDF_CODES_USED:", len(used_pdf_codes))
print("UNIQUE_INTERNAL_CODES:", len(internal_to_pdf))

print("\n========== CHECK IDENTIFIER RELATIONSHIPS ==========")

internal_multi = {
    code: sorted(codes)
    for code, codes in internal_to_pdf.items()
    if len(codes) > 1
}

pdf_multi = {
    code: sorted(codes)
    for code, codes in pdf_to_internal.items()
    if len(codes) > 1
}

pair_ambiguities = {
    str(key): sorted(codes)
    for key, codes in code_and_name_to_pdf.items()
    if len(codes) > 1
}

name_ambiguities = {
    code: sorted(names)
    for code, names in pdf_to_names.items()
    if len(names) > 1
}

print("INTERNAL_CODES_MAPPING_TO_MULTIPLE_PDF_CODES:", len(internal_multi))
print("PDF_CODES_WITH_MULTIPLE_INTERNAL_CODES:", len(pdf_multi))
print("INTERNAL_CODE_AND_NAME_AMBIGUITIES:", len(pair_ambiguities))
print("PDF_CODE_TO_BRANCH_NAME_AMBIGUITIES:", len(name_ambiguities))

for code, codes in sorted(internal_multi.items())[:15]:
    print("INTERNAL_MULTI:", code, "=>", codes)

for code, codes in sorted(pdf_multi.items())[:15]:
    print("PDF_MULTI:", code, "=>", codes)

for key, codes in list(pair_ambiguities.items())[:15]:
    print("PAIR_AMBIGUITY:", key, "=>", codes)

for code, names in sorted(name_ambiguities.items())[:15]:
    print("NAME_AMBIGUITY:", code, "=>", names)

print("\n========== SAVE CORRECTION AUDIT ==========")

stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")

crosswalk_path = verify / (
    "comedk-2023-r2-internal-code-crosswalk-" + stamp + ".csv"
)
addendum_path = verify / (
    "comedk-2023-r2-namespace-correction-" + stamp + ".json"
)

for path in (crosswalk_path, addendum_path):
    if path.exists():
        raise RuntimeError("Audit output already exists.")

with crosswalk_path.open("w", encoding="utf-8-sig", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=list(records[0]))
    writer.writeheader()
    writer.writerows(records)

addendum = {
    "batch": "COMEDK_2023_Round2.csv",
    "phase": "Phase 2",
    "category": "GM",
    "purpose": "Correct invalid cross-namespace identifier comparison",
    "original_failed_manifest": str(failed_file),
    "incorrect_assumption": (
        "EduGuide internal branch_code must equal "
        "COMEDK official PDF course code"
    ),
    "previous_issue_count": len(previous_issues),
    "previous_issue_classification": "INVALID_COMPARISON",
    "pdf_sha256": pdf_sha,
    "csv_sha256": csv_sha,
    "numeric_matches": 583,
    "column_assignments": 583,
    "prior_database_matches": 583,
    "official_course_codes": 45,
    "internal_codes": len(internal_to_pdf),
    "internal_code_to_pdf_code_multiple": internal_multi,
    "pdf_code_to_internal_code_multiple": pdf_multi,
    "code_and_name_pair_ambiguities": pair_ambiguities,
    "pdf_code_name_ambiguities": name_ambiguities,
    "crosswalk_report": str(crosswalk_path),
    "crosswalk_report_sha256": digest(crosswalk_path),
    "evidence": {
        "pdf_column_audit": str(audit_file),
        "official_heading_evidence": str(heading_file),
        "database_equivalence_report": str(db_file)
    },
    "independent_branch_name_visual_review": "PENDING",
    "live_database_rechecked": False,
    "phase1_kkr_coverage": "NOT_INCLUDED",
    "final_verdict": "NEEDS_REVIEW",
    "manual_review_required": True,
    "publication_authorized": False,
    "created_at_utc": datetime.now(timezone.utc).isoformat()
}

addendum_path.write_text(
    json.dumps(addendum, indent=2),
    encoding="utf-8"
)

print("CROSSWALK_REPORT:", crosswalk_path)
print("CORRECTION_ADDENDUM:", addendum_path)

print("\n========== FINAL RESULT ==========")
print("PREVIOUS_DIRECT_CODE_TEST: INVALID")
print("PDF_CSV_NUMERIC_EQUIVALENCE: PASS")
print("PDF_COLUMN_ASSIGNMENTS: PASS")
print("PRIOR_CSV_DATABASE_EQUIVALENCE: PASS")
print("SEMANTIC_BRANCH_REVIEW: PENDING")
print("FINAL_VERDICT: NEEDS_REVIEW")
print("DATABASE_WRITES: NONE")
print("SOURCE_CSV_CHANGES: NONE")
print("PUBLICATION: NONE")
