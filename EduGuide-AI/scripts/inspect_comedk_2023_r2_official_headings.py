import csv
import hashlib
import re
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import pdfplumber

root = Path(sys.argv[1])
verify_dir = root / "data/verification"

pdf_name = (
    "Round2 Phase2 Cut-Off Ranks After Engineering "
    "Allotment Notified on 09.08.2023.pdf"
)

expected_sha = (
    "ec419027b97926a7d37b21b68189b6bb1c9a2abf46b720107df2a8a3a99e2126"
)

def latest(pattern):
    found = sorted(
        verify_dir.glob(pattern),
        key=lambda p: p.stat().st_mtime,
        reverse=True
    )
    if not found:
        raise RuntimeError("Report not found: " + pattern)
    return found[0]

def read_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))

pdfs = [
    p for p in (root / "data/pdfs").rglob("*.pdf")
    if p.name.casefold() == pdf_name.casefold()
]

if len(pdfs) != 1:
    raise RuntimeError("Official Phase 2 PDF not uniquely found.")

pdf = pdfs[0]
sha = hashlib.sha256(pdf.read_bytes()).hexdigest()

if sha != expected_sha:
    raise RuntimeError("Official PDF SHA256 mismatch.")

audit_path = latest("comedk-2023-r2-right-edge-audit-*.csv")
column_path = latest("comedk-2023-r2-right-edge-columns-*.csv")

audit = read_rows(audit_path)
columns = read_rows(column_path)

if len(audit) != 583:
    raise RuntimeError("Unexpected V3 audit count.")

if any(r["status"] != "EDGE_COLUMN_ASSIGNED" for r in audit):
    raise RuntimeError("V3 audit has unresolved assignments.")

if any(r["status"] != "EDGE_COLUMN_ASSIGNED" for r in columns):
    raise RuntimeError("V3 column report has unresolved layouts.")

print("\n========== VERIFIED INPUTS ==========")
print("PDF_SHA256:", sha)
print("AUDIT_ROWS:", len(audit))
print("AUDIT_FILE:", audit_path.name)
print("COLUMN_FILE:", column_path.name)

branch_map = defaultdict(set)

for row in audit:
    branch_map[row["pdf_course_code"]].add(row["csv_branch"])

layouts = defaultdict(list)

for row in columns:
    pages = tuple(int(x) for x in row["pages"].split(","))
    layouts[pages].append(row)

if len(layouts) != 6:
    raise RuntimeError("Expected six PDF table layouts.")

report = []
missing_code_anchors = []

print("\n========== OFFICIAL PDF HEADING EXTRACTION ==========")

with pdfplumber.open(pdf) as doc:
    if len(doc.pages) != 42:
        raise RuntimeError("Unexpected PDF page count.")

    for pages, cols in sorted(layouts.items()):
        cols = sorted(
            cols,
            key=lambda r: float(r["rank_edge_x1"])
        )

        codes = [r["pdf_course_code"] for r in cols]

        if len(set(codes)) != len(codes):
            raise RuntimeError("Duplicate course code in layout.")

        # Numeric ranks are right-aligned.
        # Estimate the corresponding column centers.
        centers = [
            float(r["rank_edge_x1"]) - 17
            for r in cols
        ]

        boundaries = [
            (centers[i] + centers[i + 1]) / 2
            for i in range(len(centers) - 1)
        ]

        print("\n" + "=" * 70)
        print("PDF_PAGES:", pages)
        print("OFFICIAL_CODES:", ", ".join(codes))

        sample_pages = sorted(set([pages[0], pages[-1]]))

        for page_no in sample_pages:
            page = doc.pages[page_no - 1]
            words = page.extract_words()

            anchors = [
                w for w in words
                if re.fullmatch(r"E\d{3}", w["text"])
            ]

            if not anchors:
                raise RuntimeError(
                    "Missing college anchors on page " + str(page_no)
                )

            first_row_y = min(float(w["top"]) for w in anchors)

            header_words = [
                w for w in words
                if 80 <= float(w["top"]) < first_row_y - 5
            ]

            grouped = defaultdict(list)

            for w in header_words:
                x = (float(w["x0"]) + float(w["x1"])) / 2

                index = sum(x > boundary for boundary in boundaries)

                if index >= len(codes):
                    continue

                if abs(x - centers[index]) > 65:
                    continue

                grouped[codes[index]].append(w)

            if page_no == pages[0]:
                print("\nPDF_HEADER_TEXT:")

                for line in (page.extract_text() or "").splitlines()[:12]:
                    print(" ", line[:170])

                print("\nOFFICIAL HEADINGS VS CSV BRANCHES:")

            for code in codes:
                tokens = sorted(
                    grouped[code],
                    key=lambda w: (
                        round(float(w["top"]), 1),
                        float(w["x0"])
                    )
                )

                extracted = " ".join(w["text"] for w in tokens)

                code_anchor = any(
                    re.match(
                        r"^" + re.escape(code) + r"[-–]",
                        w["text"]
                    )
                    for w in header_words
                )

                csv_branches = sorted(branch_map.get(code, set()))

                if not csv_branches:
                    raise RuntimeError(
                        "No matched CSV branch for code " + code
                    )

                if not code_anchor:
                    missing_code_anchors.append((page_no, code))

                report.append({
                    "pdf_page": page_no,
                    "course_code": code,
                    "official_header_words": extracted,
                    "csv_branch_names": " | ".join(csv_branches),
                    "official_code_anchor_found": code_anchor,
                    "verification_status": "PENDING_MANUAL_NAME_COMPARISON"
                })

                if page_no == pages[0]:
                    print(
                        "CODE=", code,
                        "| PDF_HEADING=", extracted[:135],
                        "| CSV=", " / ".join(csv_branches)
                    )

print("\n========== SAVE EVIDENCE ==========")

stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")

output = verify_dir / (
    "comedk-2023-r2-official-heading-evidence-"
    + stamp + ".csv"
)

with output.open("w", newline="", encoding="utf-8-sig") as f:
    writer = csv.DictWriter(
        f,
        fieldnames=[
            "pdf_page",
            "course_code",
            "official_header_words",
            "csv_branch_names",
            "official_code_anchor_found",
            "verification_status"
        ]
    )
    writer.writeheader()
    writer.writerows(report)

print("EVIDENCE_REPORT:", output)
print("LAYOUT_GROUPS:", len(layouts))
print("COURSE_COLUMNS:", len(columns))
print("HEADING_EVIDENCE_ROWS:", len(report))
print("MISSING_CODE_ANCHORS:", len(missing_code_anchors))

for page, code in missing_code_anchors[:15]:
    print("ANCHOR_REVIEW:", page, code)

print("\n========== FINAL STATUS ==========")
print("NUMERIC_COVERAGE: 583/583")
print("COLUMN_ASSIGNMENTS: 583/583")
print("COURSE_NAME_VERIFICATION: PENDING_EVIDENCE_REVIEW")
print("DATABASE_WRITES: NONE")
print("HISTORICAL_CSV_CHANGES: NONE")
