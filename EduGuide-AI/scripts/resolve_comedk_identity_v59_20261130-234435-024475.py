import sys
import csv
import json
import hashlib
import re
import unicodedata

from pathlib import Path
from collections import Counter, defaultdict
from decimal import Decimal
from statistics import median

root, prior, out = map(Path, sys.argv[1:4])

root = root.resolve()
v = root / "data/verification"

out.mkdir(exist_ok=True, parents=True)

def load(p):
    return json.loads(
        p.read_text(encoding="utf-8-sig")
    )

def rows(p):
    with p.open(
        encoding="utf-8-sig",
        newline=""
    ) as f:
        return list(csv.DictReader(f))

def sha(p):
    return hashlib.sha256(
        p.read_bytes()
    ).hexdigest()

def norm(s):
    return " ".join(
        unicodedata.normalize(
            "NFC", s
        ).upper().split()
    )

def path(s):
    p = (root / s).resolve()

    assert p.is_relative_to(root)
    assert p.is_file(), s

    return p

def evidence(s):
    return path(
        "data/verification/"
        + re.split(r"[/\\]", s)[-1]
    )

def save(name, obj):
    (out / name).write_text(
        json.dumps(
            obj,
            indent=2,
            ensure_ascii=False,
            allow_nan=False
        ),
        encoding="utf-8"
    )

def k(
    r,
    code="branch_code",
    cat="category",
    rank="closing_rank"
):
    n = Decimal(r[rank])

    assert n.is_finite() and n > 0

    return (
        r["college_code"],
        r[cat],
        r[code],
        n
    )

# ==========================================
# 1. Reuse completed V5.8 evidence
# ==========================================

m = load(prior / "summary.json")

assert m["version"] == "source-provenance-v58"
assert m["official_course_code_records"] == 4991
assert m["production_approved"] is False

ov = load(prior / "resolved-source-overlay.json")

assert ov["production_approved"] is False

D = {
    d["slot"]: d
    for d in ov["datasets"]
    if d["exam"] == "COMEDK"
}

assert len(D) == 16

base = {
    s: rows(path(d["csv_path"]))
    for s, d in D.items()
}

for s, d in D.items():

    assert sha(
        path(d["csv_path"])
    ) == d["csv_sha256"]

    assert len(base[s]) == d["records"]

    assert d["matched_pdf_snapshots"]

    assert any(
        sha(path(x["path"])) == x["sha256"]
        for x in d["matched_pdf_snapshots"]
    )

    assert all(
        r["exam"] == "COMEDK"
        and int(r["year"]) == d["year"]
        for r in base[s]
    )

print("COMEDK_SOURCE_INTEGRITY: PASS")

E = {}
old = defaultdict(list)

for line in (
    prior / "official-course-records.jsonl"
).read_text(encoding="utf-8").splitlines():

    r = json.loads(line)
    old[r["slot"]].append(r)

checked_evidence = {}

for s, rr in old.items():

    assert len(rr) == len(base[s])

    d = D[s]

    for e in rr:

        i = e["csv_data_row_ordinal"] - 1

        assert 0 <= i < len(base[s])
        assert (s, i) not in E

        r = base[s][i]

        assert (
            r["college_code"],
            r["college"],
            r["branch_code"],
            r["branch"],
            r["category"],
            r["closing_rank"]
        ) == (
            e["college_code"],
            e["college"],
            e["historical_branch_code"],
            e["historical_branch_name"],
            e["category"],
            e["closing_rank"]
        )

        assert e["csv_sha256"] == d["csv_sha256"]

        assert e["pdf_sha256"] in {
            x["sha256"]
            for x in d["matched_pdf_snapshots"]
        }

        ep = e["geometry_evidence_path"]

        if ep not in checked_evidence:
            checked_evidence[ep] = sha(path(ep))

        assert (
            checked_evidence[ep]
            == e["geometry_evidence_sha256"]
        )

        E[s, i] = (
            e["official_source_course_code"],
            None,
            e["pdf_page"],
            e["pdf_sha256"],
            ep,
            "V58_COLUMN_EVIDENCE"
        )

assert len(E) == 4991

print("V58_COURSE_EVIDENCE_REUSED:", len(E))

def report(
    s,
    name,
    pdfkey="official_pdf_sha256"
):

    j = load(v / name)
    d = D[s]

    assert j["csv_sha256"] == d["csv_sha256"]

    h = j[pdfkey]

    assert h in {
        x["sha256"]
        for x in d["matched_pdf_snapshots"]
    }

    return j, h

# ==========================================
# 2. Recover COMEDK 2023 Round 2
# ==========================================

s = "COMEDK-2023-R2"

j, h = report(
    s,
    "comedk-2023-r2-namespace-correction-"
    "20261123-234758-360376.json",
    "pdf_sha256"
)

p = evidence(j["crosswalk_report"])

assert sha(p) == j["crosswalk_report_sha256"]

rr = rows(p)

assert (
    len(rr)
    == len(base[s])
    == j["numeric_matches"]
    == j["column_assignments"]
)

for e in rr:

    i = int(e["csv_line"]) - 2

    assert 0 <= i < len(base[s])
    assert (s, i) not in E

    r = base[s][i]

    assert r["category"] == "GM"

    assert (
        r["college_code"],
        r["branch_code"],
        r["branch"],
        Decimal(r["closing_rank"])
    ) == (
        e["college_code"],
        e["internal_branch_code"],
        e["csv_branch"],
        Decimal(e["rank"])
    )

    E[s, i] = (
        e["official_pdf_course_code"],
        None,
        int(e["pdf_page"]),
        h,
        p.relative_to(root).as_posix(),
        "2023_R2_NAMESPACE_EVIDENCE"
    )

print("COMEDK_2023_R2_CODES:", len(rr))

# ==========================================
# 3. Recover COMEDK 2023 Round 3
# ==========================================

s = "COMEDK-2023-R3"

j, h = report(
    s,
    "comedk-2023-r3-final-verification-v4-"
    "20261125-182813-705873.json"
)

assert (
    j["geometry_reconciliation"]
    == j["numeric_reconciliation"]
    == "PASS"
)

p = evidence(j["row_equivalence_evidence"])

rr = rows(p)

idx = {
    k(e, "csv_branch_code"): e
    for e in rr
}

assert len(idx) == len(rr) == len(base[s])

assert set(idx) == {
    k(r) for r in base[s]
}

for i, r in enumerate(base[s]):

    e = idx[k(r)]

    assert e["csv_branch_name"] == r["branch"]
    assert e["csv_college_name"] == r["college"]

    E[s, i] = (
        e["official_course_code"],
        None,
        int(e["page"]),
        h,
        p.relative_to(root).as_posix(),
        "2023_R3_ROW_EQUIVALENCE"
    )

print("COMEDK_2023_R3_CODES:", len(rr))

# ==========================================
# 4. Validate 2026 explicit course codes
# ==========================================

for s in [
    s for s in D
    if D[s]["year"] == 2026
]:

    d = D[s]

    p = path(d["csv_path"])

    j = load(
        p.with_name(s + "-review.json")
    )

    h = j["source"]["sha256"]

    assert h in {
        x["sha256"]
        for x in d["matched_pdf_snapshots"]
    }

    assert j["source"]["slot"] == s

    assert (
        j["source"]["document_stage"]
        == "POST_ROUND_ALLOTMENT"
    )

    for i, r in enumerate(base[s]):

        assert r["source_sha256"] == h

        assert (
            r["document_stage"]
            == "POST_ROUND_ALLOTMENT"
        )

        assert re.match(
            r"^\s*"
            + re.escape(r["branch_code"])
            + r"\s*-",
            r["raw_course"]
        )

        assert Decimal(
            r["raw_rank"]
        ) == Decimal(
            r["closing_rank"]
        )

        E[s, i] = (
            r["branch_code"],
            r["raw_course"],
            int(r["source_page"]),
            h,
            d["csv_path"],
            "2026_RAW_COURSE_HEADER"
        )

    print(
        "2026_OFFICIAL_CODES:",
        s,
        len(base[s])
    )

# ==========================================
# 5. Preserve 2022 header-only evidence
# ==========================================

configs = [

    (
        1,
        "comedk-2022-r1-semantic-summary-v1-"
        "20261125-183636-142360.json"
    ),

    (
        2,
        "comedk-2022-r2-verification-summary-v3-"
        "20261126-165403-257160.json"
    ),

    (
        3,
        "comedk-2022-r3-semantic-v2-"
        "20261126-171304-102383-summary.json"
    )
]

for round_no, name in configs:

    s = f"COMEDK-2022-R{round_no}"

    j, h = report(s, name)

    assert j["numeric_reconciliation"] == "PASS"

    assert j.get(
        "semantic_validation",
        j.get("independent_semantic_validation")
    ) == "PASS"

    p = evidence(
        j["cell_equivalence_evidence"]
        if round_no < 3
        else j["record_equivalence_evidence"]
    )

    rr = rows(p)

    cat = (
        "normalized_category"
        if round_no == 1
        else "category"
    )

    idx = {
        k(e, "csv_branch_code", cat): e
        for e in rr
    }

    assert len(idx) == len(rr) == len(base[s])

    assert set(idx) == {
        k(r) for r in base[s]
    }

    if round_no == 3:

        headers = rows(
            evidence(
                j["header_crosswalk_evidence"]
            )
        )

        H = {
            (
                e["page"],
                e["physical_column"]
            ): e
            for e in headers
        }

        assert len(H) == len(headers)

    for i, r in enumerate(base[s]):

        e = idx[k(r)]

        header = e.get("official_header")

        if round_no == 3:

            he = H[
                e["page"],
                e["physical_column"]
            ]

            assert e["status"] == he["status"] == "PASS"

            header = he["official_header"]

        else:

            assert e["csv_branch_name"] == r["branch"]

        assert header

        # No fabricated official course code.

        E[s, i] = (
            None,
            header,
            int(e["page"]),
            h,
            p.relative_to(root).as_posix(),
            "2022_HEADER_ONLY"
        )

    print(
        "2022_HEADER_EVIDENCE:",
        s,
        len(rr)
    )

assert len(E) == sum(
    map(len, base.values())
) == 9724

# ==========================================
# 6. Build source-specific identity registry
# ==========================================

aliases = load(
    root
    / "backend/app/features/predictions"
    / "branch_aliases_v1.json"
)["aliases"]

assert len(set(aliases.values())) == 138

inventory = []
by_program = defaultdict(set)

for s, rr in base.items():

    d = D[s]

    for i, r in enumerate(rr):

        code, header, page, h, ep, kind = E[s, i]

        assert page > 0

        assert (
            code is None
            or re.fullmatch("[A-Z0-9]+", code)
        )

        branch = aliases.get(
            norm(r["branch"])
        )

        identity = (
            d["year"],
            norm(r["college_code"]),
            norm(r["college"]),
            norm(r["branch_code"]),
            norm(r["branch"])
        )

        if code:
            by_program[identity].add(code)

        inventory.append({

            "slot": s,
            "year": d["year"],
            "round": d["round"],
            "quota": d["quota"],

            "college_code": r["college_code"],
            "college": r["college"],

            "branch": r["branch"],
            "branch_code": r["branch_code"],
            "canonical_branch": branch,

            "official_code": code,
            "official_header": header,

            "category": r["category"],

            "closing_rank": r["closing_rank"],

            "pdf_page": page,
            "pdf_sha256": h,
            "csv_sha256": d["csv_sha256"],

            "csv_data_row_ordinal": i + 1,

            "evidence_path": ep,
            "evidence_kind": kind,

            "production_approved": False
        })

# ==========================================
# 7. Resolve cross-year candidate groups
# ==========================================

groups = defaultdict(
    lambda: defaultdict(set)
)

group_rows = defaultdict(list)

within_year_conflicts = [
    {
        "identity": list(identity),
        "official_codes": sorted(codes)
    }
    for identity, codes in by_program.items()
    if len(codes) != 1
]

blocked = {
    (identity[1], code)
    for identity, codes in by_program.items()
    if len(codes) != 1
    for code in codes
}

for r in inventory:

    if not r["official_code"]:
        continue

    if not r["canonical_branch"]:
        continue

    key = (
        norm(r["college_code"]),
        r["official_code"]
    )

    if key in blocked:
        continue

    groups[key][r["year"]].add((

        norm(r["college"]),
        norm(r["branch_code"]),
        norm(r["branch"]),
        r["canonical_branch"]
    ))

    group_rows[key].append(r)

accepted = []
review = []
conflicts = []

errors = defaultdict(list)

for key, years in sorted(groups.items()):

    if len(years) < 2:
        continue

    members = [
        (year, *member)
        for year, items in sorted(years.items())
        for member in sorted(items)
    ]

    rec = {

        "college_code": key[0],
        "official_code": key[1],

        "members": members,

        "production_approved": False,

        "cross_year_equivalence_approved": False
    }

    if (
        any(
            len(x) != 1
            for x in years.values()
        )
        or len({
            x[-1] for x in members
        }) != 1
    ):

        conflicts.append(rec)
        continue

    exact = len({
        x[1] for x in members
    }) == 1

    rec["status"] = (
        "EXACT_NAME_CODE_CANDIDATE"
        if exact
        else "CAMPUS_NAME_REVIEW_REQUIRED"
    )

    if exact:
        accepted.append(rec)
    else:
        review.append(rec)

    # ======================================
    # 8. Retrospective latest-rank evaluation
    # ======================================

    observations = defaultdict(
        lambda: defaultdict(set)
    )

    for r in group_rows[key]:

        if r["round"] not in (1, 2, 3):
            continue

        scope = (
            r["round"],
            r["quota"],
            r["category"]
        )

        observations[scope][r["year"]].add(
            Decimal(r["closing_rank"])
        )

    for scope, ys in observations.items():

        if 2026 not in ys:
            continue

        if any(
            len(x) != 1 for x in ys.values()
        ):
            continue

        history = [
            next(iter(ys[y]))
            for y in sorted(ys)
            if y < 2026
        ]

        if len(history) < 2:
            continue

        actual = next(iter(ys[2026]))
        pred = history[-1]

        err = abs(
            pred / actual - 1
        ) * 100

        mode = (
            "exact"
            if exact
            else "campus_review"
        )

        errors[mode, scope[0]].append((
            float(err),
            pred > actual
        ))

metrics = [

    {
        "mode": mode,
        "round": round_no,
        "n": len(a),

        "median_ape_pct": median(
            x[0] for x in a
        ),

        "optimistic_pct": (
            100
            * sum(x[1] for x in a)
            / len(a)
        )
    }

    for (mode, round_no), a
    in sorted(errors.items())
]

# ==========================================
# 9. Save reusable evidence artifacts
# ==========================================

save(
    "programme-exact-candidates.json",
    accepted
)

save(
    "campus-review-queue.json",
    review
)

save(
    "identity-conflicts.json",
    conflicts
)

save(
    "within-year-conflicts.json",
    within_year_conflicts
)

with (
    out / "course-evidence.jsonl"
).open("w", encoding="utf-8") as f:

    for r in inventory:

        f.write(
            json.dumps(
                r,
                ensure_ascii=False
            ) + "\n"
        )

summary = {

    "version": "comedk-identity-v59",

    "records": len(inventory),

    "explicit_code_records": sum(
        r["official_code"] is not None
        for r in inventory
    ),

    "header_only_records": sum(
        r["official_code"] is None
        for r in inventory
    ),

    "exact_name_candidates": len(accepted),

    "campus_review_candidates": len(review),

    "conflicting_groups": len(conflicts),

    "within_year_conflicts":
        len(within_year_conflicts),

    "retrospective_latest_rank": metrics,

    "source_finality_review_required": True,

    "remote_source_reverified": False,

    "production_approved": False,

    "official_equivalences_authorized": 0,

    "category_fallback": False,

    "round_fallback": False,

    "database_modified": False,

    "application_modified": False
}

assert summary["explicit_code_records"] == 8316
assert summary["header_only_records"] == 1408

save("summary.json", summary)

print(json.dumps(summary, indent=2))

print("EXACT_RANK_PRESERVATION: PASS")
print("COMEDK_EVIDENCE_COVERAGE: PASS")
print("CATEGORY_FALLBACK: DISABLED")
print("ROUND_FALLBACK: DISABLED")
print("PRODUCTION_APPROVED: NO")
print("COMEDK_IDENTITY_V59: COMPLETE")
