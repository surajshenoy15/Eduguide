import sys
import json
import gzip
import hashlib
import unicodedata

from pathlib import Path
from itertools import combinations
from collections import Counter, defaultdict
from decimal import Decimal

root, prior, out = map(Path, sys.argv[1:4])

root = root.resolve()
v = root / "data/verification"

identity = (
    v / "production-identity-v1-20261127-211043-356694"
)

seat = (
    v / "kcet-seat-crosswalk-v2-20261126-191038-914814"
)

seat_pdf = (
    v / "kcet-seat-crosswalk-v1-20261126-190854-736783"
    / "KEA-2025-GENERAL.pdf"
)

def load(path):
    return json.loads(
        path.read_text(encoding="utf-8-sig")
    )

def sha(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()

def norm(value):
    return " ".join(
        unicodedata.normalize(
            "NFC", str(value or "")
        ).upper().split()
    )

def local(relative):
    path = (root / relative).resolve()

    assert path.is_relative_to(root)
    assert path.is_file(), relative

    return path

def save(name, value):
    (out / name).write_text(
        json.dumps(
            value,
            ensure_ascii=False,
            indent=2,
            allow_nan=False
        ),
        encoding="utf-8"
    )

# ==========================================
# 1. Reuse verified source provenance
# ==========================================

summary = load(prior / "summary.json")

assert summary["version"] == "source-provenance-v58"
assert summary["pdf_datasets_matched"] == 44
assert summary["production_approved"] is False

overlay = load(
    prior / "resolved-source-overlay.json"
)

datasets = {
    d["slot"]: d
    for d in overlay["datasets"]
    if d["exam"] == "KCET"
}

assert len(datasets) == 28

assert sum(
    d["records"] for d in datasets.values()
) == 252054

for slot, d in datasets.items():

    assert sha(
        local(d["csv_path"])
    ) == d["csv_sha256"], slot

    assert any(
        sha(local(item["path"])) == item["sha256"]
        for item in d["matched_pdf_snapshots"]
    ), slot

    assert d["production_approved"] is False

print("KCET_SOURCE_INTEGRITY: PASS")

# ==========================================
# 2. Load original programme identities
# ==========================================

registry_path = (
    identity / "programme-registry.json.gz"
)

registry_hash = sha(registry_path)

with gzip.open(
    registry_path,
    "rt",
    encoding="utf-8"
) as stream:

    registry = json.load(stream)

assert registry["production_approved"] is False

P = {

    row["identity"]["internal_programme_id"]: row

    for row in registry["programmes"]

    if row["identity"]["exam"] == "KCET"
}

assert len(P) == 8267

assert sum(
    row["records"] for row in P.values()
) == 252054

# ==========================================
# 3. Verify row-level source references
# ==========================================

refs = Counter()
slot_counts = Counter()
programme_slot_counts = defaultdict(Counter)

reference_path = (
    identity / "candidate-programme-references.jsonl.gz"
)

with gzip.open(
    reference_path,
    "rt",
    encoding="utf-8"
) as stream:

    for line in stream:

        row = json.loads(line)

        pid = row["internal_programme_id"]

        if pid not in P:
            continue

        source = datasets[row["slot"]]
        programme = P[pid]["identity"]

        assert programme["year"] == source["year"]

        assert row["round"] == source["round"]
        assert row["quota"] == source["quota"]

        assert (
            row["csv_sha256"]
            == source["csv_sha256"]
        )

        rank = Decimal(row["closing_rank"])

        assert rank.is_finite() and rank > 0

        refs[pid] += 1
        slot_counts[row["slot"]] += 1
        programme_slot_counts[pid][row["slot"]] += 1

assert sum(refs.values()) == 252054

assert all(
    refs[pid] == item["records"]
    for pid, item in P.items()
)

assert all(
    slot_counts[slot] == source["records"]
    for slot, source in datasets.items()
)

print("KCET_RECORD_REFERENCES: PASS")

# ==========================================
# 4. Construct college-campus observations
# ==========================================

campuses = defaultdict(
    lambda: defaultdict(
        lambda: defaultdict(list)
    )
)

for pid, item in P.items():

    p = item["identity"]

    code = norm(p["college_code"])
    name = norm(p["college"])

    assert code and name

    campuses[code][p["year"]][name].append(pid)

assert len(campuses) == 271

def campus_member(year, name, ids):

    original_names = sorted({
        P[pid]["identity"]["college"]
        for pid in ids
    })

    return {
        "year": year,
        "normalized_name": name,
        "source_names": original_names,

        "programme_ids": sorted(ids),

        "record_count": sum(
            refs[pid] for pid in ids
        ),

        "source_slots": sorted({
            slot
            for pid in ids
            for slot in programme_slot_counts[pid]
        })
    }

campus_registry = []
exact_pairs = []
review_pairs = []
ambiguous_pairs = []
within_year_conflicts = []

for code, years in sorted(campuses.items()):

    observations = {}

    for year, members in sorted(years.items()):

        observations[year] = [

            campus_member(year, name, ids)

            for name, ids in sorted(members.items())
        ]

        if len(members) > 1:

            within_year_conflicts.append({

                "college_code": code,
                "year": year,
                "observations": observations[year],
                "production_approved": False
            })

    campus_registry.append({

        "exam": "KCET",
        "college_code": code,

        "observations": observations,

        "cross_year_equivalence_approved": False,

        "production_approved": False
    })

    for first, second in combinations(
        sorted(years), 2
    ):

        a = observations[first]
        b = observations[second]

        pair = {

            "college_code": code,

            "years": [first, second],

            "observations": a + b,

            "affected_records": sum(
                row["record_count"]
                for row in a + b
            ),

            "cross_year_equivalence_approved": False,

            "production_approved": False
        }

        if len(a) != 1 or len(b) != 1:

            pair["status"] = (
                "AMBIGUOUS_CAMPUS_IDENTITY"
            )

            ambiguous_pairs.append(pair)

        elif (
            a[0]["normalized_name"]
            == b[0]["normalized_name"]
        ):

            pair["status"] = (
                "EXACT_CODE_NAME_CANDIDATE"
            )

            exact_pairs.append(pair)

        else:

            pair["status"] = (
                "COLLEGE_NAME_CHANGE_REVIEW"
            )

            review_pairs.append(pair)

# Prioritize latest historical transitions and
# candidates with the greatest record coverage.

review_pairs.sort(
    key=lambda row: (
        -row["years"][1],
        -row["years"][0],
        -row["affected_records"],
        row["college_code"]
    )
)

print("CAMPUS_REGISTRY_CREATED:", len(campus_registry))
print("EXACT_NAME_PAIRS:", len(exact_pairs))
print("CAMPUS_REVIEW_PAIRS:", len(review_pairs))
print("AMBIGUOUS_PAIRS:", len(ambiguous_pairs))

# ==========================================
# 5. Recover 2025 KEA course-code candidates
# ==========================================

seat_summary = load(seat / "summary.json")

assert seat_summary["general_matrix"] == "PASS"
assert seat_summary["hk_matrix"] == "NEEDS_REVIEW"
assert seat_summary["mapping_scope"] == "GENERAL_ONLY"

assert seat_summary["official_codes_approved"] == 0

matrix_candidates = load(
    seat / "mapped-programme-candidates.json"
)

assert len(matrix_candidates) == 1027

seat_hash = sha(seat_pdf)

index_2025 = defaultdict(set)
historical_codes = defaultdict(list)
index_2026 = defaultdict(set)

for pid, item in P.items():

    p = item["identity"]

    label_key = (
        norm(p["college_code"]),
        norm(p["branch"])
    )

    if p["year"] == 2025:

        index_2025[label_key].add(pid)

    elif p["year"] == 2026:

        index_2026[label_key].add(pid)

    elif p["source_branch_code"]:

        historical_codes[(
            norm(p["college_code"]),
            norm(p["source_branch_code"])
        )].append(pid)

course_candidates = []
course_review = []

used_ids = set()

variant_reconciliations = 0

for candidate in matrix_candidates:

    assert candidate["approved"] is False

    assert candidate["official_kea_code"] is None

    assert candidate["crosswalk_status"] == (
        "EXACT_REFERENCE_MATRIX_CANDIDATE"
    )

    code = norm(candidate["college_code"])

    proposed = norm(
        candidate["proposed_kea_code"]
    )

    assert proposed

    allowed_names = {
        norm(name)
        for name in candidate["college_names"]
    }

    assert candidate["matrix_evidence"]

    for item in candidate["matrix_evidence"]:

        assert item["quota"] == "GENERAL"

        assert item["source_sha256"] == seat_hash

        assert item["page"] > 0

    linked = []
    blockers = []

    variants = candidate["label_variants"]

    assert sum(
        variants.values()
    ) == candidate["records"]

    # Reconcile every original label independently.
    # Do not match only the preferred branch label.

    for label, expected in sorted(
        variants.items()
    ):

        matches = index_2025[
            (code, norm(label))
        ]

        if len(matches) != 1:

            blockers.append({

                "reason": "AMBIGUOUS_LABEL_IDENTITY",
                "label": label,
                "matches": sorted(matches)
            })

            continue

        pid = next(iter(matches))

        p = P[pid]["identity"]

        if norm(p["college"]) not in allowed_names:

            blockers.append({

                "reason": "COLLEGE_NAME_MISMATCH",
                "programme_id": pid
            })

            continue

        if refs[pid] != expected:

            blockers.append({

                "reason": "LABEL_RECORD_COUNT_MISMATCH",

                "programme_id": pid,

                "expected": expected,

                "observed": refs[pid]
            })

            continue

        linked.append(pid)

    if len(linked) != len(set(linked)):

        blockers.append({
            "reason": "DUPLICATE_INTERNAL_IDENTITY"
        })

    if used_ids.intersection(linked):

        blockers.append({
            "reason": "OVERLAPPING_MATRIX_CANDIDATES"
        })

    if sum(
        refs[pid] for pid in linked
    ) != candidate["records"]:

        blockers.append({
            "reason": "AGGREGATE_COUNT_MISMATCH"
        })

    if blockers:

        course_review.append({

            "programme_id": candidate["programme_id"],

            "college_code": code,

            "blockers": blockers,

            "production_approved": False
        })

        continue

    used_ids.update(linked)

    if len(linked) > 1:

        variant_reconciliations += 1

    # Historical code matches are supporting evidence,
    # not automatically approved cross-year identities.

    previous_ids = historical_codes.get(
        (code, proposed),
        []
    )

    future_ids = set()

    for label in variants:

        future_ids.update(
            index_2026[(code, norm(label))]
        )

    course_candidates.append({

        "exam": "KCET",

        "year": 2025,

        "college_code": code,

        "matrix_programme_id":
            candidate["programme_id"],

        "proposed_kea_code": proposed,

        "official_kea_code": None,

        "original_label_variants": variants,

        "linked_internal_programme_ids":
            sorted(linked),

        "records": candidate["records"],

        "matrix_evidence":
            candidate["matrix_evidence"],

        "historical_same_code_candidates":
            sorted(previous_ids),

        "2026_same_label_candidates":
            sorted(future_ids),

        "code_evidence_scope":
            "GENERAL_SEAT_MATRIX_ONLY",

        "cross_year_equivalence_approved": False,

        "production_approved": False
    })

print(
    "COURSE_MATRIX_CANDIDATES:",
    len(course_candidates)
)

print(
    "LABEL_VARIANT_RECONCILIATIONS:",
    variant_reconciliations
)

print(
    "LINKED_INTERNAL_PROGRAMMES:",
    len(used_ids)
)

print(
    "LINKED_CUTOFF_RECORDS:",
    sum(refs[pid] for pid in used_ids)
)

# ==========================================
# 6. Save identity and review artifacts
# ==========================================

save(
    "kcet-campus-registry.json",
    campus_registry
)

save(
    "exact-campus-pairs.json",
    exact_pairs
)

save(
    "campus-name-review-queue.json",
    review_pairs
)

save(
    "ambiguous-campus-pairs.json",
    ambiguous_pairs
)

save(
    "within-year-campus-conflicts.json",
    within_year_conflicts
)

save(
    "kea-course-code-candidates.json",
    course_candidates
)

save(
    "kea-course-code-review.json",
    course_review
)

assert sha(registry_path) == registry_hash

report = {

    "version": "kcet-identity-v591",

    "records_reconciled": sum(refs.values()),

    "programme_identities": len(P),

    "college_codes": len(campuses),

    "college_codes_all_five_years": sum(
        set(years) == set(range(2022, 2027))
        for years in campuses.values()
    ),

    "exact_campus_pairs": len(exact_pairs),

    "campus_name_review_pairs": len(review_pairs),

    "ambiguous_campus_pairs": len(ambiguous_pairs),

    "within_year_campus_conflicts":
        len(within_year_conflicts),

    "matrix_course_candidates":
        len(course_candidates),

    "matrix_course_review":
        len(course_review),

    "label_variant_reconciliations":
        variant_reconciliations,

    "linked_internal_programmes":
        len(used_ids),

    "linked_cutoff_records":
        sum(refs[pid] for pid in used_ids),

    "historical_same_code_candidate_groups": sum(
        bool(row["historical_same_code_candidates"])
        for row in course_candidates
    ),

    "matrix_evidence_sha256": seat_hash,

    "hk_matrix_review_required": True,

    "official_equivalences_authorized": 0,

    "production_approved": False,

    "database_modified": False,

    "application_modified": False,

    "category_fallback": False,

    "round_fallback": False
}

save("summary.json", report)

print(json.dumps(report, indent=2))

print("ORIGINAL_PROGRAMME_REGISTRY_PRESERVED: PASS")
print("EXACT_RANK_PRESERVATION: PASS")

if not course_review:

    assert len(course_candidates) == 1027
    assert len(used_ids) == 1252

    assert sum(
        refs[pid] for pid in used_ids
    ) == 30618

    print("COURSE_LABEL_RECONCILIATION: PASS")

else:

    print("COURSE_LABEL_RECONCILIATION: REVIEW_REQUIRED")

print("CATEGORY_FALLBACK: DISABLED")
print("ROUND_FALLBACK: DISABLED")
print("PRODUCTION_APPROVED: NO")
print("KCET_IDENTITY_V591: COMPLETE")
