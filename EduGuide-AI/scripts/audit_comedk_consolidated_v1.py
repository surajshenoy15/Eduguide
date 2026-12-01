import csv
import hashlib
import json
import re
import sys

from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

ROOT = Path(sys.argv[1])
DATA = ROOT / "data"
VERIFY = DATA / "verification"

EXPECTED = {
    (2022, 1): 769,
    (2022, 2): 390,
    (2022, 3): 249,
    (2023, 1): 1129,
    (2023, 2): 583,
    (2023, 3): 455,
    (2024, 1): 1196,
    (2024, 2): 543,
    (2024, 3): 339,
    (2025, 1): 1102,
    (2025, 2): 174,
    (2025, 3): 508,
}

FIELDS = {
    "exam", "year", "round",
    "college_code", "college",
    "branch_code", "branch",
    "category", "closing_rank",
}

LOCKS = {}

STAMP = datetime.now(
    timezone.utc
).strftime("%Y%m%d-%H%M%S-%f")


def sha256(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


def lock(path):
    digest = sha256(path)
    LOCKS[str(path)] = digest
    return digest


def norm(value):
    return " ".join(
        str(value or "").split()
    )


def round_number(value):
    match = re.fullmatch(
        r"(?:ROUND\s*|R\s*)?([123])",
        norm(value).upper()
    )
    return int(match.group(1)) if match else None


def dataset_label(key):
    return f"COMEDK {key[0]} Round {key[1]}"


def relative(path):
    return str(path.relative_to(ROOT))


def duplicate_count(counter):
    return sum(
        n - 1 for n in counter.values()
        if n > 1
    )


def evidence_identity(path):
    name = path.stem.lower()

    if "comedk" not in name:
        return None

    years = re.findall(
        r"(?<!\d)(202[2-5])(?!\d)",
        name
    )

    rounds = re.findall(
        r"(?:^|[^a-z0-9])"
        r"(?:round|r)[ _-]*([123])"
        r"(?!\d)",
        name
    )

    if len(set(years)) != 1:
        return None

    if len(set(rounds)) != 1:
        return None

    key = (
        int(years[0]),
        int(rounds[0])
    )

    return key if key in EXPECTED else None


print("\n========================================")
print(" CONSOLIDATED COMEDK AUDIT V1")
print(" SCOPE: 2022-2025")
print("========================================")

print("EXPECTED_DATASETS:", len(EXPECTED))
print("EXPECTED_TOTAL_RECORDS:", sum(EXPECTED.values()))


# ==================================================
# 1. LOCK FINAL ROUND 3 DATABASE EVIDENCE
# ==================================================

print("\n========== FINAL R3 EVIDENCE LOCK ==========")

final_r3 = VERIFY / (
    "comedk-2022-r3-supabase-staged-v1-"
    "20261126-230118-386037.json"
)

expected_final_sha = (
    "c184b4b8f58f5376d2b2e2c69f2acb0a"
    "54c7c31ca46f1fdd134a49ce94126e14"
)

if not final_r3.is_file():
    raise RuntimeError("Final R3 database evidence missing.")

if lock(final_r3) != expected_final_sha:
    raise RuntimeError("Final R3 evidence checksum mismatch.")

final_r3_data = json.loads(
    final_r3.read_text(encoding="utf-8-sig")
)

required_final = {
    "database_equivalence": "PASS",
    "transaction_read_only": "on",
    "transaction_rollback": "PASS",
    "admission_cutoffs_total": 0,
    "csv_records": 249,
    "independent_semantic_validation": "PASS",
}

for field, expected_value in required_final.items():
    if final_r3_data.get(field) != expected_value:
        raise RuntimeError(
            "Final R3 evidence mismatch: " + field
        )

print("FINAL_R3_DATABASE_EVIDENCE: PASS")
print("FINAL_R3_EVIDENCE_SHA256:", expected_final_sha)


# ==================================================
# 2. DISCOVER EVERY CUTOFF-SHAPED CSV
# ==================================================

print("\n========== HISTORICAL CSV DISCOVERY ==========")

sources = defaultdict(list)
scan_errors = []

csv_paths = sorted(DATA.rglob("*.csv"))

print("CSV_FILES_TO_INSPECT:", len(csv_paths))

for path in csv_paths:

    try:

        with path.open(
            encoding="utf-8-sig",
            newline=""
        ) as f:

            reader = csv.DictReader(f)

            if not FIELDS.issubset(
                set(reader.fieldnames or [])
            ):
                continue

            rows = list(reader)

    except (UnicodeError, OSError, csv.Error) as exc:

        scan_errors.append({
            "path": relative(path),
            "error": type(exc).__name__,
        })

        continue

    grouped = defaultdict(list)
    unrelated_rows = 0

    for row in rows:

        if norm(row.get("exam")).upper() != "COMEDK":
            unrelated_rows += 1
            continue

        try:
            year = int(norm(row.get("year")))
        except ValueError:
            unrelated_rows += 1
            continue

        round_no = round_number(row.get("round"))
        key = (year, round_no)

        if key not in EXPECTED:
            unrelated_rows += 1
            continue

        grouped[key].append(row)

    if not grouped:
        continue

    digest = lock(path)

    for key, records in sorted(grouped.items()):

        categories = Counter()
        branches = set()
        colleges = set()
        raw_round_labels = set()

        invalid = 0
        logical = Counter()
        numeric = Counter()

        for row in records:

            try:

                if any(
                    not norm(row.get(field))
                    for field in FIELDS
                ):
                    raise ValueError("Empty field")

                rank = Decimal(
                    norm(row["closing_rank"])
                )

                if (
                    not rank.is_finite()
                    or rank <= 0
                    or rank != rank.to_integral_value()
                ):
                    raise ValueError("Invalid rank")

                rank = int(rank)

            except Exception:
                invalid += 1
                continue

            college = norm(
                row["college_code"]
            ).upper()

            branch = norm(
                row["branch_code"]
            ).upper()

            category = norm(
                row["category"]
            ).upper()

            categories[category] += 1
            colleges.add(college)
            branches.add(branch)

            raw_round_labels.add(
                norm(row["round"])
            )

            logical[
                (college, branch, category)
            ] += 1

            numeric[
                (college, category, rank)
            ] += 1

        single_dataset = (
            len(grouped) == 1
            and unrelated_rows == 0
        )

        candidate = {

            "path": relative(path),

            "sha256": digest,

            "records": len(records),

            "expected_records": EXPECTED[key],

            "total_file_rows": len(rows),

            "single_dataset_file": single_dataset,

            "categories": dict(categories),

            "unique_colleges": len(colleges),

            "unique_branch_codes": len(branches),

            "invalid_rows": invalid,

            "duplicate_logical_keys":
                duplicate_count(logical),

            "duplicate_numeric_keys":
                duplicate_count(numeric),

            "raw_round_labels":
                sorted(raw_round_labels),

            "count_matches_expected":
                len(records) == EXPECTED[key],
        }

        candidate["inventory_eligible"] = (
            candidate["count_matches_expected"]
            and single_dataset
            and invalid == 0
            and not duplicate_count(logical)
        )

        sources[key].append(candidate)

        print(
            f"{dataset_label(key)} | "
            f"ROWS={len(records)} | "
            f"EXPECTED={EXPECTED[key]} | "
            f"ELIGIBLE={candidate['inventory_eligible']} | "
            f"PATH={relative(path)}"
        )


# ==================================================
# 3. CATALOGUE PREVIOUS VERIFICATION EVIDENCE
# ==================================================

print("\n========== VERIFICATION EVIDENCE DISCOVERY ==========")

evidence = defaultdict(list)
text_reports = defaultdict(list)

evidence_errors = []

allowed_statuses = {
    "PASS",
    "FAIL",
    "NEEDS_REVIEW",
    "PENDING",
    "NONE",
    "NOT_RUN",
    "STAGED",
    "READ_ONLY_ROLLBACK",
}

for path in sorted(VERIFY.rglob("*")):

    if not path.is_file():
        continue

    key = evidence_identity(path)

    if key is None:
        continue

    if path.suffix.lower() == ".txt":

        text_reports[key].append({
            "path": relative(path),
            "sha256": lock(path),
        })

        continue

    if path.suffix.lower() != ".json":
        continue

    try:

        document = json.loads(
            path.read_text(encoding="utf-8-sig")
        )

    except (UnicodeError, OSError, ValueError) as exc:

        evidence_errors.append({
            "path": relative(path),
            "error": type(exc).__name__,
        })

        continue

    if not isinstance(document, dict):
        continue

    digest = lock(path)

    statuses = {}
    counts = {}
    source_hashes = {}

    # Only catalogue relevant audit metadata.
    # Do not expose arbitrary configuration values.

    for field, value in document.items():

        name = field.lower()

        if isinstance(value, str):

            if value.upper() in allowed_statuses:
                statuses[field] = value

            if (
                "sha" in name
                and ("csv" in name or "pdf" in name)
                and re.fullmatch(
                    r"[a-fA-F0-9]{64}",
                    value
                )
            ):
                source_hashes[field] = value.lower()

        elif isinstance(value, int) and not isinstance(
            value, bool
        ):

            if any(
                token in name
                for token in (
                    "record", "row", "missing",
                    "extra", "duplicate", "matched",
                    "import", "cutoff", "alias",
                    "branch", "college",
                    "database_writes"
                )
            ):
                counts[field] = value

    evidence[key].append({

        "path": relative(path),

        "sha256": digest,

        "statuses": statuses,

        "counts": counts,

        "reported_source_hashes": source_hashes,
    })


# ==================================================
# 4. LINK CSV CHECKSUMS TO AUDIT EVIDENCE
# ==================================================

print("\n========== DATASET EVIDENCE MATRIX ==========")

dataset_summaries = []

for key, expected_count in sorted(EXPECTED.items()):

    records = sources.get(key, [])
    reports = evidence.get(key, [])

    for candidate in records:

        matching_reports = []

        for item in reports:

            matches = [
                field
                for field, digest in
                item["reported_source_hashes"].items()
                if (
                    "csv" in field.lower()
                    and digest == candidate["sha256"]
                )
            ]

            if matches:

                matching_reports.append({
                    "path": item["path"],
                    "matching_fields": matches,
                    "statuses": item["statuses"],
                })

        candidate["checksum_linked_evidence"] = (
            matching_reports
        )

    eligible = [
        item for item in records
        if item["inventory_eligible"]
    ]

    eligible_hashes = sorted({
        item["sha256"] for item in eligible
    })

    linked_hashes = sorted({
        item["sha256"]
        for item in eligible
        if item["checksum_linked_evidence"]
    })

    pass_reports = [
        item for item in reports
        if "PASS" in {
            value.upper()
            for value in item["statuses"].values()
        }
    ]

    if not eligible:

        status = "NO_ELIGIBLE_CSV_FOUND"

    elif len(eligible_hashes) > 1:

        status = "MULTIPLE_SOURCE_VERSIONS"

    elif not linked_hashes:

        status = "SOURCE_EVIDENCE_LINK_PENDING"

    else:

        status = "CANDIDATE_IDENTIFIED"

    item = {
        "dataset": dataset_label(key),

        "year": key[0],

        "round": key[1],

        "expected_records": expected_count,

        "csv_candidates": records,

        "eligible_distinct_hashes":
            eligible_hashes,

        "checksum_linked_eligible_hashes":
            linked_hashes,

        "json_evidence_count": len(reports),

        "pass_report_count": len(pass_reports),

        "json_evidence": reports,

        "text_evidence": text_reports.get(key, []),

        "inventory_status": status,

        "authoritative_source_approved": False,
    }

    dataset_summaries.append(item)

    print(
        f"{dataset_label(key)} | "
        f"EXPECTED={expected_count} | "
        f"CSV_CANDIDATES={len(records)} | "
        f"ELIGIBLE_HASHES={len(eligible_hashes)} | "
        f"LINKED_HASHES={len(linked_hashes)} | "
        f"JSON_REPORTS={len(reports)} | "
        f"STATUS={status}"
    )

    for candidate in records:

        print(
            "  CSV:",
            candidate["path"]
        )

        print(
            "  ROWS:", candidate["records"],
            "SHA256:", candidate["sha256"]
        )

        print(
            "  CHECKSUM_LINKED_REPORTS:",
            len(
                candidate[
                    "checksum_linked_evidence"
                ]
            )
        )

        print(
            "  CATEGORY_COUNTS:",
            candidate["categories"]
        )


# ==================================================
# 5. SPECIAL PROVENANCE CASES
# ==================================================

print("\n========== 2024 R3 CORRECTED SOURCE DISCOVERY ==========")

for candidate in sources.get((2024, 3), []):

    print(
        "2024_R3_CANDIDATE:",
        candidate["path"]
    )

    print("RECORDS:", candidate["records"])
    print("SHA256:", candidate["sha256"])

    print(
        "EXPECTED_COUNT_MATCH:",
        candidate["count_matches_expected"]
    )

    for link in candidate[
        "checksum_linked_evidence"
    ]:

        print("LINKED_EVIDENCE:", link["path"])

        print("EVIDENCE_STATUS:", link["statuses"])


print("\n========== 2023 R3 SOURCE DISCOVERY ==========")

for candidate in sources.get((2023, 3), []):

    print(
        "2023_R3_CANDIDATE:",
        candidate["path"],
        "RECORDS:",
        candidate["records"]
    )


# ==================================================
# 6. CONFIRM SOURCE IMMUTABILITY
# ==================================================

print("\n========== POST-AUDIT SOURCE LOCKS ==========")

for filename, expected_sha in LOCKS.items():

    if sha256(Path(filename)) != expected_sha:

        raise RuntimeError(
            "Locked file changed: " + filename
        )

print("LOCKED_FILES_UNCHANGED:", len(LOCKS))
print("SOURCE_IMMUTABILITY: PASS")


# ==================================================
# 7. GOVERNANCE AND CONSOLIDATED SUMMARY
# ==================================================

governance = [
    {
        "dataset": "COMEDK 2024 Round 3",
        "issue": "Corrected staged source",
        "original_records": 213,
        "expected_corrected_records": 339,
        "action": "Confirm authoritative corrected CSV provenance",
    },
    {
        "dataset": "COMEDK 2023 Round 3",
        "issue": "Obsolete historical count",
        "obsolete_count": 583,
        "expected_verified_count": 455,
        "action": "Exclude superseded source versions",
    },
    {
        "dataset": "COMEDK 2022 Round 2",
        "issue": "Independent header extraction limitation",
        "action": "Retain semantic provenance limitation",
    },
    {
        "dataset": "COMEDK 2022 Round 3",
        "issue": "Explicit internal course alias",
        "branch_code": "CSAIML",
        "affected_records": 12,
        "action": "Preserve dataset-specific alias evidence",
    },
    {
        "dataset": "All COMEDK years",
        "issue": "Cross-year identity harmonization",
        "action": "Verify college and branch identities across years",
    },
]

status_counts = Counter(
    item["inventory_status"]
    for item in dataset_summaries
)

summary = {

    "scope": "COMEDK 2022-2025",

    "audit_version": 1,

    "expected_datasets": len(EXPECTED),

    "expected_records": sum(EXPECTED.values()),

    "dataset_summaries": dataset_summaries,

    "inventory_status_counts": dict(status_counts),

    "governance_issues": governance,

    "csv_scan_errors": scan_errors,

    "evidence_scan_errors": evidence_errors,

    "locked_files_count": len(LOCKS),

    "locked_file_hashes": LOCKS,

    "final_r3_evidence_lock": "PASS",

    "source_immutability": "PASS",

    "fresh_consolidated_database_equivalence":
        "PENDING",

    "authoritative_source_approval":
        "PENDING",

    "database_connection": "NONE",

    "database_writes": 0,

    "publication": "NONE",

    "final_verdict": "NEEDS_REVIEW",

    "created_at_utc":
        datetime.now(timezone.utc).isoformat(),
}

output = VERIFY / (
    "comedk-consolidated-evidence-audit-v1-"
    + STAMP + ".json"
)

with output.open(
    "x",
    encoding="utf-8"
) as f:

    json.dump(
        summary,
        f,
        indent=2,
        ensure_ascii=False
    )


print("\n========== CONSOLIDATED AUDIT SUMMARY ==========")

print("EXPECTED_DATASETS:", len(EXPECTED))
print("EXPECTED_RECORDS:", sum(EXPECTED.values()))

print(
    "DATASETS_WITH_ELIGIBLE_CSV:",
    sum(
        bool(item["eligible_distinct_hashes"])
        for item in dataset_summaries
    )
)

print(
    "DATASETS_WITH_CHECKSUM_LINKED_CSV:",
    sum(
        bool(
            item["checksum_linked_eligible_hashes"]
        )
        for item in dataset_summaries
    )
)

print(
    "DATASETS_WITH_JSON_EVIDENCE:",
    sum(
        item["json_evidence_count"] > 0
        for item in dataset_summaries
    )
)

print(
    "TOTAL_JSON_EVIDENCE_REPORTS:",
    sum(
        item["json_evidence_count"]
        for item in dataset_summaries
    )
)

print("INVENTORY_STATUS_COUNTS:", dict(status_counts))
print("CSV_SCAN_ERRORS:", len(scan_errors))
print("EVIDENCE_SCAN_ERRORS:", len(evidence_errors))
print("GOVERNANCE_ISSUES:", len(governance))
print("LOCKED_FILES_UNCHANGED:", len(LOCKS))

print("FRESH_DATABASE_EQUIVALENCE: PENDING")
print("AUTHORITATIVE_SOURCE_APPROVAL: PENDING")
print("DATABASE_CONNECTION: NONE")
print("DATABASE_WRITES: NONE")
print("SOURCE_MODIFICATIONS: NONE")
print("PUBLICATION: NONE")
print("FINAL_VERDICT: NEEDS_REVIEW")

print("CONSOLIDATED_REPORT:", output)
print("CONSOLIDATED_REPORT_SHA256:", sha256(output))

print("EVIDENCE_INVENTORY_EXECUTION: COMPLETE")