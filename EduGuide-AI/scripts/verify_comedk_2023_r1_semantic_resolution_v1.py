import csv
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

root = Path(sys.argv[1])
verify = root / "data/verification"

csv_path = root / "data/historical/COMEDK_2023_Round1.csv"

geometry_path = (
    verify /
    "comedk-2023-r1-column-summary-v2-20261124-155914-767131.json"
)

column_path = (
    verify /
    "comedk-2023-r1-column-evidence-v2-20261124-155914-767131.csv"
)

ci_reva_path = (
    verify /
    "comedk-2023-r1-ci-reva-review-20261124-160348-122286.json"
)

semantic_dir = (
    verify /
    "comedk-2023-r1-semantic-review-20261124-160131-240843"
)

semantic_summary = semantic_dir / "semantic-review-summary.json"

visual_dir = (
    verify /
    "comedk-2023-r1-e164-visual-review-20261124-213540"
)

visual_files = [
    visual_dir / "page11_am_official_heading.png",
    visual_dir / "page11_e164_cutoff_rows.png",
    visual_dir / "page11_reva_am_to_ra_notice.png",
]

expected_csv_sha = (
    "64c03fd6dd861e2581e9f6dda5f2957e"
    "a4f64a6d73aa3468992442e7fbf2250f"
)

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def read_csv(path):
    with path.open(
        encoding="utf-8-sig",
        newline=""
    ) as f:
        return list(csv.DictReader(f))

required = [
    csv_path,
    geometry_path,
    column_path,
    ci_reva_path,
    semantic_summary,
] + visual_files

for path in required:
    if not path.is_file():
        raise RuntimeError(
            "Required evidence missing: " + str(path)
        )

if sha(csv_path) != expected_csv_sha:
    raise RuntimeError(
        "Historical Round 1 CSV checksum mismatch."
    )

geometry = json.loads(
    geometry_path.read_text(encoding="utf-8")
)

ci_reva = json.loads(
    ci_reva_path.read_text(encoding="utf-8")
)

semantic = json.loads(
    semantic_summary.read_text(encoding="utf-8")
)

if (
    geometry.get("geometry_reconciliation") != "PASS"
    or geometry.get("numeric_matches") != 1129
    or geometry.get("geometry_evidence_records") != 1129
):
    raise RuntimeError(
        "Geometry evidence is not fully reconciled."
    )

if semantic.get("heading_evidence_records") != 54:
    raise RuntimeError(
        "Expected 54 official heading records."
    )

if ci_reva.get("ci_records") != 53:
    raise RuntimeError(
        "Expected 53 CI records."
    )

rows = read_csv(column_path)

e164_am = [
    r for r in rows
    if (
        r["college_code"].strip().upper() == "E164"
        and r["pdf_course_code"].strip().upper() == "AM"
    )
]

if len(e164_am) != 2:
    raise RuntimeError(
        "Expected exactly two E164 AM cutoff records."
    )

observed = sorted(
    (
        r["category"].strip().upper(),
        int(r["closing_rank"]),
        r["geometry_check"].strip().upper()
    )
    for r in e164_am
)

expected = [
    ("GM", 20419, "PASS"),
    ("KKR", 38907, "PASS"),
]

if observed != expected:
    raise RuntimeError(
        "E164 AM cutoff evidence differs from expected values."
    )

visual_hashes = []

for path in visual_files:
    visual_hashes.append({
        "file": str(path),
        "sha256": sha(path)
    })

resolution = {
    "dataset": "COMEDK_2023_Round1.csv",

    "historical_csv_sha256": expected_csv_sha,

    "numeric_reconciliation": {
        "status": "PASS",
        "records": 1129,
        "gm": 819,
        "kkr": 310
    },

    "geometry_reconciliation": {
        "status": "PASS",
        "records": 1129,
        "official_course_columns": 54,
        "geometry_issues": 0
    },

    "ci_resolution": {
        "official_course_code": "CI",

        "official_name": (
            "Computer Science & Engineering "
            "(Artificial Intelligence & Machine Learning)"
        ),

        "historical_csv_name": (
            "Computer Science (AI & Machine Learning)"
        ),

        "internal_branch_code": "CSAIML",
        "affected_records": 53,

        "decision": (
            "HISTORICAL_NAME_ACCEPTED_AS_ALIAS"
        ),

        "source_csv_change_required": False
    },

    "e164_reva_resolution": {
        "college_code": "E164",
        "college_name": "Reva University",

        "source_pdf_course_code": "AM",

        "source_pdf_heading": (
            "Automation & Robotics Engineering"
        ),

        "official_notice": (
            "E164-REVA UNIVERSITY-AM-AUTOMATION "
            "AND ROBOTICS ENGINEERING IS NOW CHANGED "
            "TO RA-ROBOTICS AND AUTOMATION"
        ),

        "canonical_course_code": "RA",

        "canonical_course_name": (
            "Robotics & Automation"
        ),

        "affected_cutoffs": [
            {
                "category": "GM",
                "closing_rank": 20419
            },
            {
                "category": "KKR",
                "closing_rank": 38907
            }
        ],

        "decision": (
            "PRESERVE_AM_AS_SOURCE_PROVENANCE;"
            "CANONICALIZE_E164_ONLY_TO_RA"
        ),

        "global_am_to_ra_mapping": False,
        "source_csv_change_required": False
    },

    "visual_evidence": visual_hashes,

    "semantic_validation": (
        "PASS_WITH_DOCUMENTED_ALIAS_AND_E164_RENAME"
    ),

    "database_validation": "NOT_YET_PERFORMED",

    "final_verdict": "NEEDS_REVIEW",

    "publication_authorized": False,

    "source_csv_modified": False,
    "database_modified": False,

    "created_at_utc": (
        datetime.now(timezone.utc).isoformat()
    )
}

stamp = datetime.now(
    timezone.utc
).strftime("%Y%m%d-%H%M%S-%f")

output = verify / (
    "comedk-2023-r1-semantic-resolution-"
    + stamp
    + ".json"
)

with output.open(
    "x",
    encoding="utf-8"
) as f:
    json.dump(
        resolution,
        f,
        indent=2
    )

print(
    "\n========== ROUND 1 SEMANTIC RESOLUTION =========="
)

print("NUMERIC_RECONCILIATION: PASS 1129/1129")
print("GEOMETRY_RECONCILIATION: PASS 1129/1129")
print("OFFICIAL_COURSE_COLUMNS: 54/54")

print(
    "CI: ALIAS APPROVED FOR 53 RECORDS"
)

print(
    "E164_AM_SOURCE_RECORDS: 2"
)

print(
    "E164_AM_GM_RANK: 20419"
)

print(
    "E164_AM_KKR_RANK: 38907"
)

print(
    "E164_CANONICAL_CODE: RA"
)

print(
    "E164_CANONICAL_NAME: Robotics & Automation"
)

print(
    "GLOBAL_AM_TO_RA_MAPPING: FALSE"
)

print(
    "SEMANTIC_VALIDATION: "
    "PASS_WITH_DOCUMENTED_ALIAS_AND_E164_RENAME"
)

print("REPORT:", output)

print("DATABASE_VALIDATION: PENDING")
print("FINAL_VERDICT: NEEDS_REVIEW")
print("DATABASE_WRITES: NONE")
print("SOURCE_CSV_CHANGES: NONE")
print("PUBLICATION: NONE")
