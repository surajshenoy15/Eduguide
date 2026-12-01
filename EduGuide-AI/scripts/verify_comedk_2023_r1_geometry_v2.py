import csv
import hashlib
import json
import re
import statistics
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import pdfplumber

root = Path(sys.argv[1])
verify = root / "data/verification"

pdf_path = verify / "official-snapshots/comedk-2023-round1-official-20230718.pdf"
csv_path = root / "data/historical/COMEDK_2023_Round1.csv"
numeric_path = verify / "comedk-2023-r1-pdf-numeric-records-20261123-183936-334974.csv"
audit_path = verify / "comedk-2023-r1-numeric-audit-20261123-183936-334974.json"

expected_pdf = "efd83e6b15494a76f608c74441b5b922f823fc11010e89729c08f4924321ebb5"
expected_csv = "64c03fd6dd861e2581e9f6dda5f2957ea4f64a6d73aa3468992442e7fbf2250f"

layouts = [
    "AD|AE|AG|AI|AL|AM|AS|AU|AVE|BM",
    "BP|BT|CA|CB|CBD|CD|CE|CG|CH|CI",
    "CIT|CM|CNW|COS|CSB|CS|CSD|CSI|CSS|CST|CV",
    "CY|DS|EC|ECS|EE|EIE|EI|ET|IC|IM",
    "INT|IS|IST|MD|ME|MR|MT|PTE|RA|RI|UO",
    "VD|VLS",
]

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))

def key(r):
    return (
        r["college_code"].strip().upper(),
        r["category"].strip().upper(),
        int(r["closing_rank"])
    )

def write_csv(path, fields, rows):
    with path.open("x", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)

if sha(pdf_path) != expected_pdf or sha(csv_path) != expected_csv:
    raise RuntimeError("Official PDF or historical CSV checksum mismatch.")

audit = json.loads(audit_path.read_text(encoding="utf-8"))

if (
    audit["numeric_reconciliation"] != "PASS"
    or audit["matched_records"] != 1129
    or audit["missing_from_pdf"] != 0
    or audit["extra_pdf_records"] != 0
):
    raise RuntimeError("Numeric audit has not passed.")

source_rows = read_csv(csv_path)
pdf_rows = read_csv(numeric_path)

if len(source_rows) != 1129 or len(pdf_rows) != 1129:
    raise RuntimeError("Unexpected source record count.")

source_index = {}
for row in source_rows:
    k = key(row)
    if k in source_index:
        raise RuntimeError("Duplicate CSV numeric key: " + str(k))
    source_index[k] = row

groups = defaultdict(list)
seen = set()

for record in pdf_rows:
    k = key(record)
    if k not in source_index or k in seen:
        raise RuntimeError("PDF numeric key mismatch or duplicate.")

    seen.add(k)
    page = int(record["pdf_page"])

    if not 1 <= page <= 78:
        raise RuntimeError("Invalid PDF page.")

    group = (page - 1) // 13

    if record["course_headers"] != layouts[group]:
        raise RuntimeError("Unexpected PDF headings on page " + str(page))

    source = source_index[k]
    groups[group].append({
        "page": page,
        "college_code": k[0],
        "category": k[1],
        "rank": k[2],
        "x1": float(record["rank_x1"]),
        "internal": source["branch_code"].strip(),
        "branch": source["branch"].strip(),
    })

if len(seen) != 1129:
    raise RuntimeError("Not all PDF ranks were reconciled.")

print("\n========== OFFICIAL HEADER POSITION CHECK ==========", flush=True)

header_checks = []
heading_pattern = re.compile(r"^([A-Z]{2,4})[-–]")
college_pattern = re.compile(r"E\d{3}")

with pdfplumber.open(pdf_path) as doc:
    for group in range(6):
        page_number = group * 13 + 1
        page = doc.pages[page_number - 1]
        words = page.extract_words()

        anchors = [w for w in words if college_pattern.fullmatch(w["text"])]
        if not anchors:
            raise RuntimeError("Missing college anchors on page " + str(page_number))

        first_y = min(float(w["top"]) for w in anchors)
        headings = []

        for w in words:
            if float(w["top"]) >= first_y:
                continue
            match = heading_pattern.match(w["text"])
            if match:
                headings.append((match.group(1), float(w["x0"])))

        headings.sort(key=lambda item: item[1])
        observed = [code for code, _ in headings]
        expected = layouts[group].split("|")
        passed = observed == expected

        header_checks.append({
            "group": group + 1,
            "page": page_number,
            "observed": observed,
            "expected": expected,
            "pass": passed
        })

        print("GROUP", group + 1, "PAGE", page_number,
              "HEADERS", "|".join(observed), "ORDER_MATCH", passed)

print("\n========== COLUMN RECONCILIATION ==========")

crosswalk = []
evidence = []
issues = []
shifted = []

for group in range(6):
    rows = groups[group]
    codes = layouts[group].split("|")
    by_internal = defaultdict(list)

    for row in rows:
        by_internal[row["internal"]].append(row)

    centers = []
    for internal, records in by_internal.items():
        center = statistics.median(r["x1"] for r in records)
        centers.append((internal, center))

    centers.sort(key=lambda item: item[1])

    print("\nGROUP:", group + 1)
    print("PAGES:", group * 13 + 1, "-", (group + 1) * 13)
    print("OFFICIAL_COLUMNS:", len(codes))
    print("INTERNAL_BRANCH_GROUPS:", len(centers))

    if len(codes) != len(centers):
        issues.append({"group": group + 1, "reason": "COLUMN_COUNT_MISMATCH"})
        continue

    internal_to_official = {}

    for index, (internal, center) in enumerate(centers):
        official = codes[index]
        records = by_internal[internal]
        names = sorted({r["branch"] for r in records})
        internal_to_official[internal] = official

        if len(names) != 1:
            issues.append({
                "group": group + 1,
                "official": official,
                "reason": "INCONSISTENT_CSV_BRANCH_NAMES",
                "names": names
            })

        entry = {
            "group": group + 1,
            "pdf_pages": "{}-{}".format(group * 13 + 1, (group + 1) * 13),
            "official_course_code": official,
            "internal_branch_code": internal,
            "csv_branch_name": " | ".join(names),
            "rank_count": len(records),
            "median_rank_x1": round(center, 2),
            "official_name_status": "PENDING_SEMANTIC_REVIEW"
        }
        crosswalk.append(entry)

        print("{:<4} -> {:<15} RANKS={:<4} X1={:<8.2f} {}".format(
            official, internal, len(records), center, " | ".join(names)
        ))

    center_map = dict(centers)

    for row in rows:
        distances = sorted(
            (abs(row["x1"] - center), internal)
            for internal, center in centers
        )

        closest_distance, closest_internal = distances[0]
        second_distance = distances[1][0]
        separation_margin = second_distance - closest_distance
        own_center = center_map[row["internal"]]
        own_distance = abs(row["x1"] - own_center)

        accepted = (
            closest_internal == row["internal"]
            and own_distance <= 28
            and separation_margin >= 7
        )

        if not accepted:
            issues.append({
                "group": group + 1,
                "page": row["page"],
                "college_code": row["college_code"],
                "category": row["category"],
                "rank": row["rank"],
                "reason": "GEOMETRY_AMBIGUITY",
                "own_distance": round(own_distance, 2),
                "margin": round(separation_margin, 2)
            })

        result = {
            "pdf_page": row["page"],
            "college_code": row["college_code"],
            "category": row["category"],
            "closing_rank": row["rank"],
            "pdf_course_code": internal_to_official[row["internal"]],
            "internal_branch_code": row["internal"],
            "rank_x1": round(row["x1"], 2),
            "column_median_x1": round(own_center, 2),
            "distance_from_column": round(own_distance, 2),
            "nearest_column_margin": round(separation_margin, 2),
            "geometry_check": "PASS" if accepted else "REVIEW"
        }

        evidence.append(result)

        if own_distance > 7:
            shifted.append(result)

print("\n========== SHIFTED RANK POSITIONS ==========")
print("SHIFTED_RECORDS:", len(shifted))

for item in sorted(shifted, key=lambda r: (r["pdf_page"], r["college_code"], r["closing_rank"])):
    print(
        "PAGE={pdf_page} COLLEGE={college_code} CATEGORY={category} "
        "RANK={closing_rank} OFFICIAL={pdf_course_code} "
        "INTERNAL={internal_branch_code} DISTANCE={distance_from_column} "
        "MARGIN={nearest_column_margin} RESULT={geometry_check}".format(**item)
    )

overall_pass = (
    len(crosswalk) == sum(len(x.split("|")) for x in layouts)
    and len(evidence) == 1129
    and not issues
    and all(x["pass"] for x in header_checks)
)

stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")

crosswalk_path = verify / ("comedk-2023-r1-course-crosswalk-v2-" + stamp + ".csv")
evidence_path = verify / ("comedk-2023-r1-column-evidence-v2-" + stamp + ".csv")
report_path = verify / ("comedk-2023-r1-column-summary-v2-" + stamp + ".json")

write_csv(
    crosswalk_path,
    [
        "group", "pdf_pages", "official_course_code",
        "internal_branch_code", "csv_branch_name",
        "rank_count", "median_rank_x1", "official_name_status"
    ],
    crosswalk
)

write_csv(
    evidence_path,
    [
        "pdf_page", "college_code", "category", "closing_rank",
        "pdf_course_code", "internal_branch_code", "rank_x1",
        "column_median_x1", "distance_from_column",
        "nearest_column_margin", "geometry_check"
    ],
    evidence
)

report = {
    "dataset": "COMEDK_2023_Round1.csv",
    "official_pdf_sha256": expected_pdf,
    "historical_csv_sha256": expected_csv,
    "numeric_matches": 1129,
    "official_columns": sum(len(x.split("|")) for x in layouts),
    "crosswalk_entries": len(crosswalk),
    "geometry_evidence_records": len(evidence),
    "shifted_records": shifted,
    "header_checks": header_checks,
    "issues": issues,
    "geometry_reconciliation": "PASS" if overall_pass else "NEEDS_REVIEW",
    "method_limitation": "Column centers inferred from CSV-linked rank geometry; official course-name semantic validation is separate.",
    "official_course_name_validation": "PENDING",
    "database_validation": "NOT_YET_PERFORMED",
    "crosswalk_report": str(crosswalk_path),
    "record_evidence_report": str(evidence_path),
    "final_verdict": "NEEDS_REVIEW",
    "publication_authorized": False,
    "created_at_utc": datetime.now(timezone.utc).isoformat()
}

with report_path.open("x", encoding="utf-8") as f:
    json.dump(report, f, indent=2)

print("\n========== FINAL SUMMARY ==========")
print("OFFICIAL_COURSE_COLUMNS:", report["official_columns"])
print("CROSSWALK_ENTRIES:", len(crosswalk))
print("RECORDS_CHECKED:", len(evidence))
print("GEOMETRY_ISSUES:", len(issues))
print("GEOMETRY_RECONCILIATION:", report["geometry_reconciliation"])

for item in issues[:15]:
    print("ISSUE:", item)

print("CROSSWALK_REPORT:", crosswalk_path)
print("COLUMN_EVIDENCE_REPORT:", evidence_path)
print("SUMMARY_REPORT:", report_path)
print("OFFICIAL_NAME_VERIFICATION: PENDING")
print("FINAL_VERDICT: NEEDS_REVIEW")
print("DATABASE_WRITES: NONE")
print("SOURCE_CSV_CHANGES: NONE")
print("PUBLICATION: NONE")
