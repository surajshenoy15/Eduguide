import csv
import re
import sys
import json
import hashlib

from bisect import bisect_right
from pathlib import Path
from decimal import Decimal
from collections import Counter
from datetime import datetime, timezone

import pdfplumber
from pdfplumber.utils import extract_text

ROOT = Path(sys.argv[1])
VERIFY = ROOT / "data" / "verification"

STAMP = datetime.now(timezone.utc).strftime(
    "%Y%m%d-%H%M%S-%f"
)

DIAGNOSTICS = VERIFY / (
    "kcet-batch-diagnostics-20261126-174544-221528.json"
)

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

diagnostics_sha = sha(DIAGNOSTICS)

diagnostics = json.loads(
    DIAGNOSTICS.read_text(encoding="utf-8-sig")
)

if diagnostics["source_immutability"] != "PASS":
    raise RuntimeError("Previous source audit not passed")

for filename, digest in diagnostics["locked_files"].items():
    if sha(Path(filename)) != digest:
        raise RuntimeError("Locked source changed: " + filename)

print("PREVIOUS_SOURCE_LOCKS: PASS")

# Source identities established from internal PDF titles.
# Keys are prefixes of the previously inspected SHA256 values.
#
# Tuple: year, round, seat type, provenance status.

MANIFEST = {
    "844b99d78bcd": (2022, 1, "HK", "CANDIDATE"),
    "b86e42cf7f74": (2022, 2, "GENERAL", "CANDIDATE"),
    "a24ed3de844b": (2022, 3, "HK", "CANDIDATE"),
    "45e566c732fb": (2023, 1, "HK", "TITLE_CONFLICT"),
    "0e03e82ad99e": (2023, 2, "GENERAL", "FILENAME_CONFLICT"),
    "16a386f858d5": (2023, 3, "GENERAL", "CANDIDATE"),
    "cf3a565254f4": (2024, 1, "HK", "PROVISIONAL"),
    "043cc7151745": (2024, 2, "GENERAL", "CANDIDATE"),
    "974b4dad82f4": (2024, 3, "HK", "CANDIDATE"),
    "c19cd85b329f": (2025, 1, "GENERAL", "CANDIDATE"),
    "c994cd7b6873": (2025, 1, "HK", "CANDIDATE"),
    "1a62acbf1467": (2025, 2, "GENERAL", "CANDIDATE"),
    "7e3a53e06183": (2025, 3, "GENERAL", "CANDIDATE"),
    "cc7294fe5b0b": (2025, 3, "HK", "DUPLICATE_FILENAME"),
}

GENERAL = set("""
1G 1K 1R
2AG 2AK 2AR 2BG 2BK 2BR
3AG 3AK 3AR 3BG 3BK 3BR
GM GMK GMR
SCG SCK SCR
STG STK STR
""".split())

HK = set("""
1H 1KH 1RH
2AH 2AKH 2ARH 2BH 2BKH 2BRH
3AH 3AKH 3ARH 3BH 3BKH 3BRH
GMH GMKH GMRH
SCH SCKH SCRH
STH STKH STRH
""".split())

EXTRA = {
    "GMP", "NRI", "OPN", "OTH", "GMPH"
}

RANK = re.compile(r"^\d+(?:\.\d+)?$")

EMPTY = {
    "--", "-", "---", "\u2013", "\u2014"
}

COLLEGE = re.compile(
    r"^(?:College\s*:\s*|\d+\s+)?"
    r"(E\d{3,4})\b\s*(.*)$",
    re.I
)

def norm(value):
    return " ".join(str(value or "").split())

def groups(items, tolerance=2.0):
    result = []
    anchor = None

    for item in sorted(
        items,
        key=lambda a: (a["top"], a["x0"])
    ):
        if anchor is None or abs(
            item["top"] - anchor
        ) > tolerance:
            result.append([])
            anchor = item["top"]

        result[-1].append(item)

    return result

def line_text(chars):
    return norm(
        extract_text(
            chars,
            x_tolerance=1.5,
            y_tolerance=2
        )
    ) if chars else ""

def compact(chars):
    return "".join(
        c["text"] for c in sorted(
            chars, key=lambda a: a["x0"]
        )
    ).replace(" ", "").strip()

def find_headers(page, seat):
    expected = GENERAL if seat == "GENERAL" else HK
    headers = []

    for line in groups(page.extract_words()):

        found = [
            w for w in line
            if w["text"].upper() in expected | EXTRA
        ]

        labels = {
            w["text"].upper() for w in found
        }

        if not expected.issubset(labels):
            continue

        found.sort(key=lambda w: w["x0"])

        names = [
            w["text"].upper() for w in found
        ]

        if len(names) != len(set(names)):
            continue

        centers = [
            (w["x0"] + w["x1"]) / 2
            for w in found
        ]

        edges = [
            centers[0] -
            (centers[1] - centers[0]) / 2
        ]

        edges.extend(
            (a + b) / 2
            for a, b in zip(
                centers, centers[1:]
            )
        )

        edges.append(
            centers[-1] +
            (centers[-1] - centers[-2]) / 2
        )

        headers.append({
            "top": min(w["top"] for w in found),
            "names": names,
            "edges": edges,
        })

    return headers

OUT = VERIFY / (
    "kcet-independent-extraction-v1-" + STAMP
)

OUT.mkdir(exist_ok=False)

FIELDS = [
    "year", "round", "seat_type",
    "college_code", "college_name_raw",
    "course_code_raw", "course_name_first_line",
    "category_raw", "closing_rank_raw",
    "source_page", "source_y", "source_pdf",
    "source_sha256", "provenance_status"
]

results = []
seen = set()
processed = set()

for source in diagnostics["pdf_evidence"]:

    digest = source["sha256"]
    prefix = digest[:12]

    if prefix not in MANIFEST:
        print("OUT_OF_SCOPE:", source["path"])
        continue

    if digest in seen:
        print("DUPLICATE_SKIPPED:", source["path"])
        continue

    seen.add(digest)
    processed.add(prefix)

    year, rnd, seat, provenance = MANIFEST[prefix]
    path = ROOT / source["path"]

    if sha(path) != digest:
        raise RuntimeError("PDF checksum mismatch")

    label = f"KCET_{year}_R{rnd}_{seat}"

    candidate = OUT / f"{label}_candidate.csv"
    errors_path = OUT / f"{label}_review.json"

    stats = Counter()
    categories = Counter()
    pdf_numeric = Counter()
    pdf_branch = Counter()

    issues = []

    college_code = ""
    college_name = ""

    print("\nEXTRACTING:", label, flush=True)
    print("PROVENANCE:", provenance)

    with candidate.open(
        "x", encoding="utf-8-sig", newline=""
    ) as f, pdfplumber.open(path) as pdf:

        writer = csv.DictWriter(
            f, fieldnames=FIELDS
        )
        writer.writeheader()

        for page_no, page in enumerate(
            pdf.pages, 1
        ):

            stats["pages"] += 1

            headers = find_headers(page, seat)

            if not headers:
                issues.append({
                    "page": page_no,
                    "issue": "CATEGORY_HEADERS_NOT_FOUND"
                })
                stats["pages_without_headers"] += 1
                continue

            active = None
            header_index = 0
            page_records = 0

            for line in groups(page.chars):

                y = min(c["top"] for c in line)
                text = line_text(line)

                match = COLLEGE.match(text)

                if match:
                    college_code = match.group(1).upper()
                    college_name = norm(match.group(2))
                    active = None
                    stats["college_headers"] += 1

                is_header = False

                while (
                    header_index < len(headers)
                    and headers[header_index]["top"]
                    <= y + 3
                ):
                    active = headers[header_index]

                    if abs(active["top"] - y) <= 3:
                        is_header = True

                    header_index += 1

                if match or is_header or active is None:
                    continue

                names = active["names"]
                edges = active["edges"]

                cells = [[] for _ in names]
                left = []

                for ch in line:

                    x = (ch["x0"] + ch["x1"]) / 2

                    if x < edges[0]:
                        left.append(ch)
                        continue

                    pos = bisect_right(edges, x) - 1

                    if 0 <= pos < len(cells):
                        cells[pos].append(ch)

                values = [compact(cell) for cell in cells]

                valid = [
                    v for v in values
                    if v in EMPTY or RANK.fullmatch(v)
                ]

                numeric_values = [
                    v for v in values
                    if RANK.fullmatch(v)
                ]

                if not numeric_values:
                    continue

                course = line_text(left)

                # Require a complete or near-complete
                # explicit rank/placeholder matrix row.

                if (
                    len(valid) < len(names) - 1
                    or not college_code
                    or not course
                ):
                    issues.append({
                        "page": page_no,
                        "y": round(y, 2),
                        "college": college_code,
                        "course": course,
                        "issue": "AMBIGUOUS_RANK_ROW",
                        "cells": dict(zip(names, values)),
                    })

                    stats["ambiguous_rows"] += 1
                    continue

                branch_code = ""
                branch_name = course

                if year <= 2024:

                    branch = re.match(
                        r"^([A-Z0-9]{2,4})\s+(.+)$",
                        course
                    )

                    if not branch:
                        issues.append({
                            "page": page_no,
                            "y": round(y, 2),
                            "issue": "BRANCH_CODE_UNRESOLVED",
                            "course": course,
                        })
                        stats["branch_code_unresolved"] += 1
                        continue

                    branch_code = branch.group(1)
                    branch_name = branch.group(2)

                if len(valid) != len(names):

                    issues.append({
                        "page": page_no,
                        "y": round(y, 2),
                        "issue": "INCOMPLETE_CELL_ROW",
                        "cells": dict(zip(names, values)),
                    })

                    stats["incomplete_rows"] += 1

                stats["course_rows"] += 1

                for category, value in zip(
                    names, values
                ):

                    if not RANK.fullmatch(value):
                        continue

                    rank = Decimal(value)

                    if rank <= 0:
                        stats["invalid_rank_cells"] += 1
                        continue

                    writer.writerow({
                        "year": year,
                        "round": rnd,
                        "seat_type": seat,
                        "college_code": college_code,
                        "college_name_raw": college_name,
                        "course_code_raw": branch_code,
                        "course_name_first_line": branch_name,
                        "category_raw": category,
                        "closing_rank_raw": value,
                        "source_page": page_no,
                        "source_y": round(y, 2),
                        "source_pdf": source["path"],
                        "source_sha256": digest,
                        "provenance_status": provenance,
                    })

                    stats["records"] += 1
                    page_records += 1
                    categories[category] += 1

                    if rank != rank.to_integral_value():
                        stats["fractional_ranks"] += 1

                    pdf_numeric[
                        (college_code, category, rank)
                    ] += 1

                    if branch_code:
                        pdf_branch[
                            (
                                college_code,
                                branch_code,
                                category,
                                rank
                            )
                        ] += 1

            if page_records == 0:

                stats["pages_without_records"] += 1

                issues.append({
                    "page": page_no,
                    "issue": "NO_RECORDS_EXTRACTED"
                })

            if page_no % 20 == 0 or page_no == len(pdf.pages):

                print(
                    f"  PAGES={page_no}/{len(pdf.pages)} "
                    f"RECORDS={stats['records']} "
                    f"REVIEW_ISSUES={len(issues)}",
                    flush=True
                )

            if hasattr(page, "close"):
                page.close()

    # Compare General PDFs against the existing CSV.
    # HK values must not be mapped to General categories.

    comparison = None

    if seat == "GENERAL":

        csv_path = ROOT / "data" / "historical" / (
            f"KCET_{year}_Round{rnd}.csv"
        )

        csv_numeric = Counter()
        csv_branch = Counter()

        with csv_path.open(
            encoding="utf-8-sig", newline=""
        ) as f:

            for row in csv.DictReader(f):

                college = norm(
                    row["college_code"]
                ).upper()

                branch = norm(
                    row["branch_code"]
                ).upper()

                category = norm(
                    row["category"]
                ).upper()

                rank = Decimal(row["closing_rank"])

                csv_numeric[
                    (college, category, rank)
                ] += 1

                csv_branch[
                    (college, branch, category, rank)
                ] += 1

        comparison = {
            "csv_records": sum(csv_numeric.values()),
            "pdf_candidate_records": stats["records"],
            "numeric_matched": sum(
                (pdf_numeric & csv_numeric).values()
            ),
            "csv_missing_from_candidate": sum(
                (csv_numeric - pdf_numeric).values()
            ),
            "candidate_extra_vs_csv": sum(
                (pdf_numeric - csv_numeric).values()
            ),
            "branch_aware_matched": (
                sum(
                    (pdf_branch & csv_branch).values()
                ) if year <= 2024 else None
            ),
        }

    with errors_path.open(
        "x", encoding="utf-8"
    ) as f:

        json.dump(
            issues, f,
            indent=2,
            ensure_ascii=True
        )

    result = {
        "dataset": label,
        "source": source["path"],
        "source_sha256": digest,
        "provenance": provenance,
        "statistics": dict(stats),
        "categories": dict(categories),
        "comparison": comparison,
        "review_issues": len(issues),
        "candidate_file": str(candidate),
        "candidate_sha256": sha(candidate),
        "review_file": str(errors_path),
        "status": "NEEDS_REVIEW",
    }

    results.append(result)

    print("EXTRACTION_RESULT:", json.dumps(result))

# ==================================================
# Missing source coverage
# ==================================================

expected = {
    (year, rnd, seat)
    for year in range(2022, 2026)
    for rnd in range(1, 4)
    for seat in ("GENERAL", "HK")
}

available = {
    MANIFEST[prefix][:3]
    for prefix in processed
}

missing = sorted(expected - available)

print("\n========== MISSING PDF COVERAGE ==========")

for year, rnd, seat in missing:
    print("MISSING:", year, rnd, seat)

# Recheck previous input files and reports.

for filename, digest in diagnostics["locked_files"].items():
    if sha(Path(filename)) != digest:
        raise RuntimeError("Input file modified")

if sha(DIAGNOSTICS) != diagnostics_sha:
    raise RuntimeError("Diagnostics evidence modified")

summary = {
    "datasets": results,
    "expected_source_slots": len(expected),
    "available_source_slots": len(available),
    "missing_source_slots": missing,
    "missing_manifest_entries": sorted(
        set(MANIFEST) - processed
    ),
    "total_candidate_records": sum(
        r["statistics"].get("records", 0)
        for r in results
    ),
    "total_fractional_ranks": sum(
        r["statistics"].get("fractional_ranks", 0)
        for r in results
    ),
    "total_review_issues": sum(
        r["review_issues"] for r in results
    ),
    "source_immutability": "PASS",
    "database_writes": 0,
    "publication": "NONE",
    "final_verdict": "NEEDS_REVIEW"
}

output = OUT / "summary.json"

with output.open("x", encoding="utf-8") as f:
    json.dump(summary, f, indent=2)

print("\n========== FINAL EXTRACTION SUMMARY ==========")

for result in results:

    print(
        result["dataset"],
        "| RECORDS:", result["statistics"].get("records", 0),
        "| FRACTIONAL:", result["statistics"].get(
            "fractional_ranks", 0
        ),
        "| REVIEW:", result["review_issues"]
    )

print("AVAILABLE_SOURCE_SLOTS:", len(available))
print("MISSING_SOURCE_SLOTS:", len(missing))
print("TOTAL_CANDIDATE_RECORDS:", summary["total_candidate_records"])
print("TOTAL_FRACTIONAL_RANKS:", summary["total_fractional_ranks"])
print("TOTAL_REVIEW_ISSUES:", summary["total_review_issues"])
print("SOURCE_IMMUTABILITY: PASS")
print("DATABASE_WRITES: NONE")
print("PUBLICATION: NONE")
print("FINAL_VERDICT: NEEDS_REVIEW")
print("EXTRACTION_FOLDER:", OUT)
print("SUMMARY_JSON:", output)