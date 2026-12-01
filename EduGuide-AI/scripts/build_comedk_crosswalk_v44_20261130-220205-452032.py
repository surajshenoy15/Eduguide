import json
import gzip
import hashlib
import sys
import unicodedata
import runpy

from collections import defaultdict, Counter
from pathlib import Path
from statistics import median
from decimal import Decimal

root, out = map(Path, sys.argv[1:3])

verification = root / "data/verification"

identity = (
    verification
    / "production-identity-v1-20261127-211043-356694"
)

source = (
    verification
    / "production-source-preparation-v1-20261127-210704-008780"
    / "source-review-manifest.json"
)

classify_branch = runpy.run_path(
    str(
        root
        / "backend/app/features/career/branch_discovery.py"
    )
)["classify_branch"]


def normalize(value):

    return " ".join(
        unicodedata.normalize(
            "NFC", str(value or "")
        ).upper().split()
    )


# ==========================================
# 1. Load existing verified programme registry
# ==========================================

with gzip.open(
    identity / "programme-registry.json.gz",
    "rt",
    encoding="utf-8"
) as stream:

    registry = json.load(stream)["programmes"]

programmes = {
    item["identity"]["internal_programme_id"]:
        item["identity"]
    for item in registry
}

assert len(programmes) == len(registry) == 12851

names = sorted({
    item["branch"]
    for item in programmes.values()
})

assert len(names) == 494

fingerprint = hashlib.sha256(
    json.dumps(
        names,
        ensure_ascii=False,
        separators=(",", ":")
    ).encode("utf-8")
).hexdigest()

assert fingerprint == (
    "b191bc78e2b37f315ad106f0a65c4dc343"
    "c29a1863cabaaf83276210a157ec4a"
)

print("PROGRAMME_REGISTRY: PASS")


# ==========================================
# 2. Reuse existing branch normalization
# ==========================================

installed = (
    root
    / "backend/app/features/predictions"
    / "branch_aliases_v1.json"
)

audits = sorted(
    verification.glob(
        "branch-normalization-v43*/"
        "branch-normalization-audit.json"
    ),
    key=lambda p: p.stat().st_mtime,
    reverse=True
)

if installed.exists():

    catalogue = json.loads(
        installed.read_text(
            encoding="utf-8-sig"
        )
    )

    assert catalogue["inventory_sha256"] == fingerprint

    aliases = catalogue["aliases"]

    print("NORMALIZATION_CATALOGUE: INSTALLED_FILE")

else:

    if not audits:
        raise RuntimeError(
            "Branch normalization audit missing"
        )

    audit = json.loads(
        audits[0].read_text(
            encoding="utf-8-sig"
        )
    )

    aliases = {
        normalize(raw): group["canonical"]
        for group in audit["groups"]
        for raw in group["original_names"]
    }

    print(
        "NORMALIZATION_CATALOGUE: AUDIT_ONLY"
    )

    print(
        "LIVE_BRANCH_NORMALIZATION: NOT_CONFIRMED"
    )

assert len(set(aliases.values())) == 138

assert set(aliases) <= set(
    map(normalize, names)
)


# ==========================================
# 3. Load original admission evidence
# ==========================================

slots = {
    item["slot"]: item
    for item in json.loads(
        source.read_text(encoding="utf-8")
    )["datasets"]
}

assert len(slots) == 44

counts = Counter()
records = []

with gzip.open(
    identity / "candidate-programme-references.jsonl.gz",
    "rt",
    encoding="utf-8"
) as stream:

    for line in stream:

        row = json.loads(line)

        source_item = slots[row["slot"]]

        programme = programmes[
            row["internal_programme_id"]
        ]

        counts[row["slot"]] += 1

        assert (
            row["csv_sha256"]
            == source_item["csv_sha256"]
        )

        assert programme["exam"] == source_item["exam"]
        assert programme["year"] == source_item["year"]
        assert row["round"] == source_item["round"]
        assert row["quota"] == source_item["quota"]

        if programme["exam"] != "COMEDK":
            continue

        if row["scope"] == "NON_ENGINEERING_REVIEW":
            continue

        stage = source_item[
            "document_stage"
        ].upper()

        if any(
            value in stage
            for value in ("MOCK", "PROVISIONAL")
        ):
            continue

        if normalize(programme["branch"]) not in aliases:
            continue

        if not classify_branch(programme["branch"]):
            continue

        if not all(
            normalize(programme[key])
            for key in (
                "college_code",
                "college",
                "branch"
            )
        ):
            continue

        records.append((
            programme,
            row,
            Decimal(row["closing_rank"])
        ))

assert sum(counts.values()) == 261778

assert all(
    counts[key] == item["expected_records"]
    for key, item in slots.items()
)

print("HISTORICAL_RECORD_INTEGRITY: PASS")
print("TOTAL_HISTORICAL_RECORDS:", sum(counts.values()))


# ==========================================
# 4. Cross-year identity engine
# ==========================================

def strict_identity(programme):

    return tuple(
        normalize(programme.get(key))
        for key in (
            "college_code",
            "college",
            "branch",
            "source_branch_code"
        )
    )


def candidate_identity(programme):

    return (
        normalize(programme["college_code"]),
        normalize(programme["college"]),
        aliases.get(
            normalize(programme["branch"]),
            ""
        )
    )


def groups_through(target_year):

    groups = defaultdict(
        lambda: defaultdict(list)
    )

    for programme in programmes.values():

        if programme["exam"] != "COMEDK":
            continue

        if programme["year"] > target_year:
            continue

        key = candidate_identity(programme)

        if not all(key):
            continue

        groups[key][programme["year"]].append(
            programme
        )

    return groups


# ==========================================
# 5. Forecast evaluation metrics
# ==========================================

def measures(rows):

    if not rows:
        return {"n": 0}

    errors = [
        abs(estimate - actual) / actual
        for actual, estimate in rows
    ]

    return {
        "n": len(rows),

        "median_ape_pct": round(
            float(median(errors) * 100), 3
        ),

        "mean_ape_pct": round(
            float(
                sum(errors) / len(errors) * 100
            ), 3
        ),

        "optimistic_pct": round(
            100 * sum(
                estimate > actual
                for actual, estimate in rows
            ) / len(rows),
            3
        )
    }


# ==========================================
# 6. Chronological retrospective evaluation
# ==========================================

all_results = []

for year in (2025, 2026):

    groups = groups_through(year)

    # Exclude groups with multiple distinct programme
    # identities in any included admission year.

    safe = {
        key
        for key, years in groups.items()
        if all(
            len(items) == 1
            for items in years.values()
        )
    }

    baseline = defaultdict(dict)
    expanded = defaultdict(dict)

    for programme, row, rank in records:

        if programme["year"] >= year:
            continue

        if row["round"] not in (1, 2, 3):
            continue

        scope = (
            row["round"],
            row["quota"],
            row["category"]
        )

        strict_key = (
            strict_identity(programme),
            scope
        )

        candidate_key = (
            candidate_identity(programme),
            scope
        )

        assert (
            programme["year"]
            not in baseline[strict_key]
        )

        baseline[strict_key][
            programme["year"]
        ] = rank

        if candidate_identity(programme) in safe:

            assert (
                programme["year"]
                not in expanded[candidate_key]
            )

            expanded[candidate_key][
                programme["year"]
            ] = rank

    for rnd in (1, 2, 3):

        strict_results = []
        candidate_results = []

        paired_strict = []
        paired_candidate = []

        additional = []
        total = 0

        for programme, row, actual in records:

            if programme["year"] != year:
                continue

            if row["round"] != rnd:
                continue

            total += 1

            scope = (
                rnd,
                row["quota"],
                row["category"]
            )

            strict_history = baseline.get(
                (
                    strict_identity(programme),
                    scope
                ),
                {}
            )

            candidate_history = expanded.get(
                (
                    candidate_identity(programme),
                    scope
                ),
                {}
            )

            strict_estimate = (
                median(strict_history.values())
                if len(strict_history) >= 2
                else None
            )

            candidate_estimate = (
                median(candidate_history.values())
                if candidate_identity(programme) in safe
                and len(candidate_history) >= 2
                else None
            )

            if strict_estimate is not None:

                strict_results.append(
                    (actual, strict_estimate)
                )

            if candidate_estimate is not None:

                candidate_results.append(
                    (actual, candidate_estimate)
                )

            if (
                strict_estimate is not None
                and candidate_estimate is not None
            ):

                paired_strict.append(
                    (actual, strict_estimate)
                )

                paired_candidate.append(
                    (actual, candidate_estimate)
                )

            if (
                strict_estimate is None
                and candidate_estimate is not None
            ):

                additional.append(
                    (actual, candidate_estimate)
                )

        result = {
            "target_year": year,
            "round": rnd,
            "eligible_observations": total,
            "strict": measures(strict_results),
            "candidate": measures(candidate_results),
            "paired_strict": measures(paired_strict),
            "paired_candidate": measures(paired_candidate),
            "additional_candidate_only": measures(additional)
        }

        all_results.append(result)

        print("BACKTEST:", json.dumps(result))


# ==========================================
# 7. Build auditable candidate crosswalk
# ==========================================

crosswalk = []
collisions = []

for key, years in groups_through(2026).items():

    if 2026 not in years or len(years) < 2:
        continue

    members = [
        {
            field: programme[field]
            for field in (
                "internal_programme_id",
                "year",
                "college_code",
                "college",
                "branch",
                "source_branch_code"
            )
        }
        for year in sorted(years)
        for programme in years[year]
    ]

    item = {
        "college_code": key[0],
        "college": key[1],
        "canonical_branch": key[2],
        "members": members,
        "production_approved": False,
        "cross_year_equivalence_approved": False
    }

    if any(
        len(values) != 1
        for values in years.values()
    ):

        collisions.append(item)
        continue

    codes = {
        normalize(programme["source_branch_code"])
        for programme in members
        if programme["source_branch_code"]
    }

    item["source_codes_changed"] = len(codes) > 1

    crosswalk.append(item)


# ==========================================
# 8. Save reusable intelligence evidence
# ==========================================

summary = {
    "version": "comedk-crosswalk-v44",
    "candidate_records": sum(counts.values()),
    "candidate_groups": len(crosswalk),
    "groups_with_code_change": sum(
        item["source_codes_changed"]
        for item in crosswalk
    ),
    "ambiguous_groups_excluded": len(collisions),
    "production_approved": False,
    "backtest": all_results,
    "application_source_modified": False,
    "database_modified": False
}

for filename, data in (
    ("crosswalk-candidates.json", crosswalk),
    ("identity-collisions.json", collisions),
    ("summary.json", summary)
):

    (out / filename).write_text(
        json.dumps(
            data,
            indent=2,
            ensure_ascii=False
        ),
        encoding="utf-8"
    )

print("CANDIDATE_GROUPS:", len(crosswalk))
print(
    "CODE_CHANGES:",
    summary["groups_with_code_change"]
)
print("COLLISIONS:", len(collisions))
print("CATEGORY_FALLBACK: DISABLED")
print("ROUND_FALLBACK: DISABLED")
print("DATABASE_MODIFIED: NO")
print("PRODUCTION_APPROVED: NO")

print("COMEDK_SHADOW_BACKTEST: COMPLETE")
