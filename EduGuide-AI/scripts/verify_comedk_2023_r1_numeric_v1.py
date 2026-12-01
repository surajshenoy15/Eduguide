import csv
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import pdfplumber

root = Path(sys.argv[1])

pdf_path = (
    root / "data/verification/official-snapshots/"
    "comedk-2023-round1-official-20230718.pdf"
)

csv_path = root / "data/historical/COMEDK_2023_Round1.csv"
out_dir = root / "data/verification"

expected_pdf_sha = (
    "efd83e6b15494a76f608c74441b5b922f823fc11010e89729c08f4924321ebb5"
)

expected_csv_sha = (
    "64c03fd6dd861e2581e9f6dda5f2957ea4f64a6d73aa3468992442e7fbf2250f"
)

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))

def save_csv(path, fields, rows):
    if path.exists():
        raise RuntimeError("Output already exists: " + str(path))
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

print("\n========== SOURCE INTEGRITY ==========", flush=True)

if not pdf_path.is_file() or not csv_path.is_file():
    raise RuntimeError("Official snapshot or historical CSV missing.")

pdf_sha = sha(pdf_path)
csv_sha = sha(csv_path)

if pdf_sha != expected_pdf_sha:
    raise RuntimeError("Official PDF checksum mismatch.")

if csv_sha != expected_csv_sha:
    raise RuntimeError("Historical CSV checksum mismatch.")

csv_rows = read_csv(csv_path)

if len(csv_rows) != 1129:
    raise RuntimeError("Expected 1129 CSV records.")

expected_fields = {
    "exam", "year", "round", "college_code",
    "college", "branch_code", "branch",
    "category", "closing_rank"
}

if set(csv_rows[0]) != expected_fields:
    raise RuntimeError("Unexpected CSV column structure.")

csv_index = Counter()

for line, row in enumerate(csv_rows, 2):
    if (
        row["exam"] != "COMEDK"
        or row["year"] != "2023"
        or row["round"] != "Round 1"
    ):
        raise RuntimeError(
            "Unexpected CSV metadata on line " + str(line)
        )

    category = row["category"].strip().upper()

    if category not in ("GM", "KKR"):
        raise RuntimeError(
            "Unexpected category on line " + str(line)
        )

    key = (
        row["college_code"].strip().upper(),
        category,
        int(row["closing_rank"])
    )

    csv_index[key] += 1

print("PDF_SHA256:", pdf_sha)
print("CSV_SHA256:", csv_sha)
print("CSV_ROWS:", len(csv_rows))
print("CSV_GM:", sum(r["category"] == "GM" for r in csv_rows))
print("CSV_KKR:", sum(r["category"] == "KKR" for r in csv_rows))

print("\n========== EXTRACT OFFICIAL PDF RECORDS ==========", flush=True)

pdf_records = []
unresolved = []
page_report = []
header_groups = defaultdict(list)

college_pattern = re.compile(r"E\d{3}")
rank_pattern = re.compile(r"\d{1,7}")
header_pattern = re.compile(r"^([A-Z]{2,4})[-–]")

with pdfplumber.open(pdf_path) as doc:
    if len(doc.pages) != 78:
        raise RuntimeError("Expected exactly 78 PDF pages.")

    for page_no, page in enumerate(doc.pages, 1):
        words = page.extract_words()

        anchors = [
            w for w in words
            if college_pattern.fullmatch(w["text"])
        ]

        if not anchors:
            unresolved.append({
                "page": page_no,
                "college_code": "",
                "reason": "NO_COLLEGE_ANCHORS",
                "sample": ""
            })
            continue

        first_row_y = min(float(w["top"]) for w in anchors)

        headers = []

        for w in words:
            if float(w["top"]) >= first_row_y:
                continue

            match = header_pattern.match(w["text"])

            if match:
                headers.append((
                    match.group(1),
                    float(w["x0"])
                ))

        headers.sort(key=lambda x: x[1])

        codes = tuple(code for code, _ in headers)
        header_groups[codes].append(page_no)

        per_category = Counter()
        ranks_on_page = 0

        for anchor in anchors:
            anchor_y = float(anchor["top"])

            same_line = [
                w for w in words
                if abs(float(w["top"]) - anchor_y) <= 4
            ]

            category_candidates = [
                w for w in same_line
                if w["text"].upper() in ("GM", "KKR")
                and float(w["x0"]) > float(anchor["x1"]) + 25
            ]

            if len(category_candidates) != 1:
                unresolved.append({
                    "page": page_no,
                    "college_code": anchor["text"],
                    "reason": (
                        "CATEGORY_NOT_UNIQUELY_IDENTIFIED:"
                        + str(len(category_candidates))
                    ),
                    "sample": " ".join(
                        w["text"] for w in same_line[:20]
                    )
                })
                continue

            category_word = category_candidates[0]
            category = category_word["text"].upper()

            per_category[category] += 1

            numeric_words = [
                w for w in same_line
                if rank_pattern.fullmatch(w["text"])
                and float(w["x0"]) > float(category_word["x1"]) + 8
                and int(w["text"]) > 0
            ]

            for rank_word in numeric_words:
                rank = int(rank_word["text"])

                pdf_records.append({
                    "pdf_page": page_no,
                    "college_code": anchor["text"].upper(),
                    "category": category,
                    "closing_rank": rank,
                    "rank_x0": round(float(rank_word["x0"]), 2),
                    "rank_x1": round(float(rank_word["x1"]), 2),
                    "course_headers": "|".join(codes)
                })

                ranks_on_page += 1

        page_report.append({
            "page": page_no,
            "college_anchors": len(anchors),
            "gm_rows": per_category["GM"],
            "kkr_rows": per_category["KKR"],
            "rank_records": ranks_on_page,
            "course_header_count": len(codes),
            "course_codes": "|".join(codes)
        })

        print(
            "PAGE={:02d} COLLEGES={} GM_ROWS={} KKR_ROWS={} "
            "RANKS={} HEADERS={}".format(
                page_no,
                len(anchors),
                per_category["GM"],
                per_category["KKR"],
                ranks_on_page,
                len(codes)
            ),
            flush=True
        )

print("\n========== PDF LAYOUT GROUPS ==========")

for codes, pages in sorted(
    header_groups.items(),
    key=lambda item: min(item[1])
):
    print(
        "PAGES=", ",".join(map(str, pages)),
        "HEADERS=", "|".join(codes) or "NONE"
    )

print("\n========== BIDIRECTIONAL NUMERIC COMPARISON ==========")

pdf_index = Counter(
    (
        row["college_code"],
        row["category"],
        row["closing_rank"]
    )
    for row in pdf_records
)

matched = csv_index & pdf_index
missing = csv_index - pdf_index
extra = pdf_index - csv_index

def total(counter):
    return sum(counter.values())

csv_duplicates = sum(
    count - 1 for count in csv_index.values() if count > 1
)

pdf_duplicates = sum(
    count - 1 for count in pdf_index.values() if count > 1
)

print("CSV_RECORDS:", len(csv_rows))
print("PDF_EXTRACTED_RECORDS:", len(pdf_records))
print("MATCHED_RECORDS:", total(matched))
print("CSV_MISSING_FROM_PDF:", total(missing))
print("PDF_EXTRA_RECORDS:", total(extra))
print("CSV_DUPLICATE_KEYS:", csv_duplicates)
print("PDF_DUPLICATE_KEYS:", pdf_duplicates)
print("UNRESOLVED_COLLEGE_ROWS:", len(unresolved))

print("\n========== CATEGORY COVERAGE ==========")

for category in ("GM", "KKR"):
    csv_count = sum(
        count for key, count in csv_index.items()
        if key[1] == category
    )
    pdf_count = sum(
        count for key, count in pdf_index.items()
        if key[1] == category
    )
    matched_count = sum(
        count for key, count in matched.items()
        if key[1] == category
    )

    print(
        category,
        "CSV=", csv_count,
        "PDF=", pdf_count,
        "MATCHED=", matched_count
    )

print("\n========== EXCEPTIONS ==========")

for label, counter in (
    ("MISSING_FROM_PDF", missing),
    ("EXTRA_IN_PDF", extra)
):
    for key, count in list(counter.items())[:20]:
        print(label, key, "COUNT=", count)

for issue in unresolved[:20]:
    print("UNRESOLVED:", issue)

print("\n========== SAVE AUDIT EVIDENCE ==========")

out_dir.mkdir(parents=True, exist_ok=True)

stamp = datetime.now(timezone.utc).strftime(
    "%Y%m%d-%H%M%S-%f"
)

records_path = out_dir / (
    "comedk-2023-r1-pdf-numeric-records-" + stamp + ".csv"
)

pages_path = out_dir / (
    "comedk-2023-r1-pdf-page-audit-" + stamp + ".csv"
)

report_path = out_dir / (
    "comedk-2023-r1-numeric-audit-" + stamp + ".json"
)

save_csv(
    records_path,
    [
        "pdf_page", "college_code", "category",
        "closing_rank", "rank_x0", "rank_x1",
        "course_headers"
    ],
    pdf_records
)

save_csv(
    pages_path,
    [
        "page", "college_anchors", "gm_rows",
        "kkr_rows", "rank_records",
        "course_header_count", "course_codes"
    ],
    page_report
)

numeric_pass = (
    len(pdf_records) == 1129
    and total(matched) == 1129
    and total(missing) == 0
    and total(extra) == 0
    and csv_duplicates == 0
    and pdf_duplicates == 0
    and len(unresolved) == 0
)

report = {
    "dataset": "COMEDK_2023_Round1.csv",
    "official_pdf_sha256": pdf_sha,
    "historical_csv_sha256": csv_sha,
    "csv_rows": len(csv_rows),
    "pdf_records": len(pdf_records),
    "matched_records": total(matched),
    "missing_from_pdf": total(missing),
    "extra_pdf_records": total(extra),
    "csv_duplicate_keys": csv_duplicates,
    "pdf_duplicate_keys": pdf_duplicates,
    "unresolved_college_rows": len(unresolved),
    "unresolved_details": unresolved,
    "missing_examples": [
        {"key": list(k), "count": v}
        for k, v in list(missing.items())[:50]
    ],
    "extra_examples": [
        {"key": list(k), "count": v}
        for k, v in list(extra.items())[:50]
    ],
    "pdf_records_report": str(records_path),
    "page_report": str(pages_path),
    "numeric_reconciliation": (
        "PASS" if numeric_pass else "NEEDS_REVIEW"
    ),
    "branch_column_validation": "NOT_YET_PERFORMED",
    "database_validation": "NOT_YET_PERFORMED",
    "final_verdict": "NEEDS_REVIEW",
    "publication_authorized": False,
    "created_at_utc": datetime.now(timezone.utc).isoformat()
}

if report_path.exists():
    raise RuntimeError("Report already exists.")

report_path.write_text(
    json.dumps(report, indent=2),
    encoding="utf-8"
)

print("NUMERIC_RECORDS_REPORT:", records_path)
print("PAGE_AUDIT_REPORT:", pages_path)
print("SUMMARY_REPORT:", report_path)

print("\n========== FINAL STATUS ==========")
print(
    "NUMERIC_RECONCILIATION:",
    "PASS" if numeric_pass else "NEEDS_REVIEW"
)
print("BRANCH_COLUMN_VERIFICATION: PENDING")
print("DATABASE_VERIFICATION: PENDING")
print("FINAL_VERDICT: NEEDS_REVIEW")
print("DATABASE_WRITES: NONE")
print("HISTORICAL_CSV_CHANGES: NONE")
print("PUBLICATION: NONE")
