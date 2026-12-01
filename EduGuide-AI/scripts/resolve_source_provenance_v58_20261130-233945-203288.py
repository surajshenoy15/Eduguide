import sys
import csv
import re
import json
import hashlib

from pathlib import Path
from collections import Counter, defaultdict
from decimal import Decimal
from datetime import datetime, timezone

root, out = map(Path, sys.argv[1:3])
root = root.resolve()

v = root / "data/verification"

manifest = (
    v / "production-source-preparation-v1-20261127-210704-008780"
    / "source-review-manifest.json"
)

def sha(path):

    digest = hashlib.sha256()

    with path.open("rb") as stream:

        for block in iter(
            lambda: stream.read(1024 * 1024),
            b""
        ):
            digest.update(block)

    return digest.hexdigest()

def local(relative):

    path = (root / relative).resolve()

    assert path.is_relative_to(root), relative
    assert path.is_file(), relative

    return path

def load(path):

    return json.loads(
        path.read_text(encoding="utf-8-sig")
    )

def csv_rows(path):

    with path.open(
        encoding="utf-8-sig",
        newline=""
    ) as stream:

        return list(csv.DictReader(stream))

def relative(path):

    return path.relative_to(root).as_posix()

original_hash = sha(manifest)

data = load(manifest)

datasets = {
    d["slot"]: d for d in data["datasets"]
}

assert len(datasets) == 44

assert sum(
    d["expected_records"]
    for d in datasets.values()
) == 261778

assert all(
    not d["production_approved"]
    for d in datasets.values()
)

# ==========================================
# 1. Locate every matching PDF snapshot
# ==========================================

pdf_index = defaultdict(list)

for path in (root / "data").rglob("*"):

    if (
        not path.is_file()
        or path.suffix.lower() != ".pdf"
    ):
        continue

    path = path.resolve()

    assert path.is_relative_to(root)

    pdf_index[sha(path)].append(
        relative(path)
    )

print(
    "PDF_FILES_INDEXED:",
    sum(map(len, pdf_index.values()))
)

# Preserve recorded provenance.
# These dates and URLs are from earlier
# verification reports, not a new remote fetch.

recovered = {

    "COMEDK-2023-R1": {
        "date": "2023-07-18",
        "url": (
            "https://www.comedk.org/uploads/"
            "engineering-round1-cutoff-ranks-18-7-23.pdf"
        ),
        "report": (
            "comedk-2023-r1-provenance-proposal-"
            "20261124-171927.json"
        )
    },

    "COMEDK-2024-R1": {
        "date": "2024-07-12",
        "url": (
            "https://www.comedk.org/uploads/"
            "Round1_Cutoff_Ranks_after_Engineering_"
            "Allotment_Notified_on_12_07_2024.pdf"
        ),
        "report": (
            "comedk-2024-r1-final-review-summary-"
            "20261124-232935-346914.json"
        )
    },

    "COMEDK-2024-R2": {
        "date": "2024-08-07",
        "url": (
            "https://www.comedk.org/uploads/"
            "Engineering-Cut-off-Ranks-after-Round2-"
            "Phase2-Allotment-Notified-on-07.08.2024.pdf"
        ),
        "report": (
            "comedk-2024-r2-provenance-proposal-"
            "20261125-162544-773377.json"
        )
    }
}

source_overlay = {}
csv_verified = 0
pdf_verified = 0

for slot, d in sorted(datasets.items()):

    path = local(d["csv_path"])

    assert sha(path) == d["csv_sha256"], slot

    csv_verified += 1

    matching = []

    for digest in d["pdf_sha256_candidates"]:

        for pdf in sorted(pdf_index.get(digest, [])):

            matching.append({
                "path": pdf,
                "sha256": digest
            })

    if matching:
        pdf_verified += 1

    row = {
        "slot": slot,
        "exam": d["exam"],
        "year": d["year"],
        "round": d["round"],
        "quota": d["quota"],

        "records": d["expected_records"],

        "csv_path": d["csv_path"],
        "csv_sha256": d["csv_sha256"],

        "matched_pdf_snapshots": matching,

        "recorded_official_urls":
            d["official_url_candidates"],

        "recorded_publication_date":
            d["publication_date"],

        "document_stage": d["document_stage"],

        "remote_source_reverified": False,

        "source_approved": False,
        "production_approved": False,
        "publication_authorized": False,

        "original_blockers": d["blockers"]
    }

    if slot in recovered:

        evidence = recovered[slot]

        report_path = v / evidence["report"]
        report = load(report_path)

        if slot == "COMEDK-2023-R1":

            provenance = report["verified_provenance"]

            report_hash = provenance["document_sha256"]

            assert (
                provenance["official_url"]
                == evidence["url"]
            )

            assert (
                provenance["publication_date"]
                == evidence["date"]
            )

        else:

            report_hash = report["official_pdf_sha256"]

            assert (
                report["csv_sha256"]
                == d["csv_sha256"]
            )

            if slot == "COMEDK-2024-R1":

                assert (
                    report["official_url"]
                    == evidence["url"]
                )

                assert (
                    report["publication_date"]
                    == evidence["date"]
                )

            else:

                assert (
                    report["official_notified_date"]
                    == evidence["date"]
                )

                assert (
                    evidence["url"]
                    in d["official_url_candidates"]
                )

        assert report_hash in d[
            "pdf_sha256_candidates"
        ]

        assert any(
            item["sha256"] == report_hash
            for item in matching
        )

        assert report["publication_authorized"] is False

        row["recorded_official_urls"] = [
            evidence["url"]
        ]

        row["recorded_publication_date"] = evidence["date"]

        row["provenance_report"] = relative(
            report_path
        )

        row["provenance_report_sha256"] = sha(
            report_path
        )

        row["local_pdf_link_recovered"] = True

        print(
            "PROVENANCE_RECOVERED:",
            slot,
            "| RECORDS:",
            d["expected_records"]
        )

    source_overlay[slot] = row

print("CSV_DATASETS_VERIFIED:", csv_verified)
print("PDF_DATASETS_MATCHED:", pdf_verified)

assert csv_verified == 44
assert pdf_verified == 44

# ==========================================
# 2. Recover official COMEDK course codes
# ==========================================

evidence_config = {

    "COMEDK-2023-R1": (
        "comedk-2023-r1-column-summary-v2-"
        "20261124-155914-767131.json",

        "record_evidence_report"
    ),

    "COMEDK-2024-R1": (
        "comedk-2024-r1-column-summary-v3-"
        "20261124-175226-744067.json",

        "geometry_evidence"
    ),

    "COMEDK-2024-R2": (
        "comedk-2024-r2-column-summary-v1-"
        "20261125-162036-854776.json",

        "geometry_evidence"
    ),

    "COMEDK-2024-R3": (
        "comedk-2024-r3-verification-summary-v2-"
        "20261125-174648-047350.json",

        "column_evidence"
    ),

    "COMEDK-2025-R1": (
        "comedk-2025-r1-verification-summary-v1-"
        "20261125-175645-552560.json",

        "column_evidence"
    ),

    "COMEDK-2025-R2": (
        "comedk-2025-r2-verification-summary-v1-"
        "20261125-180521-189463.json",

        "column_evidence"
    ),

    "COMEDK-2025-R3": (
        "comedk-2025-r3-verification-summary-v1-"
        "20261125-181021-329416.json",

        "column_evidence"
    )
}

def row_key(row, branch_field):

    rank = Decimal(row["closing_rank"])

    assert rank.is_finite()
    assert rank > 0

    return (
        row["college_code"],
        row["category"],
        rank,
        row[branch_field]
    )

official_rows = []
programme_codes = defaultdict(set)
per_dataset = {}

for slot, config in evidence_config.items():

    d = datasets[slot]

    report_name, evidence_field = config

    report_path = v / report_name

    report = load(report_path)

    csv_hash = (
        report.get("csv_sha256")
        or report.get("historical_csv_sha256")
    )

    assert csv_hash == d["csv_sha256"]

    pdf_hash = report["official_pdf_sha256"]

    assert pdf_hash in d["pdf_sha256_candidates"]
    assert pdf_hash in pdf_index

    assert report["geometry_reconciliation"] == "PASS"

    # Convert the previous Windows absolute path
    # into a current project-relative evidence path.

    evidence_name = re.split(
        r"[/\\]",
        report[evidence_field]
    )[-1]

    evidence_path = local(
        "data/verification/" + evidence_name
    )

    historical = csv_rows(
        local(d["csv_path"])
    )

    geometry = csv_rows(evidence_path)

    assert (
        len(historical)
        == len(geometry)
        == d["expected_records"]
    )

    historical_keys = Counter(
        row_key(row, "branch_code")
        for row in historical
    )

    geometry_keys = Counter(
        row_key(row, "internal_branch_code")
        for row in geometry
    )

    assert historical_keys == geometry_keys, slot

    assert all(
        count == 1
        for count in historical_keys.values()
    ), slot

    evidence_index = {}

    for row in geometry:

        if "geometry_check" in row:

            assert row["geometry_check"] == "PASS"

        else:

            assert row["ambiguous"].casefold() == "false"

        key = row_key(
            row, "internal_branch_code"
        )

        evidence_index[key] = row

    evidence_hash = sha(evidence_path)
    report_hash = sha(report_path)

    for ordinal, row in enumerate(
        historical, start=1
    ):

        assert row["exam"] == "COMEDK"
        assert int(row["year"]) == d["year"]

        evidence = evidence_index[
            row_key(row, "branch_code")
        ]

        official_code = (
            evidence.get("official_course_code")
            or evidence.get("pdf_course_code")
        )

        assert re.fullmatch(
            r"[A-Z0-9]+",
            official_code
        ), official_code

        page = int(
            evidence.get("page")
            or evidence.get("pdf_page")
        )

        assert page > 0

        if "internal_branch_name" in evidence:

            assert (
                evidence["internal_branch_name"]
                == row["branch"]
            )

        # Preserve source-specific programme identity.
        # Do not globally replace historical codes.

        identity = (
            d["year"],
            row["college_code"],
            row["college"],
            row["branch_code"],
            row["branch"]
        )

        programme_codes[identity].add(
            official_code
        )

        official_rows.append({

            "slot": slot,
            "exam": "COMEDK",
            "year": d["year"],
            "round": d["round"],
            "quota": d["quota"],

            "college_code": row["college_code"],
            "college": row["college"],

            "historical_branch_code":
                row["branch_code"],

            "historical_branch_name":
                row["branch"],

            "official_source_course_code":
                official_code,

            "category": row["category"],

            # Exact source value, never rounded.
            "closing_rank": row["closing_rank"],

            "csv_data_row_ordinal": ordinal,
            "csv_sha256": d["csv_sha256"],

            "pdf_page": page,
            "pdf_sha256": pdf_hash,

            "geometry_evidence_path":
                relative(evidence_path),

            "geometry_evidence_sha256":
                evidence_hash,

            "verification_report_sha256":
                report_hash,

            "cross_year_equivalence_approved": False,
            "production_approved": False
        })

    per_dataset[slot] = len(historical)

    print(
        "OFFICIAL_COURSE_CODES_RECOVERED:",
        slot,
        "| RECORDS:",
        len(historical)
    )

assert len(official_rows) == 4991

# ==========================================
# 3. Build programme-code review registry
# ==========================================

identity_candidates = []
identity_conflicts = []

for identity, codes in sorted(
    programme_codes.items()
):

    year, college_code, college, old_code, branch = identity

    row = {
        "exam": "COMEDK",
        "year": year,
        "college_code": college_code,
        "college": college,
        "historical_branch_code": old_code,
        "historical_branch_name": branch,
        "observed_official_codes": sorted(codes),
        "production_approved": False,
        "cross_year_equivalence_approved": False
    }

    if len(codes) == 1:

        identity_candidates.append(row)

    else:

        identity_conflicts.append(row)

# Preserve college-specific semantic exceptions.
# REVA AM -> RA is not a global code mapping.

semantic_path = v / (
    "comedk-2023-r1-semantic-resolution-"
    "20261124-160748-874299.json"
)

semantic = load(semantic_path)

exceptions = {

    "ci_resolution": semantic["ci_resolution"],

    "e164_reva_resolution":
        semantic["e164_reva_resolution"],

    "source_report": relative(semantic_path),

    "source_report_sha256": sha(semantic_path),

    "automatically_applied": False
}

assert exceptions[
    "e164_reva_resolution"
]["global_am_to_ra_mapping"] is False

# ==========================================
# 4. Save supplemental registry
# ==========================================

def save(name, payload):

    (out / name).write_text(
        json.dumps(
            payload,
            indent=2,
            ensure_ascii=False,
            allow_nan=False
        ),
        encoding="utf-8"
    )

save(
    "resolved-source-overlay.json",
    {
        "version": "source-provenance-v58",
        "original_manifest_sha256": original_hash,
        "datasets": list(source_overlay.values()),
        "production_approved": False
    }
)

with (
    out / "official-course-records.jsonl"
).open("w", encoding="utf-8") as stream:

    for row in official_rows:

        stream.write(
            json.dumps(
                row,
                ensure_ascii=False
            ) + "\n"
        )

save(
    "programme-code-candidates.json",
    identity_candidates
)

save(
    "programme-code-conflicts.json",
    identity_conflicts
)

save(
    "semantic-exceptions.json",
    exceptions
)

# Confirm the original manifest was not modified.

assert sha(manifest) == original_hash

summary = {

    "version": "source-provenance-v58",

    "created_at": datetime.now(
        timezone.utc
    ).isoformat(),

    "historical_datasets": len(datasets),

    "csv_datasets_verified": csv_verified,

    "pdf_datasets_matched": pdf_verified,

    "recovered_pdf_links": len(recovered),

    "recovered_pdf_link_records": sum(
        datasets[slot]["expected_records"]
        for slot in recovered
    ),

    "official_course_code_records":
        len(official_rows),

    "course_code_datasets": len(per_dataset),

    "records_by_dataset": per_dataset,

    "programme_code_candidates":
        len(identity_candidates),

    "programme_code_conflicts":
        len(identity_conflicts),

    "remote_source_reverified": False,

    "official_equivalences_authorized": 0,

    "original_manifest_modified": False,

    "database_modified": False,

    "production_approved": False
}

save("summary.json", summary)

print(json.dumps(summary, indent=2))

print("EXACT_RANK_PRESERVATION: PASS")
print("OFFICIAL_CODE_ROW_RECONCILIATION: PASS")
print("ORIGINAL_MANIFEST_PRESERVED: PASS")
print("CATEGORY_FALLBACK: DISABLED")
print("ROUND_FALLBACK: DISABLED")
print("DATABASE_MODIFIED: NO")
print("PRODUCTION_APPROVED: NO")
print("SOURCE_PROVENANCE_V58: COMPLETE")
