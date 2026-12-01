import csv
import io
import json
import re
import hashlib

from collections import Counter
from pathlib import Path, PureWindowsPath
from urllib.parse import urlparse

from fastapi import HTTPException
from app.features.admissions.routes import _parse_csv_xlsx

DATA = Path("/work/data")
VERIFY = DATA / "verification"
OUT = Path("/evidence")

MAX_UPLOAD = 5 * 1024 * 1024

KCET = VERIFY / (
    "kcet-numeric-final-v1-20261126-190457-752199"
)

KCET_SOURCES = VERIFY / (
    "kcet-physical-v3-20261126-185333-984191"
) / "source-manifest.json"

COMEDK = VERIFY / (
    "comedk-consolidated-evidence-audit-v1-"
    "20261126-173322-941926.json"
)

COMEDK_DB = VERIFY / (
    "comedk-consolidated-supabase-v1-"
    "20261126-230533-362646.json"
)

EXTRACT_2026 = VERIFY / (
    "admission-2026-extraction-v1-20261126-192223-753088"
)

API_2026 = VERIFY / (
    "admission-2026-api-v1-20261127-205213-879762"
) / "integration-manifest.json"

FORECAST = VERIFY / (
    "admission-2026-forecast-evaluation-v1-"
    "20261127-205657-159533"
) / "summary.json"


def load(path):
    return json.loads(
        path.read_text(encoding="utf-8-sig")
    )


def sha(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


def save(name, payload):
    path = OUT / name

    with path.open("x", encoding="utf-8") as handle:
        json.dump(
            payload,
            handle,
            ensure_ascii=True,
            indent=2
        )


def data_path(value):

    parts = PureWindowsPath(str(value)).parts

    indices = [
        i for i, part in enumerate(parts)
        if part.casefold() == "data"
    ]

    assert len(indices) == 1, value

    path = DATA.joinpath(
        *parts[indices[0] + 1:]
    ).resolve()

    assert path.is_relative_to(DATA.resolve())

    return path


def relative(path):
    return "data/" + path.relative_to(DATA).as_posix()


def official_url(value, exam):

    if not isinstance(value, str):
        return None

    try:

        parsed = urlparse(value)
        host = (parsed.hostname or "").lower()

        if (
            parsed.scheme != "https"
            or parsed.username
            or parsed.password
            or parsed.port
        ):
            return None

        if exam == "COMEDK":

            if not (
                host == "comedk.org"
                or host.endswith(".comedk.org")
            ):
                return None

        elif host not in {
            "cetonline.karnataka.gov.in",
            "kea.kar.nic.in"
        }:
            return None

        return value

    except ValueError:
        return None


def unique(values):
    return sorted(set(v for v in values if v))


# Confirm previous execution evidence.

api = load(API_2026)
forecast = load(FORECAST)
db_evidence = load(COMEDK_DB)

assert api["runtime_validation"] == "PASS"
assert api["records"] == 48125
assert api["production_approved"] is False

assert forecast["verdict"] == (
    "OFFLINE_EVALUATION_COMPLETE"
)

assert forecast["production_forecast_approval"] is False

assert db_evidence["database_equivalence"] == "PASS"
assert db_evidence["verified_records"] == 7437

jobs = []

# ------------------------------------------
# 1. Historical COMEDK inventory
# ------------------------------------------

print("\n========== COMEDK SOURCE INVENTORY ==========")

db_by_dataset = {
    item["dataset"]: item
    for item in db_evidence["dataset_results"]
}

inventory = load(COMEDK)

for dataset in inventory["dataset_summaries"]:

    eligible = [
        item for item in dataset["csv_candidates"]
        if item["inventory_eligible"]
        and item["checksum_linked_evidence"]
    ]

    assert eligible

    assert len({
        item["sha256"] for item in eligible
    }) == 1

    selected = sorted(
        eligible, key=lambda item: item["path"]
    )[0]

    csv_hash = selected["sha256"]

    year = int(dataset["year"])
    round_no = int(dataset["round"])

    linked_paths = {
        item["path"]
        for item in selected["checksum_linked_evidence"]
    }

    pdf_hashes = []
    urls = []
    evidence = []

    for report in dataset["json_evidence"]:

        if report["path"] not in linked_paths:
            continue

        path = data_path(report["path"])

        assert sha(path) == report["sha256"]

        evidence.append(relative(path))

        hashes = report.get(
            "reported_source_hashes", {}
        )

        for key, value in hashes.items():

            if "pdf" in key.lower() and re.fullmatch(
                r"[a-fA-F0-9]{64}", str(value)
            ):

                pdf_hashes.append(value.lower())

        document = load(path)

        for field in (
            "official_url",
            "source_url",
            "official_pdf_url",
            "pdf_url"
        ):

            url = official_url(
                document.get(field), "COMEDK"
            )

            if url:
                urls.append(url)

    old_db = db_by_dataset[dataset["dataset"]]

    staged = [
        item for item in old_db["candidates"]
        if item.get("staged_exact")
        and item.get("source_sha256") == csv_hash
    ]

    jobs.append({
        "slot": f"COMEDK-{year}-R{round_no}",
        "exam": "COMEDK",
        "year": year,
        "round": round_no,
        "quota": "GENERAL",
        "csv_path": data_path(selected["path"]),
        "csv_sha256": csv_hash,
        "expected_records": selected["records"],
        "pdf_sha256_candidates": unique(pdf_hashes),
        "pdf_path": None,
        "official_url_candidates": unique(urls),
        "document_stage": "HISTORICAL_REVIEW_REQUIRED",
        "publication_date": None,
        "evidence": evidence,
        "prior_staged_import_ids": [
            item["import_id"] for item in staged
        ],
        "identity_status": "SEMANTIC_APPROVAL_REQUIRED",
        "prior_database_audit": "RECORDED_SNAPSHOT_ONLY"
    })

assert len(jobs) == 12

# ------------------------------------------
# 2. Historical KCET inventory
# ------------------------------------------

print("\n========== KCET SOURCE INVENTORY ==========")

kcet_manifest = load(
    KCET / "candidate-manifest.json"
)

kcet_sources = load(KCET_SOURCES)

assert len(kcet_manifest) == 24

for slot, item in sorted(kcet_manifest.items()):

    match = re.fullmatch(
        r"(20\d{2})-R([1-3])-(GENERAL|HK)",
        slot
    )

    assert match

    year, round_no, quota = match.groups()

    source = kcet_sources[slot]

    assert source["sha256"] == item["source_sha256"]
    assert item["approved"] is False

    urls = unique([
        official_url(source.get(field), "KCET")
        for field in (
            "official_url",
            "source_url",
            "final_url",
            "requested_url",
            "url"
        )
    ])

    jobs.append({
        "slot": "KCET-" + slot,
        "exam": "KCET",
        "year": int(year),
        "round": int(round_no),
        "quota": quota,
        "csv_path": data_path(item["csv"]),
        "csv_sha256": item["sha256"],
        "expected_records": item["records"],
        "pdf_sha256_candidates": [
            item["source_sha256"]
        ],
        "pdf_path": data_path(source["path"]),
        "official_url_candidates": urls,
        "document_stage": "HISTORICAL_REVIEW_REQUIRED",
        "publication_date": None,
        "evidence": [
            relative(KCET / "candidate-manifest.json"),
            relative(KCET / "summary.json"),
            relative(KCET_SOURCES)
        ],
        "prior_staged_import_ids": [],
        "identity_status": (
            "PROGRAMME_IDENTITY_APPROVAL_REQUIRED"
        ),
        "prior_database_audit": "NOT_ESTABLISHED"
    })

assert len(jobs) == 36

# ------------------------------------------
# 3. Existing 2026 candidate inventory
# ------------------------------------------

print("\n========== 2026 SOURCE INVENTORY ==========")

sources_2026 = load(
    EXTRACT_2026 / "source-manifest.json"
)

for slot, item in sorted(api["datasets"].items()):

    source = sources_2026[slot]

    assert source["publication_approved"] is False
    assert item["production_approved"] is False
    assert source["sha256"] == item["source_sha256"]

    jobs.append({
        "slot": slot,
        "exam": item["exam"],
        "year": 2026,
        "round": item["round"],
        "quota": item["quota"],
        "csv_path": EXTRACT_2026 / (slot + ".csv"),
        "csv_sha256": item["csv_sha256"],
        "expected_records": item["records"],
        "pdf_sha256_candidates": [
            item["source_sha256"]
        ],
        "pdf_path": data_path(source["path"]),
        "official_url_candidates": unique([
            official_url(
                source["final_url"], item["exam"]
            )
        ]),
        "document_stage": item["document_stage"],
        "publication_date": None,
        "evidence": [
            relative(API_2026),
            relative(
                EXTRACT_2026 / "source-manifest.json"
            )
        ],
        "prior_staged_import_ids": [],
        "identity_status": (
            "PROGRAMME_IDENTITY_APPROVAL_REQUIRED"
        ),
        "prior_database_audit": "NOT_ESTABLISHED"
    })

assert len(jobs) == 44

assert len({
    job["slot"] for job in jobs
}) == 44

# ------------------------------------------
# 4. Locate existing historical PDF evidence
# ------------------------------------------

required_hashes = {
    digest
    for job in jobs
    if job["pdf_path"] is None
    for digest in job["pdf_sha256_candidates"]
}

pdf_index = {}

for path in (DATA / "pdfs").rglob("*.pdf"):

    digest = sha(path)

    if digest in required_hashes:

        pdf_index.setdefault(
            digest, []
        ).append(relative(path))

# No PDF extraction is performed.

# ------------------------------------------
# 5. Dry-run actual production importer
# ------------------------------------------

print("\n========== PRODUCTION PARSER DRY RUN ==========")

results = []
totals = Counter()
blocker_counts = Counter()

for job in jobs:

    path = job["csv_path"]

    raw = path.read_bytes()

    assert hashlib.sha256(raw).hexdigest() == (
        job["csv_sha256"]
    )

    rows = list(csv.DictReader(
        io.StringIO(raw.decode("utf-8-sig"))
    ))

    assert len(rows) == job["expected_records"]

    missing_codes = sum(
        not str(row.get("branch_code") or "").strip()
        for row in rows
    )

    raw_round_labels = unique([
        row["round"] for row in rows
    ])

    categories = Counter(
        row["category"] for row in rows
    )

    scopes = Counter(
        row.get("scope") or "NOT_CLASSIFIED"
        for row in rows
    )

    for row in rows:

        assert row["exam"].strip().upper() == job["exam"]
        assert int(row["year"]) == job["year"]

        rnd = re.fullmatch(
            r"(?:Round\s+)?([1-4])",
            row["round"].strip(),
            re.I
        )

        assert rnd
        assert int(rnd.group(1)) == job["round"]

        if row.get("quota"):

            assert row["quota"] == job["quota"]

    parsed_rows = 0
    parser_errors = []

    try:

        clean, errors = _parse_csv_xlsx(
            path.name, raw
        )

        parsed_rows = len(clean)
        parser_errors = list(errors)

    except HTTPException as exc:

        parser_errors = [
            str(exc.detail)
        ]

    parser_pass = (
        parsed_rows == len(rows)
        and not parser_errors
    )

    blockers = [
        "EXPLICIT_SOURCE_APPROVAL_REQUIRED"
    ]

    if not parser_pass:
        blockers.append("CURRENT_IMPORT_PARSER_INCOMPATIBLE")

    if len(raw) > MAX_UPLOAD:
        blockers.append("CURRENT_UPLOAD_SIZE_LIMIT_EXCEEDED")

    if missing_codes:
        blockers.append("PROGRAMME_CODE_REQUIRED_BY_CURRENT_SCHEMA")

    if any(
        label != str(job["round"])
        for label in raw_round_labels
    ):
        blockers.append("ROUND_LABEL_CANONICALIZATION_REQUIRED")

    if job["identity_status"] != "APPROVED":
        blockers.append(job["identity_status"])

    if len(job["official_url_candidates"]) != 1:
        blockers.append("OFFICIAL_SOURCE_URL_REVIEW_REQUIRED")

    if not job["publication_date"]:
        blockers.append("PUBLICATION_DATE_REVIEW_REQUIRED")

    if scopes.get("NON_ENGINEERING_REVIEW"):
        blockers.append("NON_ENGINEERING_SCOPE_REVIEW_REQUIRED")

    if job["document_stage"] in {
        "PROVISIONAL",
        "ALLOTMENT_FINALITY_REVIEW"
    }:
        blockers.append("SOURCE_FINALITY_UNCONFIRMED")

    if job["exam"] == "KCET" and job["year"] < 2026:
        blockers.append("INDEPENDENT_EXTRACTION_COMPLETENESS_REVIEW")

    pdf_matches = []

    if job["pdf_path"] is not None:

        path_pdf = job["pdf_path"]

        digest = sha(path_pdf)

        assert digest in job["pdf_sha256_candidates"]

        pdf_matches = [relative(path_pdf)]

    else:

        for digest in job["pdf_sha256_candidates"]:

            pdf_matches.extend(
                pdf_index.get(digest, [])
            )

    pdf_matches = unique(pdf_matches)

    if not pdf_matches:
        blockers.append("LOCAL_PDF_LINK_NOT_ESTABLISHED")

    if len(job["pdf_sha256_candidates"]) != 1:
        blockers.append("PDF_IDENTITY_REVIEW_REQUIRED")

    if job["prior_staged_import_ids"]:

        blockers.append(
            "EXISTING_STAGED_IMPORT_RECONCILIATION_REQUIRED"
        )

    result = {
        **{
            key: value
            for key, value in job.items()
            if key not in {"csv_path", "pdf_path"}
        },
        "csv_path": relative(path),
        "csv_bytes": len(raw),
        "pdf_paths": pdf_matches,
        "raw_round_labels": raw_round_labels,
        "category_counts": dict(categories),
        "scope_counts": dict(scopes),
        "missing_branch_code_records": missing_codes,
        "parser_accepted_records": parsed_rows,
        "parser_rejected_records": (
            len(rows) - parsed_rows
        ),
        "parser_error_examples": parser_errors[:5],
        "parser_error_count_returned": len(parser_errors),
        "parser_compatible": parser_pass,
        "current_upload_size_compatible": (
            len(raw) <= MAX_UPLOAD
        ),
        "blockers": unique(blockers),
        "source_approved": False,
        "production_approved": False,
        "reviewer": None,
        "reviewed_at": None,
        "publication_authorized": False,
        "forecast_approved": False
    }

    results.append(result)

    totals["records"] += len(rows)
    totals["datasets"] += 1
    totals[job["exam"]] += len(rows)
    totals["missing_codes"] += missing_codes
    totals["parser_accepted_records"] += parsed_rows
    totals["parser_compatible_datasets"] += int(parser_pass)

    totals["parser_incompatible_datasets"] += int(
        not parser_pass
    )

    totals["upload_size_blocked_datasets"] += int(
        len(raw) > MAX_UPLOAD
    )

    for blocker in result["blockers"]:

        blocker_counts[blocker] += 1

    print(
        "SOURCE:", job["slot"],
        "| RECORDS:", len(rows),
        "| PARSER_ACCEPTED:", parsed_rows,
        "| MISSING_CODES:", missing_codes,
        "| IMPORTER:", "PASS" if parser_pass else "BLOCKED",
        "| APPROVED: NO",
        flush=True
    )

    if parser_errors:

        print(
            "  PARSER_EXAMPLE:",
            parser_errors[0],
            flush=True
        )

assert totals["records"] == 261778
assert totals["KCET"] == 252054
assert totals["COMEDK"] == 9724
assert totals["datasets"] == 44

# ------------------------------------------
# 6. Save approval preparation artifacts
# ------------------------------------------

missing_sources = [
    "KCET-2026-R3-GENERAL",
    "KCET-2026-R3-HK"
]

manifest = {
    "version": "production-source-review-v1",
    "datasets": results,
    "missing_sources": missing_sources,
    "candidate_records": totals["records"],
    "approved_records": 0,
    "publication_authorized": False,
    "production_forecast_approved": False,
    "warning": (
        "Parser compatibility is not source approval. "
        "Do not upload or publish this manifest."
    )
}

save(
    "source-review-manifest.json",
    manifest
)

with (
    OUT / "source-review-queue.csv"
).open("x", encoding="utf-8-sig", newline="") as handle:

    fields = [
        "slot",
        "exam",
        "year",
        "round",
        "quota",
        "expected_records",
        "missing_branch_code_records",
        "parser_accepted_records",
        "parser_compatible",
        "document_stage",
        "csv_sha256",
        "source_approved",
        "publication_authorized",
        "blockers"
    ]

    writer = csv.DictWriter(
        handle, fieldnames=fields
    )

    writer.writeheader()

    for result in results:

        row = {
            key: result[key]
            for key in fields
        }

        row["blockers"] = "; ".join(
            result["blockers"]
        )

        writer.writerow(row)

save(
    "publication-policy.json",
    {
        "version": 1,
        "default": "DENY",
        "approved_source_slots": [],
        "approved_csv_hashes": [],
        "approved_pdf_hashes": [],
        "required_before_publication": [
            "EXPLICIT_USER_AUTHORIZATION",
            "VERIFIED_OFFICIAL_SOURCE_URL",
            "VERIFIED_DOCUMENT_SHA256",
            "VERIFIED_PUBLICATION_DATE",
            "SOURCE_FINALITY_REVIEW",
            "ENGINEERING_SCOPE_REVIEW",
            "PROGRAMME_IDENTITY_REVIEW",
            "CATEGORY_AND_QUOTA_VALIDATION",
            "CANONICAL_COUNSELLING_ROUND",
            "EXACT_NUMERIC_PERSISTENCE",
            "SEPARATE_ADMIN_ATTESTATION",
            "TESTED_DATABASE_TRANSACTION"
        ],
        "block_provisional_sources": True,
        "block_missing_sources": True,
        "allow_generated_official_course_codes": False,
        "allow_unapproved_forecasts": False,
        "allow_category_fallback": False,
        "allow_quota_fallback": False,
        "allow_round_fallback": False,
        "enforcement_status": "DESIGN_ONLY_NOT_YET_INTEGRATED"
    }
)

# Reconfirm CSVs unchanged.

assert all(
    sha(job["csv_path"]) == job["csv_sha256"]
    for job in jobs
)

summary = {
    **dict(totals),
    "missing_sources": missing_sources,
    "blocker_dataset_counts": dict(blocker_counts),
    "source_review_manifest_sha256": sha(
        OUT / "source-review-manifest.json"
    ),
    "approved_datasets": 0,
    "approved_records": 0,
    "original_candidate_files_unchanged": True,
    "pdf_extraction_repeated": False,
    "database_connection": "NONE",
    "database_writes": 0,
    "publication": "NONE",
    "production_forecast_approval": False,
    "verdict": "SOURCE_PREPARATION_COMPLETE"
}

save("source-preparation-summary.json", summary)

print("\n========== SOURCE PREPARATION SUMMARY ==========")

for key, value in summary.items():

    print(
        key.upper() + ":",
        json.dumps(value)
    )

print("SOURCE_PREPARATION_EXECUTION: PASS")
