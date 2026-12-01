import csv
import hashlib
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

root = Path(sys.argv[1])
verify = root / "data/verification"

csv_path = root / "data/historical/COMEDK_2023_Round1.csv"
column_path = verify / "comedk-2023-r1-column-evidence-v2-20261124-155914-767131.csv"
geometry_path = verify / "comedk-2023-r1-column-summary-v2-20261124-155914-767131.json"
semantic_dir = verify / "comedk-2023-r1-semantic-review-20261124-160131-240843"
semantic_path = semantic_dir / "official-course-heading-evidence.csv"
semantic_summary_path = semantic_dir / "semantic-review-summary.json"

expected_csv = "64c03fd6dd861e2581e9f6dda5f2957ea4f64a6d73aa3468992442e7fbf2250f"

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))

for path in (
    csv_path,
    column_path,
    geometry_path,
    semantic_path,
    semantic_summary_path,
):
    if not path.is_file():
        raise RuntimeError("Missing evidence: " + str(path))

if sha(csv_path) != expected_csv:
    raise RuntimeError("Historical CSV checksum mismatch.")

geometry = json.loads(geometry_path.read_text(encoding="utf-8"))
semantic_summary = json.loads(semantic_summary_path.read_text(encoding="utf-8"))

if (
    geometry.get("geometry_reconciliation") != "PASS"
    or geometry.get("numeric_matches") != 1129
    or geometry.get("geometry_evidence_records") != 1129
    or semantic_summary.get("heading_evidence_records") != 54
):
    raise RuntimeError("Prior verification state is not as expected.")

source = rows(csv_path)
column = rows(column_path)
semantic = rows(semantic_path)

source_by_key = {}
for r in source:
    k = (
        r["college_code"].strip().upper(),
        r["category"].strip().upper(),
        int(r["closing_rank"]),
    )
    if k in source_by_key:
        raise RuntimeError("Duplicate historical numeric key: " + str(k))
    source_by_key[k] = r

column_by_key = {}
for r in column:
    k = (
        r["college_code"].strip().upper(),
        r["category"].strip().upper(),
        int(r["closing_rank"]),
    )
    if k in column_by_key:
        raise RuntimeError("Duplicate column-evidence key: " + str(k))
    column_by_key[k] = r

if set(source_by_key) != set(column_by_key):
    raise RuntimeError("CSV and column evidence key sets differ.")

semantic_by_code = {
    r["official_course_code"].strip(): r
    for r in semantic
}

print("\n========== CI SEMANTIC REVIEW ==========")

ci_rows = []
for k, evidence in column_by_key.items():
    if evidence["pdf_course_code"].strip() == "CI":
        src = source_by_key[k]
        ci_rows.append((k, src, evidence))

if len(ci_rows) != 53:
    raise RuntimeError("Expected 53 Round 1 CI records, found " + str(len(ci_rows)))

ci_internal = sorted({e["internal_branch_code"].strip() for _, _, e in ci_rows})
ci_names = sorted({s["branch"].strip() for _, s, _ in ci_rows})

print("CI_RECORDS:", len(ci_rows))
print("CI_INTERNAL_CODES:", ci_internal)
print("CI_CSV_NAMES:", ci_names)
print("CI_OFFICIAL_HEADING:", semantic_by_code["CI"]["official_heading_extracted"])
print(
    "CI_REVIEW:",
    "ALIAS_REQUIRED"
    if ci_names == ["Computer Science (AI & Machine Learning)"]
    else "UNEXPECTED_CSV_NAMES"
)

print("\n========== E164 REVA AM/RA REVIEW ==========")

e164 = []

for k, src in source_by_key.items():
    if k[0] != "E164":
        continue

    evidence = column_by_key[k]

    e164.append({
        "category": k[1],
        "rank": k[2],
        "official_code": evidence["pdf_course_code"].strip(),
        "internal_code": src["branch_code"].strip(),
        "branch": src["branch"].strip(),
        "page": int(evidence["pdf_page"]),
        "geometry": evidence["geometry_check"].strip(),
    })

if not e164:
    raise RuntimeError("No E164 records found.")

e164.sort(key=lambda r: (r["official_code"], r["category"], r["rank"]))

for r in e164:
    print(
        "PAGE={page} CATEGORY={category} RANK={rank} "
        "OFFICIAL={official_code} INTERNAL={internal_code} "
        "BRANCH={branch} GEOMETRY={geometry}".format(**r)
    )

am = [r for r in e164 if r["official_code"] == "AM"]
ra = [r for r in e164 if r["official_code"] == "RA"]

print("\nE164_AM_RECORDS:", len(am))
print("E164_RA_RECORDS:", len(ra))
print("E164_OTHER_RECORDS:", len(e164) - len(am) - len(ra))

print("\nOFFICIAL_AM_HEADING:", semantic_by_code["AM"]["official_heading_extracted"])
print("OFFICIAL_RA_HEADING:", semantic_by_code["RA"]["official_heading_extracted"])
print(
    "OFFICIAL_NOTICE:",
    "E164-REVA UNIVERSITY-AM-AUTOMATION AND ROBOTICS ENGINEERING "
    "IS NOW CHANGED TO RA-ROBOTICS AND AUTOMATION"
)

if am and ra:
    reva_status = "BOTH_AM_AND_RA_PRESENT_FOR_E164_REVIEW_REQUIRED"
elif ra and not am:
    reva_status = "E164_USES_RA_CONSISTENT_WITH_NOTICE"
elif am and not ra:
    reva_status = "E164_USES_AM_DESPITE_NOTICE_REVIEW_REQUIRED"
else:
    reva_status = "NO_E164_AM_OR_RA_CUTOFF_RECORD"

print("E164_NOTICE_RECONCILIATION:", reva_status)

print("\n========== SEMANTIC DECISION SUMMARY ==========")

decision = {
    "dataset": "COMEDK_2023_Round1.csv",
    "numeric_reconciliation": "PASS_1129_OF_1129",
    "geometry_reconciliation": "PASS_1129_OF_1129",
    "course_columns": 54,
    "ci_records": len(ci_rows),
    "ci_official_name": "Computer Science & Engineering (Artificial Intelligence & Machine Learning)",
    "ci_csv_name": ci_names[0] if len(ci_names) == 1 else ci_names,
    "ci_status": "PROPOSE_ALIAS_PENDING_APPROVAL",
    "e164_am_records": len(am),
    "e164_ra_records": len(ra),
    "e164_notice_status": reva_status,
    "semantic_validation": "NEEDS_REVIEW",
    "database_validation": "NOT_YET_PERFORMED",
    "final_verdict": "NEEDS_REVIEW",
    "publication_authorized": False,
    "source_csv_modified": False,
    "database_modified": False,
    "created_at_utc": datetime.now(timezone.utc).isoformat(),
}

stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
out = verify / ("comedk-2023-r1-ci-reva-review-" + stamp + ".json")

with out.open("x", encoding="utf-8") as f:
    json.dump(decision, f, indent=2)

print("CI_STATUS:", decision["ci_status"])
print("E164_NOTICE_STATUS:", reva_status)
print("REPORT:", out)
print("DATABASE_VALIDATION: PENDING")
print("FINAL_VERDICT: NEEDS_REVIEW")
print("DATABASE_WRITES: NONE")
print("SOURCE_CSV_CHANGES: NONE")
print("PUBLICATION: NONE")
