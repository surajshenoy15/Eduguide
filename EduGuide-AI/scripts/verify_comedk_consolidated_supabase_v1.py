import base64
import csv
import hashlib
import json
import os
import re
import sys

from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlparse


EXPECTED = {
    (2022, 1): (769, 592, 177),
    (2022, 2): (390, 390, 0),
    (2022, 3): (249, 249, 0),
    (2023, 1): (1129, 819, 310),
    (2023, 2): (583, 583, 0),
    (2023, 3): (455, 455, 0),
    (2024, 1): (1196, 864, 332),
    (2024, 2): (543, 543, 0),
    (2024, 3): (339, 339, 0),
    (2025, 1): (1102, 824, 278),
    (2025, 2): (174, 0, 174),
    (2025, 3): (508, 508, 0),
}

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

EXPECTED_HOST = (
    "aws-0-ap-south-1.pooler.supabase.com"
)

INVENTORY_NAME = (
    "comedk-consolidated-evidence-audit-v1-"
    "20261126-173322-941926.json"
)

INVENTORY_SHA = (
    "de7d994ca6f0ce3ececcdd1254abf508"
    "9876adf28fd88d85e6ff2e59aa6a70e2"
)

CORRECTED_2024_R3_SHA = (
    "96d9673d16045b269368a3d52e6454b95"
    "42b618b79fbb08f745a7e2ba5d17d7b"
)

R3_2023_SHA = (
    "2460777b32657b2cc2fb63385bec24d05"
    "b8e242ffb1ea775a013ef6a9d917830"
)


def sha256(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


def norm(value):

    if value is None:
        return ""

    return " ".join(str(value).split())


def integer(value):

    if isinstance(value, bool):
        raise ValueError("Boolean is not an integer field")

    number = Decimal(norm(value))

    if (
        not number.is_finite()
        or number != number.to_integral_value()
        or number <= 0
    ):
        raise ValueError("Invalid positive integer")

    return int(number)


def dataset_key(row):

    try:

        if norm(row.get("exam")).upper() != "COMEDK":
            return None

        year = integer(row.get("year"))

        match = re.fullmatch(
            r"(?:ROUND\s*|R\s*)?([123])",
            norm(row.get("round")).upper()
        )

        if not match:
            return None

        key = (year, int(match.group(1)))

        return key if key in EXPECTED else None

    except Exception:

        return None


def label(key):
    return f"COMEDK {key[0]} Round {key[1]}"


def canonical(row):

    if any(
        not norm(row.get(field))
        for field in FIELDS
    ):
        raise ValueError("Missing required cutoff field")

    category = norm(row["category"]).upper()

    # No new category aliases are silently introduced.
    if category not in {"GM", "KKR"}:
        raise ValueError("Unexpected category")

    return (
        norm(row["exam"]).upper(),
        integer(row["year"]),
        norm(row["round"]).upper(),
        norm(row["college_code"]).upper(),
        norm(row["college"]).casefold(),
        norm(row["branch_code"]).upper(),
        norm(row["branch"]).casefold(),
        category,
        integer(row["closing_rank"]),
    )


def numeric(record):

    return (
        record[0],
        record[1],
        record[2],
        record[3],
        record[7],
        record[8],
    )


def logical(record):

    return (
        record[0],
        record[1],
        record[2],
        record[3],
        record[5],
        record[7],
    )


def raw_key(row):

    return json.dumps(
        [row.get(field) for field in FIELDS],
        ensure_ascii=True,
        sort_keys=True,
        default=str
    )


def duplicate_count(counter):

    return sum(
        n - 1
        for n in counter.values()
        if n > 1
    )


def extract_rows(value, depth=0):

    if depth > 12:
        raise ValueError("Payload recursion limit")

    if value is None:
        return []

    if isinstance(value, str):

        return extract_rows(
            json.loads(value),
            depth + 1
        )

    if isinstance(value, list):

        if not value:
            return []

        if any(
            isinstance(item, dict)
            and (
                "exam" in item
                or "college_code" in item
                or "closing_rank" in item
            )
            for item in value
        ):

            # Preserve malformed entries for auditing.
            return value

        result = []

        for item in value:
            result.extend(
                extract_rows(item, depth + 1)
            )

        return result

    if isinstance(value, dict):

        if (
            "exam" in value
            or "college_code" in value
            or "closing_rank" in value
        ):
            return [value]

        candidates = []

        for field in (
            "rows", "data", "records",
            "payload", "content"
        ):

            if field in value:

                result = extract_rows(
                    value[field],
                    depth + 1
                )

                if result:
                    candidates.append(result)

        if len(candidates) > 1:

            first = candidates[0]

            if any(
                item != first
                for item in candidates[1:]
            ):
                raise ValueError(
                    "Ambiguous nested row payload"
                )

        return candidates[0] if candidates else []

    return []


# ==================================================
# HOST MODE: LOCK AND PREPARE REFERENCE SOURCES
# ==================================================

def prepare(root):

    inventory_path = (
        root / "data" / "verification" /
        INVENTORY_NAME
    )

    if sha256(inventory_path) != INVENTORY_SHA:
        raise RuntimeError(
            "Consolidated inventory checksum mismatch"
        )

    inventory = json.loads(
        inventory_path.read_text(
            encoding="utf-8-sig"
        )
    )

    if (
        inventory["expected_datasets"] != 12
        or inventory["expected_records"] != 7437
        or inventory["source_immutability"] != "PASS"
        or inventory["inventory_status_counts"]
            != {"CANDIDATE_IDENTIFIED": 12}
    ):
        raise RuntimeError(
            "Consolidated inventory gate failed"
        )

    locks = inventory["locked_file_hashes"]

    if len(locks) != 109:
        raise RuntimeError(
            "Unexpected prior evidence lock count"
        )

    for filename, expected_sha in locks.items():

        if sha256(Path(filename)) != expected_sha:
            raise RuntimeError(
                "Previously locked file changed: "
                + filename
            )

    datasets = []
    discovered = set()

    for item in inventory["dataset_summaries"]:

        key = (
            int(item["year"]),
            int(item["round"])
        )

        if key not in EXPECTED or key in discovered:
            raise RuntimeError(
                "Unexpected dataset identity"
            )

        discovered.add(key)

        hashes = item[
            "checksum_linked_eligible_hashes"
        ]

        if len(hashes) != 1:
            raise RuntimeError(
                "Ambiguous source: " + label(key)
            )

        matches = [
            candidate
            for candidate in item["csv_candidates"]
            if (
                candidate["inventory_eligible"]
                and candidate["sha256"] == hashes[0]
                and candidate[
                    "checksum_linked_evidence"
                ]
            )
        ]

        if not matches:
            raise RuntimeError(
                "Eligible source missing"
            )

        matches.sort(
            key=lambda item: item["path"]
        )

        candidate = matches[0]

        path = root / candidate["path"]

        source_sha = sha256(path)

        if source_sha != hashes[0]:
            raise RuntimeError(
                "Selected CSV checksum mismatch"
            )

        if key == (2024, 3):

            if (
                source_sha != CORRECTED_2024_R3_SHA
                or path.name
                    != "COMEDK_2024_Round3_corrected_candidate_v1.csv"
            ):
                raise RuntimeError(
                    "Incorrect 2024 Round 3 source"
                )

        if key == (2023, 3):

            if source_sha != R3_2023_SHA:
                raise RuntimeError(
                    "Incorrect 2023 Round 3 source"
                )

        with path.open(
            encoding="utf-8-sig",
            newline=""
        ) as f:

            rows = list(csv.DictReader(f))

        records = []

        for row in rows:

            if dataset_key(row) != key:
                raise RuntimeError(
                    "CSV contains unrelated rows"
                )

            records.append(canonical(row))

        total, gm, kkr = EXPECTED[key]

        categories = Counter(
            record[7] for record in records
        )

        if (
            len(records) != total
            or categories["GM"] != gm
            or categories["KKR"] != kkr
            or duplicate_count(Counter(records))
            or duplicate_count(
                Counter(
                    logical(record)
                    for record in records
                )
            )
        ):
            raise RuntimeError(
                "CSV integrity failed: " + label(key)
            )

        datasets.append({
            "year": key[0],
            "round": key[1],
            "dataset": label(key),
            "path": candidate["path"],
            "sha256": source_sha,
            "rows": rows,
            "categories": dict(categories),
            "linked_evidence": candidate[
                "checksum_linked_evidence"
            ],
        })

    if discovered != set(EXPECTED):
        raise RuntimeError(
            "Dataset coverage incomplete"
        )

    if sum(
        len(item["rows"])
        for item in datasets
    ) != 7437:

        raise RuntimeError(
            "Unexpected aggregate record count"
        )

    payload = {
        "inventory_sha256": INVENTORY_SHA,
        "locked_files": len(locks),
        "datasets": sorted(
            datasets,
            key=lambda item: (
                item["year"],
                item["round"]
            )
        ),
    }

    encoded = base64.b64encode(
        json.dumps(
            payload,
            sort_keys=True,
            ensure_ascii=True
        ).encode("utf-8")
    ).decode("ascii")

    # Host mode emits only the transport payload.
    print(encoded)


# ==================================================
# CONTAINER MODE: SINGLE DATABASE SNAPSHOT
# ==================================================

def audit(encoded):

    from sqlalchemy import create_engine

    bundle = json.loads(
        base64.b64decode(encoded)
    )

    if bundle["inventory_sha256"] != INVENTORY_SHA:
        raise RuntimeError("Inventory identity mismatch")

    if len(bundle["datasets"]) != 12:
        raise RuntimeError("Missing reference datasets")

    reference = {}

    print("\n========== LOCKED CSV REFERENCE ==========")

    for item in bundle["datasets"]:

        key = (
            item["year"],
            item["round"]
        )

        if key in reference or key not in EXPECTED:
            raise RuntimeError("Invalid reference key")

        rows = item["rows"]

        records = [
            canonical(row)
            for row in rows
        ]

        if (
            len(records) != EXPECTED[key][0]
            or any(
                dataset_key(row) != key
                for row in rows
            )
        ):
            raise RuntimeError(
                "Transported source identity mismatch"
            )

        reference[key] = {
            "source": item["path"],
            "sha256": item["sha256"],
            "full": Counter(records),
            "numeric": Counter(
                numeric(record)
                for record in records
            ),
            "raw": Counter(
                raw_key(row)
                for row in rows
            ),
        }

        print(
            f"{label(key)} "
            f"ROWS={len(records)} "
            f"SOURCE={item['path']}"
        )

    if set(reference) != set(EXPECTED):
        raise RuntimeError("Reference coverage mismatch")

    print("REFERENCE_DATASETS: 12")
    print("REFERENCE_RECORDS: 7437")
    print("LOCKED_SOURCE_EVIDENCE: PASS")

    url = os.environ["DATABASE_URL"]

    host = urlparse(url).hostname

    if host != EXPECTED_HOST:
        raise RuntimeError(
            "Unexpected database host; audit stopped"
        )

    engine = create_engine(
        url,
        pool_pre_ping=True
    )

    summary = {
        "scope": "COMEDK 2022-2025",
        "audit_version": 1,
        "database_host": host,
        "inventory_sha256": INVENTORY_SHA,
        "expected_datasets": 12,
        "expected_records": 7437,
        "database_writes": 0,
        "publication": "NONE",
        "final_verdict": "NEEDS_REVIEW",
    }

    findings = []
    candidates = defaultdict(list)

    try:

        with engine.connect() as conn:

            transaction = conn.begin()

            try:

                conn.exec_driver_sql(
                    "SET TRANSACTION ISOLATION LEVEL "
                    "REPEATABLE READ, READ ONLY"
                )

                conn.exec_driver_sql(
                    "SET LOCAL statement_timeout = '60s'"
                )

                read_only = conn.exec_driver_sql(
                    "SHOW transaction_read_only"
                ).scalar_one()

                isolation = conn.exec_driver_sql(
                    "SHOW transaction_isolation"
                ).scalar_one()

                if (
                    read_only != "on"
                    or isolation != "repeatable read"
                ):
                    raise RuntimeError(
                        "Read-only snapshot gate failed"
                    )

                version = conn.exec_driver_sql(
                    "SHOW server_version"
                ).scalar_one()

                imports_total = conn.exec_driver_sql(
                    "SELECT COUNT(*) FROM data_imports"
                ).scalar_one()

                legacy_total = conn.exec_driver_sql(
                    "SELECT COUNT(*) FROM cutoffs"
                ).scalar_one()

                published_total = conn.exec_driver_sql(
                    "SELECT COUNT(*) FROM admission_cutoffs"
                ).scalar_one()

                imports = conn.exec_driver_sql(
                    "SELECT id, filename, status, rows, "
                    "published_at FROM data_imports"
                ).mappings().all()

                summary.update({
                    "transaction_read_only": read_only,
                    "transaction_isolation": isolation,
                    "postgres_version": version,
                    "data_imports_total": imports_total,
                    "legacy_cutoffs_total": legacy_total,
                    "admission_cutoffs_total":
                        published_total,
                })

                print("\n========== DATABASE SNAPSHOT ==========")

                print("DATABASE_HOST:", host)
                print("TRANSACTION_READ_ONLY:", read_only)
                print("TRANSACTION_ISOLATION:", isolation)
                print("POSTGRES_VERSION:", version)
                print("DATA_IMPORTS_TOTAL:", imports_total)
                print("LEGACY_CUTOFFS_TOTAL:", legacy_total)
                print("ADMISSION_CUTOFFS_TOTAL:", published_total)

                if len(imports) != imports_total:

                    findings.append({
                        "issue": "IMPORT_SNAPSHOT_COUNT_MISMATCH"
                    })

                print("\n========== IMPORT CLASSIFICATION ==========")

                ignored = 0

                for imported in imports:

                    import_id = str(imported["id"])

                    filename = norm(
                        imported["filename"]
                    )

                    status = norm(
                        imported["status"]
                    ).lower()

                    filename_in_scope = (
                        "comedk" in filename.casefold()
                        and bool(
                            re.search(
                                r"202[2-5]",
                                filename
                            )
                        )
                    )

                    try:

                        rows = extract_rows(
                            imported["rows"]
                        )

                    except Exception as exc:

                        findings.append({
                            "issue": "PAYLOAD_PARSE_ERROR",
                            "import_id": import_id,
                            "error": type(exc).__name__,
                            "filename_in_scope":
                                filename_in_scope,
                        })

                        continue

                    grouped = defaultdict(list)
                    unrelated = 0

                    for row in rows:

                        if not isinstance(row, dict):

                            unrelated += 1
                            continue

                        key = dataset_key(row)

                        if key is None:

                            unrelated += 1
                            continue

                        grouped[key].append(row)

                    if not grouped:

                        if filename_in_scope:

                            findings.append({
                                "issue":
                                    "COMEDK_IMPORT_WITHOUT_TARGET_ROWS",
                                "import_id": import_id,
                                "filename": filename,
                            })

                        else:
                            ignored += 1

                        continue

                    for key, target_rows in grouped.items():

                        records = []
                        valid_raw = []
                        malformed = 0

                        for row in target_rows:

                            try:

                                records.append(
                                    canonical(row)
                                )

                                valid_raw.append(
                                    raw_key(row)
                                )

                            except Exception:

                                malformed += 1

                        full_counter = Counter(records)

                        numeric_counter = Counter(
                            numeric(record)
                            for record in records
                        )

                        logical_counter = Counter(
                            logical(record)
                            for record in records
                        )

                        raw_counter = Counter(valid_raw)

                        source = reference[key]

                        categories = Counter(
                            record[7]
                            for record in records
                        )

                        full_missing = sum(
                            (
                                source["full"]
                                - full_counter
                            ).values()
                        )

                        full_extra = sum(
                            (
                                full_counter
                                - source["full"]
                            ).values()
                        )

                        numeric_missing = sum(
                            (
                                source["numeric"]
                                - numeric_counter
                            ).values()
                        )

                        numeric_extra = sum(
                            (
                                numeric_counter
                                - source["numeric"]
                            ).values()
                        )

                        raw_missing = sum(
                            (
                                source["raw"]
                                - raw_counter
                            ).values()
                        )

                        raw_extra = sum(
                            (
                                raw_counter
                                - source["raw"]
                            ).values()
                        )

                        total, gm, kkr = EXPECTED[key]

                        candidate = {
                            "dataset": label(key),
                            "import_id": import_id,
                            "filename": filename,
                            "status": status,
                            "published_at": (
                                str(imported["published_at"])
                                if imported["published_at"]
                                    is not None
                                else None
                            ),
                            "target_rows": len(target_rows),
                            "parsed_rows": len(records),
                            "target_gm": categories["GM"],
                            "target_kkr": categories["KKR"],
                            "unrelated_rows": (
                                len(rows) - len(target_rows)
                            ),
                            "malformed_rows": malformed,
                            "duplicate_full_keys":
                                duplicate_count(full_counter),
                            "duplicate_logical_keys":
                                duplicate_count(logical_counter),
                            "duplicate_numeric_keys":
                                duplicate_count(numeric_counter),
                            "full_missing": full_missing,
                            "full_extra": full_extra,
                            "numeric_missing": numeric_missing,
                            "numeric_extra": numeric_extra,
                            "raw_missing": raw_missing,
                            "raw_extra": raw_extra,
                            "source_csv": source["source"],
                            "source_sha256": source["sha256"],
                        }

                        candidate["canonical_exact"] = (
                            full_missing == 0
                            and full_extra == 0
                        )

                        candidate["numeric_exact"] = (
                            numeric_missing == 0
                            and numeric_extra == 0
                        )

                        candidate["staged_exact"] = (
                            candidate["canonical_exact"]
                            and candidate["numeric_exact"]
                            and len(target_rows) == total
                            and len(records) == total
                            and categories["GM"] == gm
                            and categories["KKR"] == kkr
                            and malformed == 0
                            and candidate["unrelated_rows"] == 0
                            and candidate["duplicate_full_keys"] == 0
                            and candidate["duplicate_logical_keys"] == 0
                            and status == "staged"
                            and imported["published_at"] is None
                        )

                        if not candidate["staged_exact"]:

                            candidate["missing_examples"] = list(
                                (
                                    source["full"]
                                    - full_counter
                                ).elements()
                            )[:5]

                            candidate["extra_examples"] = list(
                                (
                                    full_counter
                                    - source["full"]
                                ).elements()
                            )[:5]

                        candidates[key].append(candidate)

                        print(
                            f"{label(key)} | "
                            f"IMPORT={import_id} | "
                            f"ROWS={len(target_rows)} | "
                            f"FULL_MISSING={full_missing} | "
                            f"FULL_EXTRA={full_extra} | "
                            f"EXACT={candidate['staged_exact']}"
                        )

                print("NON_TARGET_IMPORTS_IGNORED:", ignored)

                summary["non_target_imports_ignored"] = ignored

            finally:

                transaction.rollback()

            summary["transaction_rollback"] = "PASS"

            print("\nTRANSACTION: READ_ONLY_ROLLBACK")

    finally:

        engine.dispose()


    # ==================================================
    # CONSOLIDATED RECONCILIATION GATE
    # ==================================================

    results = []
    verified_records = 0
    verified_gm = 0
    verified_kkr = 0
    verified_import_ids = set()
    verified_datasets = 0

    print("\n========== FINAL DATASET RECONCILIATION ==========")

    for key in sorted(EXPECTED):

        found = candidates.get(key, [])

        exact = [
            item for item in found
            if item["staged_exact"]
        ]

        passed = (
            len(found) == 1
            and len(exact) == 1
        )

        if passed:

            item = exact[0]

            verified_datasets += 1
            verified_records += item["target_rows"]
            verified_gm += item["target_gm"]
            verified_kkr += item["target_kkr"]

            verified_import_ids.add(
                item["import_id"]
            )

        else:

            findings.append({
                "dataset": label(key),
                "issue":
                    "MISSING_DUPLICATE_OR_NONEXACT_IMPORT",
                "candidate_imports": len(found),
                "exact_imports": len(exact),
            })

        result = {
            "dataset": label(key),
            "expected_records": EXPECTED[key][0],
            "candidate_imports": len(found),
            "exact_imports": len(exact),
            "status": "PASS" if passed
                else "NEEDS_REVIEW",
            "candidates": found,
        }

        results.append(result)

        print(
            f"{label(key)} | "
            f"EXPECTED={EXPECTED[key][0]} | "
            f"CANDIDATES={len(found)} | "
            f"EXACT={len(exact)} | "
            f"STATUS={result['status']}"
        )

    if summary["admission_cutoffs_total"] != 0:

        findings.append({
            "issue": "UNEXPECTED_PUBLISHED_CUTOFFS"
        })

    if len(verified_import_ids) != verified_datasets:

        findings.append({
            "issue": "IMPORT_ID_REUSED_ACROSS_DATASETS"
        })

    passed = (
        verified_datasets == 12
        and verified_records == 7437
        and verified_gm == 6166
        and verified_kkr == 1271
        and len(verified_import_ids) == 12
        and not findings
        and summary["transaction_rollback"] == "PASS"
        and summary["admission_cutoffs_total"] == 0
    )

    summary.update({
        "verified_datasets": verified_datasets,
        "verified_records": verified_records,
        "verified_gm": verified_gm,
        "verified_kkr": verified_kkr,
        "unique_verified_imports":
            len(verified_import_ids),
        "dataset_results": results,
        "findings": findings,
        "database_equivalence":
            "PASS" if passed
            else "NEEDS_REVIEW",
        "authoritative_source_approval": "PENDING",
        "cross_year_identity_harmonization": "PENDING",
        "created_at_utc":
            datetime.now(timezone.utc).isoformat(),
    })

    print("\n========== CONSOLIDATED DATABASE SUMMARY ==========")

    print("EXPECTED_DATASETS: 12")
    print("VERIFIED_DATASETS:", verified_datasets)

    print("EXPECTED_RECORDS: 7437")
    print("VERIFIED_RECORDS:", verified_records)

    print("VERIFIED_GM:", verified_gm)
    print("VERIFIED_KKR:", verified_kkr)

    print(
        "UNIQUE_VERIFIED_IMPORTS:",
        len(verified_import_ids)
    )

    print("AUDIT_FINDINGS:", len(findings))

    for finding in findings:
        print("FINDING:", finding)

    print(
        "DATABASE_EQUIVALENCE:",
        summary["database_equivalence"]
    )

    print("TRANSACTION_READ_ONLY: on")
    print("TRANSACTION_ROLLBACK: PASS")

    print(
        "ADMISSION_CUTOFFS_TOTAL:",
        summary["admission_cutoffs_total"]
    )

    print("DATABASE_WRITES: NONE")
    print("PUBLICATION: NONE")
    print("AUTHORITATIVE_SOURCE_APPROVAL: PENDING")
    print("FINAL_VERDICT: NEEDS_REVIEW")

    print(
        "JSON_EVIDENCE=" +
        json.dumps(
            summary,
            ensure_ascii=True,
            default=str
        )
    )

    return 0 if passed else 2


if __name__ == "__main__":

    if "AUDIT_BUNDLE" in globals():

        sys.exit(
            audit(AUDIT_BUNDLE)
        )

    elif len(sys.argv) == 3 and sys.argv[1] == "--prepare":

        prepare(
            Path(sys.argv[2]).resolve()
        )

    else:

        raise RuntimeError(
            "Invalid execution mode"
        )