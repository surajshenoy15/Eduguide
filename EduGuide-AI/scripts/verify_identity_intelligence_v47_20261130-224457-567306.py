import sys
import json
import gzip
import hashlib
import re
import unicodedata

from collections import defaultdict, Counter
from pathlib import Path
from urllib.parse import urlsplit

root, out = map(Path, sys.argv[1:3])
verification = root / "data/verification"

identity = (
    verification
    / "production-identity-v1-20261127-211043-356694"
)

source_manifest = (
    verification
    / "production-source-preparation-v1-20261127-210704-008780"
    / "source-review-manifest.json"
)

crosswalk_path = (
    verification
    / "comedk-cross-year-v44-20261130-220205-452032"
    / "crosswalk-candidates.json"
)

def read(path):
    return json.loads(
        path.read_text(encoding="utf-8-sig")
    )

def write(name, value):
    (out / name).write_text(
        json.dumps(
            value,
            indent=2,
            ensure_ascii=False,
            allow_nan=False
        ),
        encoding="utf-8"
    )

def norm(value):
    return " ".join(
        unicodedata.normalize(
            "NFC", str(value or "")
        ).upper().split()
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

def local_path(value):
    path = (root / value).resolve()

    assert path.is_relative_to(
        root.resolve()
    ), "Unexpected external source path"

    return path

# ==========================================
# 1. Verify existing historical source bytes
# ==========================================

manifest = read(source_manifest)

datasets = {
    item["slot"]: item
    for item in manifest["datasets"]
}

assert len(datasets) == 44

source_results = {}

for slot, item in datasets.items():

    csv_path = local_path(item["csv_path"])

    csv_verified = (
        csv_path.exists()
        and sha(csv_path) == item["csv_sha256"]
    )

    pdf_results = []

    for filename in item["pdf_paths"]:

        path = local_path(filename)

        digest = (
            sha(path)
            if path.exists()
            else None
        )

        pdf_results.append({
            "path": filename,
            "exists": path.exists(),
            "sha256": digest,
            "matches_manifest": (
                digest is not None
                and digest in
                    item["pdf_sha256_candidates"]
            )
        })

    pdf_verified = any(
        record["matches_manifest"]
        for record in pdf_results
    )

    official_domains = (
        {"comedk.org", "www.comedk.org"}
        if item["exam"] == "COMEDK"
        else {
            "cetonline.karnataka.gov.in",
            "kea.kar.nic.in",
            "cet.karnataka.gov.in"
        }
    )

    candidate_urls = [
        url for url in item["official_url_candidates"]
        if urlsplit(url).scheme == "https"
        and urlsplit(url).hostname
            in official_domains
    ]

    blockers = []

    if not csv_verified:
        blockers.append("CSV_CHECKSUM_MISMATCH")

    if not pdf_verified:
        blockers.append("PDF_CHECKSUM_NOT_ESTABLISHED")

    if not candidate_urls:
        blockers.append("OFFICIAL_URL_REQUIRED")

    if not item["publication_date"]:
        blockers.append("PUBLICATION_DATE_REQUIRED")

    stage = item["document_stage"].upper()

    if any(
        word in stage
        for word in (
            "PROVISIONAL", "MOCK", "REVIEW_REQUIRED"
        )
    ):
        blockers.append("DOCUMENT_FINALITY_REVIEW")

    if not item["source_approved"]:
        blockers.append("SOURCE_NOT_AUTHORIZED")

    source_results[slot] = {
        "slot": slot,
        "exam": item["exam"],
        "year": item["year"],
        "round": item["round"],
        "quota": item["quota"],
        "expected_records": item["expected_records"],
        "csv_verified": csv_verified,
        "pdf_verified": pdf_verified,
        "pdf_evidence": pdf_results,
        "official_url_candidates": candidate_urls,
        "remote_source_verified": False,
        "publication_date": item["publication_date"],
        "document_stage": item["document_stage"],
        "blockers": blockers,
        "production_approved": False
    }

    print(
        "SOURCE:",
        slot,
        "| CSV:", csv_verified,
        "| PDF:", pdf_verified,
        "| BLOCKERS:", len(blockers)
    )

# ==========================================
# 2. Load canonical programme catalogue
# ==========================================

with gzip.open(
    identity / "programme-registry.json.gz",
    "rt",
    encoding="utf-8"
) as stream:

    programmes = {
        item["identity"]["internal_programme_id"]:
            item
        for item in json.load(stream)["programmes"]
    }

assert len(programmes) == 12851

catalogue = read(
    root
    / "backend/app/features/predictions"
    / "branch_aliases_v1.json"
)

aliases = catalogue["aliases"]

assert len(catalogue["labels"]) == 138

def canonical(value):
    return aliases.get(
        norm(value), norm(value)
    )

def code_type(programme):

    if programme.get("official_identity_approved"):

        if programme.get("official_course_code"):
            return "AUTHORIZED_OFFICIAL_CODE"

    code = norm(
        programme.get("source_branch_code")
    )

    if not code:
        return "MISSING"

    if re.fullmatch(
        r"B[0-9A-F]{12}", code
    ):
        return "HASH_LIKE_IDENTIFIER"

    return "UNVERIFIED_SOURCE_CODE"

code_inventory = Counter()

for item in programmes.values():

    p = item["identity"]

    code_inventory[
        (
            p["exam"],
            p["year"],
            code_type(p)
        )
    ] += 1

print("PROGRAMME_REGISTRY: PASS")

# ==========================================
# 3. Build cross-year code correspondence
# ==========================================

crosswalk = read(crosswalk_path)

assert len(crosswalk) == 616

support = defaultdict(set)
forward = defaultdict(set)
reverse = defaultdict(set)

for group in crosswalk:

    members = sorted(
        group["members"],
        key=lambda p: p["year"]
    )

    assert len({
        p["year"] for p in members
    }) == len(members)

    for index, earlier in enumerate(members):

        for later in members[index + 1:]:

            old = programmes[
                earlier["internal_programme_id"]
            ]["identity"]

            new = programmes[
                later["internal_programme_id"]
            ]["identity"]

            assert old["exam"] == new["exam"]

            assert norm(old["college_code"]) == norm(
                new["college_code"]
            )

            assert norm(old["college"]) == norm(
                new["college"]
            )

            assert canonical(old["branch"]) == canonical(
                new["branch"]
            )

            old_code = norm(old["source_branch_code"])
            new_code = norm(new["source_branch_code"])

            if not old_code or not new_code:
                continue

            years = (
                old["exam"],
                old["year"],
                new["year"]
            )

            pair = years + (old_code, new_code)

            support[pair].add(
                norm(old["college_code"])
            )

            forward[
                years + (old_code,)
            ].add(new_code)

            reverse[
                years + (new_code,)
            ].add(old_code)

# ==========================================
# 4. Evidence-backed candidate scoring
# ==========================================

review_queue = []
correspondence = []

for pair, colleges in sorted(support.items()):

    exam, old_year, new_year, old_code, new_code = pair

    years = pair[:3]

    one_to_one = (
        len(
            forward[years + (old_code,)]
        ) == 1
        and len(
            reverse[years + (new_code,)]
        ) == 1
    )

    correspondence.append({
        "exam": exam,
        "earlier_year": old_year,
        "later_year": new_year,
        "earlier_code": old_code,
        "later_code": new_code,
        "independent_colleges": len(colleges),
        "one_to_one_in_candidate_sample": one_to_one,
        "official_equivalence_approved": False
    })

for group in crosswalk:

    members = [
        programmes[
            item["internal_programme_id"]
        ]
        for item in group["members"]
    ]

    members.sort(
        key=lambda item: item["identity"]["year"]
    )

    source_slots = sorted({
        slot
        for member in members
        for slot in member["source_slots"]
    })

    source_evidence = [
        source_results[slot]
        for slot in source_slots
    ]

    exact_bytes = all(
        item["csv_verified"]
        and item["pdf_verified"]
        for item in source_evidence
    )

    member_types = [
        code_type(member["identity"])
        for member in members
    ]

    pair_evidence = []

    for index, earlier in enumerate(members):

        for later in members[index + 1:]:

            old = earlier["identity"]
            new = later["identity"]

            pair = (
                old["exam"],
                old["year"],
                new["year"],
                norm(old["source_branch_code"]),
                norm(new["source_branch_code"])
            )

            years = pair[:3]

            one_to_one = (
                len(
                    forward[years + (pair[3],)]
                ) == 1
                and len(
                    reverse[years + (pair[4],)]
                ) == 1
            )

            pair_evidence.append({
                "earlier_year": old["year"],
                "later_year": new["year"],
                "earlier_code": pair[3],
                "later_code": pair[4],
                "supporting_colleges": len(
                    support[pair]
                ),
                "one_to_one": one_to_one
            })

    strong_candidate = (
        exact_bytes
        and bool(pair_evidence)
        and all(
            pair["supporting_colleges"] >= 3
            and pair["one_to_one"]
            for pair in pair_evidence
        )
        and "MISSING" not in member_types
        and "HASH_LIKE_IDENTIFIER" not in member_types
    )

    blockers = sorted({
        blocker
        for item in source_evidence
        for blocker in item["blockers"]
    })

    if "HASH_LIKE_IDENTIFIER" in member_types:
        blockers.append(
            "HISTORICAL_INTERNAL_CODE_REVIEW"
        )

    if not strong_candidate:
        blockers.append(
            "PROGRAMME_EQUIVALENCE_REVIEW"
        )

    review_queue.append({
        "college_code": group["college_code"],
        "college": group["college"],
        "canonical_branch": group["canonical_branch"],
        "members": group["members"],
        "source_slots": source_slots,
        "source_bytes_verified": exact_bytes,
        "member_code_types": member_types,
        "code_correspondence": pair_evidence,
        "evidence_status": (
            "STRONG_CANDIDATE"
            if strong_candidate
            else "NEEDS_REVIEW"
        ),
        "blockers": sorted(set(blockers)),
        "cross_year_equivalence_approved": False,
        "production_approved": False
    })

# ==========================================
# 5. Prioritized source resolution queue
# ==========================================

impact = Counter()

for item in review_queue:

    for slot in item["source_slots"]:
        impact[slot] += 1

source_queue = sorted(
    [
        {
            **item,
            "affected_candidate_groups": impact[slot]
        }
        for slot, item in source_results.items()
        if item["blockers"]
    ],
    key=lambda item: (
        -item["affected_candidate_groups"],
        -item["year"],
        -item["expected_records"]
    )
)

strong = sum(
    item["evidence_status"] == "STRONG_CANDIDATE"
    for item in review_queue
)

hash_groups = sum(
    "HASH_LIKE_IDENTIFIER" in item["member_code_types"]
    for item in review_queue
)

summary = {
    "version": "identity-intelligence-v47",
    "historical_datasets": len(datasets),
    "csv_verified": sum(
        item["csv_verified"]
        for item in source_results.values()
    ),
    "pdf_verified": sum(
        item["pdf_verified"]
        for item in source_results.values()
    ),
    "programme_identities": len(programmes),
    "canonical_branch_groups": 138,
    "candidate_cross_year_groups": len(review_queue),
    "strong_candidates": strong,
    "remaining_identity_review": (
        len(review_queue) - strong
    ),
    "groups_with_hash_like_codes": hash_groups,
    "code_correspondences": len(correspondence),
    "source_review_queue": len(source_queue),
    "identity_approved": 0,
    "production_approved": False,
    "application_source_modified": False,
    "database_modified": False
}

write("summary.json", summary)
write("source-verification.json", source_results)
write("source-resolution-queue.json", source_queue)
write("programme-identity-review.json", review_queue)
write("code-correspondence.json", correspondence)

write(
    "code-inventory.json",
    [
        {
            "exam": key[0],
            "year": key[1],
            "code_type": key[2],
            "count": count
        }
        for key, count in sorted(
            code_inventory.items()
        )
    ]
)

print("\n=== IDENTITY INTELLIGENCE SUMMARY ===")
print(json.dumps(summary, indent=2))

print("\n=== TOP PRIORITY SOURCES ===")

for item in source_queue[:10]:

    print(
        item["slot"],
        "| AFFECTED GROUPS:",
        item["affected_candidate_groups"],
        "| BLOCKERS:",
        ", ".join(item["blockers"])
    )

print("CATEGORY_FALLBACK: DISABLED")
print("ROUND_FALLBACK: DISABLED")
print("AUTOMATIC_PRODUCTION_APPROVAL: DISABLED")
print("IDENTITY_INTELLIGENCE_V47: COMPLETE")
