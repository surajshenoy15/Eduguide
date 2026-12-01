import csv
import hashlib
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import pdfplumber

root = Path(sys.argv[1])
csv_path = root / "data/historical/COMEDK_2023_Round2.csv"
pdf_path = root / "data/pdfs/pdfs/comedk/Round2 Phase2 Cut-Off Ranks After Engineering Allotment Notified on 09.08.2023.pdf"
out_dir = root / "data/verification"

expected_sha = "ec419027b97926a7d37b21b68189b6bb1c9a2abf46b720107df2a8a3a99e2126"

def norm(value):
    value = unicodedata.normalize("NFKC", str(value))
    return re.sub(r"[^a-z0-9]", "", value.casefold())

def save(path, records, fields):
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(records)

print("\n========== SOURCE INTEGRITY ==========", flush=True)

if not csv_path.is_file() or not pdf_path.is_file():
    raise RuntimeError("Required CSV or Phase 2 PDF missing.")

sha = hashlib.sha256(pdf_path.read_bytes()).hexdigest()

if sha != expected_sha:
    raise RuntimeError("Phase 2 official PDF checksum mismatch.")

with csv_path.open(encoding="utf-8-sig", newline="") as f:
    csv_rows = list(csv.DictReader(f))

csv_index = {}

for line_no, row in enumerate(csv_rows, 2):
    if (
        row["exam"] != "COMEDK"
        or row["year"] != "2023"
        or row["round"] != "Round 2"
        or row["category"].upper() != "GM"
    ):
        raise RuntimeError("Unexpected CSV metadata at line " + str(line_no))

    key = (
        row["college_code"].strip().upper(),
        "GM",
        int(row["closing_rank"])
    )

    if key in csv_index:
        raise RuntimeError("Duplicate CSV code/category/rank key.")

    csv_index[key] = (line_no, row)

print("CSV_ROWS:", len(csv_rows))
print("PDF_SHA256:", sha)

header_re = re.compile(r"^([A-Z]{2,4})[-–]")
college_re = re.compile(r"^E\d{3}$")
rank_re = re.compile(r"^\d{2,7}$")

text_row_re = re.compile(
    r"^\s*(E\d{3})\s+.+?\s+(GM|KKR)\b(.*)$",
    re.I
)

pdf_records = []
headers_report = []
diagnostics = []
text_keys = set()

print("\n========== EXTRACTING 42 PDF PAGES ==========", flush=True)

with pdfplumber.open(pdf_path) as doc:
    if len(doc.pages) != 42:
        raise RuntimeError("Unexpected Phase 2 PDF page count.")

    for page_no, page in enumerate(doc.pages, 1):
        text = page.extract_text() or ""
        words = page.extract_words()

        # Independent text-based rank inventory.
        for line in text.splitlines():
            m = text_row_re.match(line)

            if not m:
                continue

            code, category, remainder = m.groups()

            for number in re.findall(r"\b\d{2,7}\b", remainder):
                text_keys.add((code.upper(), category.upper(), int(number)))

        anchors = [
            w for w in words
            if college_re.fullmatch(w["text"])
        ]

        if not anchors:
            diagnostics.append({
                "page": page_no,
                "type": "NO_COLLEGE_ANCHORS",
                "details": ""
            })
            continue

        first_y = min(w["top"] for w in anchors)

        # Read the official course-code headings, not CSV branch names.
        headers = []

        for w in words:
            if w["top"] >= first_y:
                continue

            match = header_re.match(w["text"])

            if match:
                headers.append({
                    "code": match.group(1),
                    "x": float(w["x0"]),
                    "text": w["text"]
                })

        headers.sort(key=lambda h: h["x"])

        header_counts = Counter(h["code"] for h in headers)

        if not headers or any(n > 1 for n in header_counts.values()):
            diagnostics.append({
                "page": page_no,
                "type": "MISSING_OR_DUPLICATE_HEADERS",
                "details": str(headers)
            })
            continue

        for h in headers:
            headers_report.append({
                "page": page_no,
                "course_code": h["code"],
                "header_token": h["text"],
                "header_x": round(h["x"], 2),
                "page_header_text": " | ".join(
                    text.splitlines()[:12]
                )[:1500]
            })

        minimum_rank_x = min(h["x"] for h in headers) - 8

        page_rank_count = 0

        for anchor in anchors:
            college_code = anchor["text"].upper()
            row_y = float(anchor["top"])

            row_words = [
                w for w in words
                if abs(float(w["top"]) - row_y) <= 4
            ]

            gm_found = any(
                w["text"].upper() == "GM"
                and 185 <= (float(w["x0"]) - float(anchor["x0"])) <= 220
                for w in row_words
            )

            if not gm_found:
                diagnostics.append({
                    "page": page_no,
                    "type": "COLLEGE_WITHOUT_SAME_LINE_GM",
                    "details": college_code + " Y=" + str(round(row_y, 2))
                })
                continue

            numeric_words = [
                w for w in row_words
                if rank_re.fullmatch(w["text"])
                and w["x0"] >= minimum_rank_x
            ]

            for w in numeric_words:
                rank = int(w["text"])
                rank_x = float(w["x0"])

                nearest = sorted(
                    headers,
                    key=lambda h: abs(rank_x - h["x"])
                )

                closest = nearest[0]
                distance = abs(rank_x - closest["x"])

                second_distance = (
                    abs(rank_x - nearest[1]["x"])
                    if len(nearest) > 1 else 999
                )

                margin = second_distance - distance

                position_uncertain = (
                    distance > 36 or margin < 5
                )

                pdf_records.append({
                    "page": page_no,
                    "college_code": college_code,
                    "category": "GM",
                    "rank": rank,
                    "pdf_course_code": closest["code"],
                    "header_token": closest["text"],
                    "rank_x": round(rank_x, 2),
                    "header_x": round(closest["x"], 2),
                    "distance": round(distance, 2),
                    "margin": round(margin, 2),
                    "position_uncertain": position_uncertain
                })

                page_rank_count += 1

        print(
            "PAGE={:02d} HEADERS={} RANKS={}".format(
                page_no, len(headers), page_rank_count
            ),
            flush=True
        )

print("\n========== BIDIRECTIONAL RANK CHECK ==========")

pdf_index = defaultdict(list)

for record in pdf_records:
    key = (
        record["college_code"],
        record["category"],
        record["rank"]
    )
    pdf_index[key].append(record)

pdf_keys = set(pdf_index)
csv_keys = set(csv_index)

text_only = text_keys - pdf_keys
geometry_only = pdf_keys - text_keys
pdf_only = pdf_keys - csv_keys
csv_only = csv_keys - pdf_keys

duplicate_pdf_keys = {
    key: len(records)
    for key, records in pdf_index.items()
    if len(records) > 1
}

print("CSV_RECORDS:", len(csv_rows))
print("PDF_RANK_RECORDS:", len(pdf_records))
print("PDF_UNIQUE_RANK_KEYS:", len(pdf_keys))
print("CSV_MISSING_FROM_PDF:", len(csv_only))
print("PDF_EXTRA_RECORDS:", len(pdf_only))
print("DUPLICATE_PDF_KEYS:", len(duplicate_pdf_keys))
print("TEXT_ONLY_PDF_KEYS:", len(text_only))
print("GEOMETRY_ONLY_PDF_KEYS:", len(geometry_only))

print("\n========== BRANCH-TO-CODE CROSSWALK ==========")

audit = []
crosswalk = defaultdict(list)

for key, (line_no, row) in csv_index.items():
    matches = pdf_index.get(key, [])

    if not matches:
        status = "PDF_RANK_NOT_FOUND"
        pdf_record = None
    elif len(matches) > 1:
        status = "DUPLICATE_PDF_RANK"
        pdf_record = matches[0]
    elif matches[0]["position_uncertain"]:
        status = "UNCERTAIN_COLUMN_POSITION"
        pdf_record = matches[0]
    else:
        status = "COLUMN_ASSIGNED_PENDING_CODE_REVIEW"
        pdf_record = matches[0]

    if pdf_record is not None:
        crosswalk[(
            pdf_record["pdf_course_code"],
            norm(row["branch"])
        )].append((row, pdf_record))

    audit.append({
        "csv_line": line_no,
        "college_code": key[0],
        "category": key[1],
        "rank": key[2],
        "csv_branch": row["branch"],
        "pdf_course_code": (
            pdf_record["pdf_course_code"] if pdf_record else ""
        ),
        "pdf_page": (
            pdf_record["page"] if pdf_record else ""
        ),
        "rank_x": (
            pdf_record["rank_x"] if pdf_record else ""
        ),
        "header_x": (
            pdf_record["header_x"] if pdf_record else ""
        ),
        "position_margin": (
            pdf_record["margin"] if pdf_record else ""
        ),
        "status": status
    })

code_to_branches = defaultdict(set)
branch_to_codes = defaultdict(set)

for (code, branch), records in crosswalk.items():
    code_to_branches[code].add(branch)
    branch_to_codes[branch].add(code)

code_conflicts = {
    c: branches
    for c, branches in code_to_branches.items()
    if len(branches) > 1
}

branch_conflicts = {
    b: codes
    for b, codes in branch_to_codes.items()
    if len(codes) > 1
}

crosswalk_rows = []

for (code, branch), records in sorted(crosswalk.items()):
    row, pdf_record = records[0]

    crosswalk_rows.append({
        "pdf_course_code": code,
        "csv_branch": row["branch"],
        "normalized_branch": branch,
        "records": len(records),
        "example_pdf_page": pdf_record["page"],
        "example_college": row["college_code"],
        "example_rank": pdf_record["rank"],
        "mapping_status": (
            "CONFLICT_REQUIRES_REVIEW"
            if code in code_conflicts or branch in branch_conflicts
            else "CONSISTENT_NEEDS_OFFICIAL_NAME_REVIEW"
        )
    })

counts = Counter(r["status"] for r in audit)

for status, count in sorted(counts.items()):
    print(status + ":", count)

print("UNIQUE_COURSE_CODES:", len(code_to_branches))
print("CROSSWALK_PAIRS:", len(crosswalk_rows))
print("COURSE_CODES_WITH_MULTIPLE_BRANCHES:", len(code_conflicts))
print("BRANCHES_WITH_MULTIPLE_COURSE_CODES:", len(branch_conflicts))

print("\n========== CROSSWALK SAMPLE ==========")

for row in crosswalk_rows[:35]:
    print(
        row["pdf_course_code"],
        "|", row["csv_branch"],
        "| RECORDS=", row["records"],
        "|", row["mapping_status"]
    )

print("\n========== DIAGNOSTICS ==========")

for key in sorted(text_only)[:10]:
    diagnostics.append({
        "page": "",
        "type": "TEXT_ONLY_KEY",
        "details": str(key)
    })

for key in sorted(geometry_only)[:10]:
    diagnostics.append({
        "page": "",
        "type": "GEOMETRY_ONLY_KEY",
        "details": str(key)
    })

for key in sorted(csv_only)[:10]:
    diagnostics.append({
        "page": "",
        "type": "CSV_NOT_IN_PDF",
        "details": str(key)
    })

for key in sorted(pdf_only)[:10]:
    diagnostics.append({
        "page": "",
        "type": "PDF_NOT_IN_CSV",
        "details": str(key)
    })

print("DIAGNOSTIC_ENTRIES:", len(diagnostics))

for item in diagnostics[:15]:
    print(item)

print("\n========== SAVING REPORTS ==========")

out_dir.mkdir(parents=True, exist_ok=True)
stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")

reports = [
    (
        "column-audit",
        audit,
        [
            "csv_line", "college_code", "category", "rank",
            "csv_branch", "pdf_course_code", "pdf_page",
            "rank_x", "header_x", "position_margin", "status"
        ]
    ),
    (
        "course-crosswalk",
        crosswalk_rows,
        [
            "pdf_course_code", "csv_branch", "normalized_branch",
            "records", "example_pdf_page", "example_college",
            "example_rank", "mapping_status"
        ]
    ),
    (
        "page-headers",
        headers_report,
        [
            "page", "course_code", "header_token",
            "header_x", "page_header_text"
        ]
    ),
    (
        "diagnostics",
        diagnostics,
        ["page", "type", "details"]
    )
]

for label, rows, fields in reports:
    path = out_dir / f"comedk-2023-r2-{label}-{stamp}.csv"
    save(path, rows, fields)
    print(label.upper() + "_REPORT:", path)

print("\n========== FINAL ASSESSMENT ==========")

numeric_complete = (
    len(csv_rows) == 583
    and len(pdf_records) == 583
    and not csv_only
    and not pdf_only
    and not duplicate_pdf_keys
    and not text_only
    and not geometry_only
)

print(
    "PDF_NUMERIC_COVERAGE:",
    "COMPLETE" if numeric_complete else "INCOMPLETE"
)

print("COLUMN_ASSIGNMENT_STATUS: REQUIRES_CROSSWALK_REVIEW")
print("FINAL_VERDICT: NEEDS_REVIEW")
print("DATABASE_WRITES: NONE")
print("SOURCE_CSV_MODIFICATIONS: NONE")
