import csv
import hashlib
import json
import re
import sys

from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pdfplumber


ROOT = Path(sys.argv[1])

CSV_PATH = (
    ROOT / "data" / "historical" /
    "COMEDK_2022_Round3.csv"
)

PDF_ROOT = ROOT / "data" / "pdfs"

VERIFY_DIR = ROOT / "data" / "verification"

FIELDS = (
    "exam",
    "year",
    "round",
    "college_code",
    "college",
    "branch_code",
    "branch",
    "category",
    "closing_rank",
)


def sha256(path):

    digest = hashlib.sha256()

    with path.open("rb") as f:

        for chunk in iter(
            lambda: f.read(1024 * 1024),
            b""
        ):
            digest.update(chunk)

    return digest.hexdigest()


def norm(value):

    if value is None:
        return ""

    return " ".join(str(value).split())


def valid_rank(value):

    if isinstance(value, bool):
        raise ValueError("Boolean rank")

    number = Decimal(norm(value))

    if not number.is_finite():
        raise ValueError("Non-finite rank")

    if number != number.to_integral_value():
        raise ValueError("Fractional rank")

    number = int(number)

    if number <= 0:
        raise ValueError("Non-positive rank")

    return number


def duplicates(counter):

    return sum(
        count - 1
        for count in counter.values()
        if count > 1
    )


print("\n========== HISTORICAL CSV ==========")

csv_sha_before = sha256(CSV_PATH)

print("CSV_PATH:", CSV_PATH)
print("CSV_SHA256:", csv_sha_before)
print("CSV_BYTES:", CSV_PATH.stat().st_size)

with CSV_PATH.open(
    "r",
    encoding="utf-8-sig",
    newline=""
) as f:

    reader = csv.DictReader(f)

    headers = reader.fieldnames or []

    rows = list(reader)

print("CSV_HEADERS:", "|".join(headers))
print("CSV_RECORDS:", len(rows))

missing_fields = [
    field for field in FIELDS
    if field not in headers
]

print(
    "MISSING_REQUIRED_COLUMNS:",
    len(missing_fields)
)

if missing_fields:

    raise RuntimeError(
        "Missing columns: " +
        ",".join(missing_fields)
    )


# ==================================================
# CSV RECORD INTEGRITY
# ==================================================

categories = Counter()
exams = Counter()
years = Counter()
rounds = Counter()

college_codes = set()
branch_codes = set()

college_names = defaultdict(set)
branch_names = defaultdict(set)
branch_counts = Counter()

numeric_keys = Counter()
logical_keys = Counter()
full_keys = Counter()

invalid_rows = []
wrong_identity_rows = []

ranks = []

for line_no, row in enumerate(rows, 2):

    missing = [
        field for field in FIELDS
        if not norm(row.get(field))
    ]

    if missing:

        invalid_rows.append({
            "line": line_no,
            "reason": "EMPTY_REQUIRED_FIELDS",
            "fields": missing,
        })

        continue

    try:

        rank = valid_rank(
            row["closing_rank"]
        )

    except Exception:

        invalid_rows.append({
            "line": line_no,
            "reason": "INVALID_CLOSING_RANK",
            "value": row["closing_rank"],
        })

        continue

    exam = norm(row["exam"]).upper()
    year = norm(row["year"])
    round_name = norm(row["round"]).upper()

    college_code = norm(
        row["college_code"]
    ).upper()

    college = norm(row["college"])

    branch_code = norm(
        row["branch_code"]
    ).upper()

    branch = norm(row["branch"])

    category = norm(
        row["category"]
    ).upper()

    exams[exam] += 1
    years[year] += 1
    rounds[round_name] += 1
    categories[category] += 1

    if (
        exam != "COMEDK"
        or year != "2022"
        or round_name != "ROUND 3"
    ):

        wrong_identity_rows.append({
            "line": line_no,
            "exam": exam,
            "year": year,
            "round": round_name,
        })

    college_codes.add(college_code)
    branch_codes.add(branch_code)

    college_names[college_code].add(college)
    branch_names[branch_code].add(branch)

    branch_counts[branch_code] += 1

    numeric_keys[
        (
            college_code,
            category,
            rank,
        )
    ] += 1

    logical_keys[
        (
            exam,
            year,
            round_name,
            college_code,
            branch_code,
            category,
        )
    ] += 1

    full_keys[
        (
            exam,
            year,
            round_name,
            college_code,
            college.casefold(),
            branch_code,
            branch.casefold(),
            category,
            rank,
        )
    ] += 1

    ranks.append(rank)


print("\n========== CSV DATASET IDENTITY ==========")

print("EXAMS:", dict(exams))
print("YEARS:", dict(years))
print("ROUNDS:", dict(rounds))

print(
    "WRONG_DATASET_IDENTITY_ROWS:",
    len(wrong_identity_rows)
)

print("\n========== CSV CATEGORY COUNTS ==========")

for category, count in sorted(
    categories.items()
):

    print(
        f"CATEGORY={category} RECORDS={count}"
    )


print("\n========== CSV INTEGRITY ==========")

print("CSV_VALID_ROWS:", len(ranks))
print("CSV_INVALID_ROWS:", len(invalid_rows))

print(
    "CSV_UNIQUE_COLLEGES:",
    len(college_codes)
)

print(
    "CSV_UNIQUE_BRANCH_CODES:",
    len(branch_codes)
)

print(
    "CSV_DUPLICATE_NUMERIC_KEYS:",
    duplicates(numeric_keys)
)

print(
    "CSV_DUPLICATE_LOGICAL_KEYS:",
    duplicates(logical_keys)
)

print(
    "CSV_DUPLICATE_FULL_KEYS:",
    duplicates(full_keys)
)

print(
    "CSV_MIN_CLOSING_RANK:",
    min(ranks) if ranks else None
)

print(
    "CSV_MAX_CLOSING_RANK:",
    max(ranks) if ranks else None
)

college_name_conflicts = {
    code: sorted(names)
    for code, names in college_names.items()
    if len({
        name.casefold() for name in names
    }) > 1
}

branch_name_conflicts = {
    code: sorted(names)
    for code, names in branch_names.items()
    if len({
        name.casefold() for name in names
    }) > 1
}

print(
    "COLLEGE_CODE_NAME_CONFLICTS:",
    len(college_name_conflicts)
)

print(
    "BRANCH_CODE_NAME_CONFLICTS:",
    len(branch_name_conflicts)
)

for row in invalid_rows[:20]:
    print("INVALID_ROW:", row)

for row in wrong_identity_rows[:20]:
    print("IDENTITY_ERROR:", row)

for key, count in numeric_keys.items():

    if count > 1:
        print("DUPLICATE_NUMERIC_KEY:", key, count)

for key, count in logical_keys.items():

    if count > 1:
        print("DUPLICATE_LOGICAL_KEY:", key, count)


print("\n========== BRANCH INVENTORY ==========")

for code, count in branch_counts.most_common():

    names = "|".join(
        sorted(branch_names[code])
    )

    print(
        f"BRANCH_CODE={code} "
        f"RECORDS={count} "
        f"NAME={names}"
    )


# ==================================================
# DISCOVER LOCAL PDF CANDIDATES
# ==================================================

print("\n========== LOCAL PDF DISCOVERY ==========")

if not PDF_ROOT.is_dir():
    raise RuntimeError("PDF root not found.")

all_pdfs = sorted(
    path for path in PDF_ROOT.rglob("*")
    if path.is_file()
    and path.suffix.lower() == ".pdf"
)

print("TOTAL_LOCAL_PDFS:", len(all_pdfs))

candidate_paths = []

for path in all_pdfs:

    relative = str(
        path.relative_to(PDF_ROOT)
    ).lower()

    searchable = re.sub(
        r"[_\-]+",
        " ",
        relative
    )

    has_year = "2022" in searchable

    has_round3 = bool(
        re.search(
            r"\b(?:round\s*0?3|"
            r"r\s*0?3|"
            r"third\s*round)\b",
            searchable
        )
    )

    has_comedk = "comedk" in searchable

    if (
        (has_year and has_comedk)
        or
        (has_round3 and has_year)
        or
        (has_round3 and has_comedk)
    ):

        candidate_paths.append(path)

print(
    "PDF_CANDIDATES_DISCOVERED:",
    len(candidate_paths)
)

pdf_candidates = []
pdf_source_hashes = {}

for path in candidate_paths:

    print("\n----------------------------------------")
    print("PDF_CANDIDATE:", path)

    pdf_sha = sha256(path)

    pdf_source_hashes[str(path)] = pdf_sha

    info = {
        "path": str(path),
        "sha256": pdf_sha,
        "bytes": path.stat().st_size,
        "pages": None,
        "identity_text": "",
        "identity_checks": {},
        "target_identity_candidate": False,
    }

    print("PDF_SHA256:", pdf_sha)
    print("PDF_BYTES:", info["bytes"])

    try:

        with pdfplumber.open(path) as doc:

            info["pages"] = len(doc.pages)

            first_page_text = (
                doc.pages[0].extract_text()
                if doc.pages else ""
            ) or ""

            compact = norm(first_page_text)

            # Use the first portion of the document
            # to check the actual printed identity.

            identity = compact[:1000]

            info["identity_text"] = identity

            checks = {
                "engineering": bool(
                    re.search(
                        r"\bengineering\b",
                        identity,
                        re.I
                    )
                ),

                "year_2022": bool(
                    re.search(
                        r"\b2022\b|"
                        r"\b\d{1,2}[./-]"
                        r"\d{1,2}[./-]22\b",
                        identity
                    )
                ),

                "round_3": bool(
                    re.search(
                        r"\bround\s*0?3\b|"
                        r"\b3rd\s*round\b|"
                        r"\bthird\s*round\b",
                        identity,
                        re.I
                    )
                ),

                "cutoff": bool(
                    re.search(
                        r"cut[\s-]*off",
                        identity,
                        re.I
                    )
                ),

                "general_merit": bool(
                    re.search(
                        r"general\s*merit|\bGM\b",
                        identity,
                        re.I
                    )
                ),
            }

            info["identity_checks"] = checks

            info["target_identity_candidate"] = all(
                checks[field]
                for field in (
                    "engineering",
                    "year_2022",
                    "round_3",
                    "cutoff",
                )
            )

            print("PDF_PAGES:", info["pages"])

            for key, value in checks.items():

                print(
                    key.upper() + ":",
                    str(value).upper()
                )

            print(
                "TARGET_IDENTITY_CANDIDATE:",
                info["target_identity_candidate"]
            )

            print(
                "PDF_IDENTITY_TEXT:",
                identity[:750]
            )

            # Collect basic geometry for the next
            # verifier without interpreting cutoff cells.

            if doc.pages:

                page = doc.pages[0]

                info["first_page_geometry"] = {
                    "width": float(page.width),
                    "height": float(page.height),
                    "words": len(
                        page.extract_words()
                    ),
                    "lines": len(page.lines),
                    "rectangles": len(page.rects),
                }

                print(
                    "FIRST_PAGE_GEOMETRY:",
                    info["first_page_geometry"]
                )

    except Exception as exc:

        info["inspection_error"] = (
            type(exc).__name__
            + ": "
            + str(exc)
        )

        print(
            "PDF_INSPECTION_ERROR:",
            info["inspection_error"]
        )

    pdf_candidates.append(info)


# ==================================================
# IDENTIFY DISTINCT TARGET SOURCE FILES
# ==================================================

target_candidates = [
    item for item in pdf_candidates
    if item["target_identity_candidate"]
]

unique_target_hashes = {
    item["sha256"]
    for item in target_candidates
}

print("\n========== TARGET PDF SUMMARY ==========")

print(
    "TARGET_PDF_CANDIDATES:",
    len(target_candidates)
)

print(
    "DISTINCT_TARGET_PDF_HASHES:",
    len(unique_target_hashes)
)

for item in target_candidates:

    print("TARGET_PDF_PATH:", item["path"])
    print("TARGET_PDF_SHA256:", item["sha256"])
    print("TARGET_PDF_PAGES:", item["pages"])
    print("TARGET_PDF_BYTES:", item["bytes"])


# ==================================================
# RECHECK IMMUTABLE SOURCE FILES
# ==================================================

csv_sha_after = sha256(CSV_PATH)

if csv_sha_before != csv_sha_after:

    raise RuntimeError(
        "CSV changed during inventory."
    )

for path, expected_sha in pdf_source_hashes.items():

    if sha256(Path(path)) != expected_sha:

        raise RuntimeError(
            "PDF changed during inventory: " + path
        )

csv_integrity_pass = (
    len(rows) > 0
    and not invalid_rows
    and not wrong_identity_rows
    and not duplicates(full_keys)
    and not duplicates(logical_keys)
)

inventory_status = (
    "PASS"
    if (
        csv_integrity_pass
        and len(unique_target_hashes) == 1
    )
    else "NEEDS_REVIEW"
)


# ==================================================
# VERSIONED EVIDENCE
# ==================================================

stamp = datetime.now(
    timezone.utc
).strftime("%Y%m%d-%H%M%S-%f")

summary_path = (
    VERIFY_DIR /
    f"comedk-2022-r3-source-inventory-v1-{stamp}.json"
)

summary = {

    "dataset":
        "COMEDK 2022 Round 3",

    "csv_path":
        str(CSV_PATH),

    "csv_sha256":
        csv_sha_before,

    "csv_records":
        len(rows),

    "csv_valid_rows":
        len(ranks),

    "csv_headers":
        headers,

    "csv_categories":
        dict(categories),

    "csv_unique_colleges":
        len(college_codes),

    "csv_unique_branch_codes":
        len(branch_codes),

    "csv_duplicate_numeric_keys":
        duplicates(numeric_keys),

    "csv_duplicate_logical_keys":
        duplicates(logical_keys),

    "csv_duplicate_full_keys":
        duplicates(full_keys),

    "invalid_rows":
        invalid_rows,

    "wrong_dataset_identity_rows":
        wrong_identity_rows,

    "college_name_conflicts":
        college_name_conflicts,

    "branch_name_conflicts":
        branch_name_conflicts,

    "branch_counts":
        dict(branch_counts),

    "pdf_candidates":
        pdf_candidates,

    "target_pdf_candidates":
        target_candidates,

    "distinct_target_pdf_hashes":
        len(unique_target_hashes),

    "csv_integrity":
        "PASS" if csv_integrity_pass
        else "NEEDS_REVIEW",

    "source_inventory":
        inventory_status,

    "pdf_numeric_reconciliation":
        "PENDING",

    "pdf_semantic_validation":
        "PENDING",

    "database_equivalence":
        "PENDING",

    "source_csv_modified":
        False,

    "source_pdf_modified":
        False,

    "database_writes":
        0,

    "publication":
        "NONE",

    "final_verdict":
        "NEEDS_REVIEW",

    "created_at_utc":
        datetime.now(timezone.utc).isoformat(),
}

with summary_path.open(
    "x",
    encoding="utf-8"
) as f:

    json.dump(
        summary,
        f,
        indent=2,
        ensure_ascii=False
    )


print("\n========== FINAL 2022 R3 INVENTORY ==========")

print("CSV_RECORDS:", len(rows))
print("CSV_CATEGORY_COUNTS:", dict(categories))
print("CSV_UNIQUE_COLLEGES:", len(college_codes))
print("CSV_UNIQUE_BRANCH_CODES:", len(branch_codes))
print("CSV_INVALID_ROWS:", len(invalid_rows))

print(
    "CSV_DUPLICATE_NUMERIC_KEYS:",
    duplicates(numeric_keys)
)

print(
    "CSV_DUPLICATE_LOGICAL_KEYS:",
    duplicates(logical_keys)
)

print(
    "CSV_DUPLICATE_FULL_KEYS:",
    duplicates(full_keys)
)

print(
    "CSV_INTEGRITY:",
    summary["csv_integrity"]
)

print(
    "TARGET_PDF_CANDIDATES:",
    len(target_candidates)
)

print(
    "DISTINCT_TARGET_PDF_HASHES:",
    len(unique_target_hashes)
)

print("SOURCE_INVENTORY:", inventory_status)
print("SUMMARY_REPORT:", summary_path)
print("CSV_SOURCE_UNCHANGED: YES")
print("PDF_SOURCES_UNCHANGED: YES")
print("DATABASE_CONNECTION: NONE")
print("DATABASE_WRITES: NONE")
print("PUBLICATION: NONE")
print("FINAL_VERDICT: NEEDS_REVIEW")

sys.exit(
    0 if inventory_status == "PASS" else 2
)