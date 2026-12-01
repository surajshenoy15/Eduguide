import ast
import csv
import re
import sys
import json
import hashlib
import itertools

from pathlib import Path
from collections import Counter, defaultdict
from datetime import datetime, timezone

import pdfplumber

ROOT = Path(sys.argv[1])
DATA = ROOT / "data"
VERIFY = DATA / "verification"

STAMP = datetime.now(timezone.utc).strftime(
    "%Y%m%d-%H%M%S-%f"
)

LOCKS = {}

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def lock(path):
    digest = sha(path)
    LOCKS[str(path)] = digest
    return digest

def norm(value):
    return " ".join(str(value or "").split())

def emit(label, value):
    print(label, json.dumps(value, ensure_ascii=True))

print("=" * 60)
print("KCET BATCH DIAGNOSTICS + CORE ENGINE INSPECTION")
print("=" * 60)

# ==================================================
# 1. CHECK ALL KCET HISTORICAL CSVs
# ==================================================

datasets = {}
csv_evidence = []

print("\n========== CSV SOURCE LOCKS ==========")

for year in range(2022, 2026):

    for rnd in range(1, 4):

        path = DATA / "historical" / (
            f"KCET_{year}_Round{rnd}.csv"
        )

        digest = lock(path)

        with path.open(
            encoding="utf-8-sig",
            newline=""
        ) as f:
            rows = list(csv.DictReader(f))

        records = Counter()
        rank_keys = {}

        for row in rows:

            key = (
                norm(row["college_code"]).upper(),
                norm(row["branch_code"]).upper(),
                norm(row["category"]).upper(),
            )

            rank = int(row["closing_rank"])

            record = key + (
                norm(row["college"]).casefold(),
                norm(row["branch"]).casefold(),
                rank,
            )

            records[record] += 1

            if key in rank_keys:
                raise RuntimeError(
                    "Duplicate logical key in " + str(path)
                )

            rank_keys[key] = rank

        datasets[(year, rnd)] = {
            "records": records,
            "ranks": rank_keys,
        }

        item = {
            "year": year,
            "round": rnd,
            "rows": len(rows),
            "sha256": digest,
            "path": str(path.relative_to(ROOT)),
            "categories": dict(Counter(
                norm(r["category"]).upper()
                for r in rows
            )),
            "rank_min": min(rank_keys.values()),
            "rank_max": max(rank_keys.values()),
        }

        csv_evidence.append(item)

        emit("CSV_SOURCE:", item)

print("CSV_DATASETS:", len(datasets))
print("TOTAL_CANDIDATE_ROWS:",
      sum(i["rows"] for i in csv_evidence))

# ==================================================
# 2. CROSS-ROUND DUPLICATION CHECK
# ==================================================

print("\n========== CROSS-ROUND DUPLICATION ==========")

comparisons = []

for year in range(2022, 2026):

    for a, b in itertools.combinations(
        (1, 2, 3), 2
    ):

        first = datasets[(year, a)]
        second = datasets[(year, b)]

        common = (
            first["ranks"].keys()
            & second["ranks"].keys()
        )

        same_rank = sum(
            first["ranks"][key] ==
            second["ranks"][key]
            for key in common
        )

        exact = sum(
            (
                first["records"]
                & second["records"]
            ).values()
        )

        result = {
            "year": year,
            "round_a": a,
            "round_b": b,
            "rows_a": len(first["ranks"]),
            "rows_b": len(second["ranks"]),
            "shared_logical_keys": len(common),
            "same_rank_on_shared_keys": same_rank,
            "changed_ranks": len(common) - same_rank,
            "exact_records_ignoring_round": exact,
            "identical_payload_ignoring_round": (
                first["records"] == second["records"]
            ),
            "same_rank_percentage": round(
                100 * same_rank / len(common), 3
            ) if common else None,
        }

        comparisons.append(result)

        emit("ROUND_COMPARISON:", result)

# ==================================================
# 3. PDF CHECKSUMS AND LAYOUT PROFILING
# ==================================================

print("\n========== PDF SOURCE PROFILING ==========")

pdfs = sorted(
    path for path in DATA.rglob("*.pdf")
    if "kcet" in str(
        path.relative_to(DATA)
    ).lower()
)

pdf_hashes = defaultdict(list)
pdf_evidence = []
pdf_errors = []

for path in pdfs:

    digest = lock(path)
    relative = str(path.relative_to(ROOT))

    pdf_hashes[digest].append(relative)

    try:

        with pdfplumber.open(path) as pdf:

            count = len(pdf.pages)

            if count == 0:
                raise RuntimeError("Empty PDF")

            pages = []

            # Inspect the first two pages, middle
            # page and final page of each document.

            sample_indexes = sorted({
                0,
                min(1, count - 1),
                count // 2,
                count - 1,
            })

            for idx in sample_indexes:

                page = pdf.pages[idx]

                words = page.extract_words()
                text = page.extract_text(
                    layout=False
                ) or ""

                lines = [
                    line.strip()
                    for line in text.splitlines()
                    if line.strip()
                ]

                category_headers = []

                for word in words:

                    token = word["text"].upper()

                    if re.fullmatch(
                        r"(?:[123][GKR]|"
                        r"[23][AB][GKR]|"
                        r"(?:GM|SC|ST)[GKR]?H?)",
                        token
                    ):

                        category_headers.append({
                            "label": token,
                            "x0": round(word["x0"], 2),
                            "x1": round(word["x1"], 2),
                            "top": round(word["top"], 2),
                        })

                page_info = {
                    "page": idx + 1,
                    "width": round(page.width, 2),
                    "height": round(page.height, 2),
                    "words": len(words),
                    "lines": len(page.lines),
                    "rectangles": len(page.rects),
                    "category_header_candidates":
                        category_headers[:100],
                    "text_preview": lines[:35]
                        if idx == 0 else lines[:12],
                }

                pages.append(page_info)

            item = {
                "path": relative,
                "sha256": digest,
                "bytes": path.stat().st_size,
                "pages": count,
                "sampled_pages": pages,
            }

            pdf_evidence.append(item)

            emit("PDF_PROFILE:", item)

    except Exception as exc:

        item = {
            "path": relative,
            "error": type(exc).__name__,
        }

        pdf_errors.append(item)
        emit("PDF_ERROR:", item)

print("\n========== EXACT DUPLICATE PDF CHECK ==========")

duplicate_pdfs = []

for digest, names in pdf_hashes.items():

    if len(names) > 1:

        item = {
            "sha256": digest,
            "files": names,
        }

        duplicate_pdfs.append(item)

        emit("DUPLICATE_PDF_GROUP:", item)

print("PDF_FILES:", len(pdfs))
print("UNIQUE_PDF_HASHES:", len(pdf_hashes))
print("DUPLICATE_PDF_GROUPS:", len(duplicate_pdfs))
print("PDF_ERRORS:", len(pdf_errors))

# ==================================================
# 4. EXTRACT EXISTING CORE IMPLEMENTATIONS
# ==================================================

print("\n========== CORE ENGINE INSPECTION ==========")

targets = [
    "backend/app/features/predictions/service.py",
    "backend/app/features/predictions/routes.py",
    "backend/app/features/predictions/shortlist.py",
    "backend/app/features/admissions/routes.py",
    "backend/app/features/career/service.py",
    "backend/app/features/career/routes.py",
    "backend/app/integrations/qwen.py",
    "backend/app/workers/tasks.py",
    "backend/app/workers/celery_app.py",
    "backend/app/features/payments/service.py",
    "backend/alembic/versions/0002_verified_admission.py",
    "backend/tests/test_verified_admissions.py",
]

source_output = VERIFY / (
    "eduguide-core-implementation-" + STAMP + ".txt"
)

with source_output.open(
    "x", encoding="utf-8"
) as out:

    for filename in targets:

        path = ROOT / filename

        if not path.is_file():

            print("CORE_FILE_MISSING:", filename)
            continue

        digest = lock(path)

        source = path.read_text(
            encoding="utf-8-sig"
        )

        ast.parse(source)

        out.write("\n" + "=" * 70 + "\n")
        out.write("FILE: " + filename + "\n")
        out.write("SHA256: " + digest + "\n")
        out.write("=" * 70 + "\n")

        out.write(source + "\n")

        print(
            "CORE_FILE:", filename,
            "| LINES:", len(source.splitlines())
        )

    # Include only relevant ORM model definitions.

    model_path = (
        ROOT / "backend/app/core/models.py"
    )

    lock(model_path)

    source = model_path.read_text(
        encoding="utf-8-sig"
    )

    tree = ast.parse(source)
    lines = source.splitlines()

    selected = {
        "AdmissionSource",
        "AdmissionCutoff",
        "DataImport",
        "Cutoff",
        "Prediction",
        "Trend",
    }

    for node in tree.body:

        if (
            isinstance(node, ast.ClassDef)
            and node.name in selected
        ):

            out.write(
                "\nMODEL: " + node.name + "\n"
            )

            out.write("\n".join(
                lines[
                    node.lineno - 1:node.end_lineno
                ]
            ) + "\n")

            print("CORE_MODEL:", node.name)

# ==================================================
# 5. FINAL EVIDENCE AND IMMUTABILITY
# ==================================================

print("\n========== SOURCE IMMUTABILITY ==========")

for filename, expected in LOCKS.items():

    if sha(Path(filename)) != expected:

        raise RuntimeError(
            "Source changed: " + filename
        )

summary = {
    "csv_evidence": csv_evidence,
    "cross_round_comparisons": comparisons,
    "pdf_evidence": pdf_evidence,
    "duplicate_pdf_groups": duplicate_pdfs,
    "pdf_errors": pdf_errors,
    "locked_files": LOCKS,
    "core_source_snapshot": str(source_output),
    "core_source_snapshot_sha256": sha(source_output),
    "source_immutability": "PASS",
    "independent_pdf_csv_reconciliation": "PENDING",
    "database_writes": 0,
    "publication": "NONE",
}

output = VERIFY / (
    "kcet-batch-diagnostics-" + STAMP + ".json"
)

with output.open("x", encoding="utf-8") as f:
    json.dump(summary, f, indent=2, ensure_ascii=True)

print("\n========== FINAL BATCH SUMMARY ==========")

print("KCET_CSV_DATASETS:", len(csv_evidence))

print("KCET_CANDIDATE_RECORDS:",
      sum(i["rows"] for i in csv_evidence))

print("CROSS_ROUND_COMPARISONS:", len(comparisons))

print("IDENTICAL_CROSS_ROUND_PAYLOADS:", sum(
    item["identical_payload_ignoring_round"]
    for item in comparisons
))

print("PDF_FILES:", len(pdfs))
print("DUPLICATE_PDF_GROUPS:", len(duplicate_pdfs))
print("PDF_ERRORS:", len(pdf_errors))
print("LOCKED_FILES_UNCHANGED:", len(LOCKS))
print("SOURCE_IMMUTABILITY: PASS")
print("DATABASE_CONNECTION: NONE")
print("DATABASE_WRITES: NONE")
print("PUBLICATION: NONE")

print("DIAGNOSTICS_JSON:", output)
print("CORE_IMPLEMENTATION_REPORT:", source_output)
print("BATCH_DIAGNOSTICS: COMPLETE")