import sys
import re
import json
import hashlib

from pathlib import Path
from collections import Counter, defaultdict
from datetime import datetime, timezone

import pdfplumber

root = Path(sys.argv[1])
verify = root / "data/verification"

previous = verify / (
    "kcet-seat-crosswalk-v1-20261126-190854-736783"
)

registry_dir = verify / (
    "kcet-course-registry-v1-20261126-190654-454978"
)

stamp = datetime.now(timezone.utc).strftime(
    "%Y%m%d-%H%M%S-%f"
)

out = verify / ("kcet-seat-crosswalk-v2-" + stamp)
out.mkdir()

def load(path):
    return json.loads(path.read_text(encoding="utf-8"))

def save(name, data):
    with (out / name).open("x", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=True)

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def key(row):
    return row["college_code"], row["course_code"]

def normalize(text):
    text = text.casefold().replace("&", " and ")
    text = re.sub(r"\bengg\b", "engineering", text)
    return re.sub(r"[^a-z0-9]", "", text)

matrix_path = previous / "seat-matrix-records.json"
audit_path = previous / "seat-matrix-audit.json"
registry_path = registry_dir / "2025-programme-registry.json"
reference_path = registry_dir / "bulletin-course-reference.json"

hk_path = previous / "KEA-2025-HK.pdf"
general_path = previous / "KEA-2025-GENERAL.pdf"

locks = {
    p: sha(p)
    for p in (
        matrix_path, audit_path, registry_path,
        reference_path, hk_path, general_path
    )
}

old_rows = load(matrix_path)
audits = {
    row["quota"]: row
    for row in load(audit_path)
}

registry = load(registry_path)
reference = load(reference_path)

assert len(registry) == 1587
assert sum(r["records"] for r in registry) == 55940

assert audits["GENERAL"]["status"] == "PASS"
assert sha(general_path) == audits["GENERAL"]["sha256"]
assert sha(hk_path) == audits["HK"]["sha256"]

general = [
    row for row in old_rows
    if row["quota"] == "GENERAL"
]

old_hk = [
    row for row in old_rows
    if row["quota"] == "HK"
]

assert len(general) == 1580
assert sum(r["seats"] for r in general) == 63824

assert len(old_hk) == 1566
assert sum(r["seats"] for r in old_hk) == 8884

baseline = {
    key(row): row["seats"]
    for row in old_hk
}

assert len(baseline) == len(old_hk)

print("GENERAL_MATRIX: PASS")
print("HK_BASELINE_SEATS: 8884")

# Test a bounded number of alternative word and
# line tolerances against the same saved PDF.

profiles = [
    (0.1, 0.8),
    (0.3, 1.0),
    (0.5, 1.8),
    (0.1, 1.8),
    (0.3, 2.2)
]

def parse_profile(x_tol, y_tol):

    records = []
    rejected = []
    college = None
    college_name = None

    with pdfplumber.open(hk_path) as pdf:

        assert len(pdf.pages) == 8

        for page_no, page in enumerate(pdf.pages, 1):

            words = page.extract_words(
                x_tolerance=x_tol,
                y_tolerance=y_tol
            )

            boundaries = [
                0,
                page.width * 0.324,
                page.width * 0.635,
                page.width
            ]

            for panel in range(3):

                groups = []

                items = [
                    w for w in words
                    if boundaries[panel] <= w["x0"]
                    < boundaries[panel + 1]
                ]

                for word in sorted(
                    items, key=lambda w: w["top"]
                ):

                    if (
                        not groups
                        or abs(
                            word["top"] - groups[-1][0]
                        ) > y_tol
                    ):

                        groups.append([word["top"], [word]])

                    else:
                        groups[-1][1].append(word)

                for y, group in groups:

                    tokens = [
                        w["text"]
                        for w in sorted(
                            group, key=lambda w: w["x0"]
                        )
                    ]

                    text = " ".join(tokens)

                    heading = re.match(
                        r"^(?:\d+\s+)?"
                        r"(E\d{3,4})\s+(.+)$",
                        text,
                        re.I
                    )

                    if heading:

                        college = heading.group(1).upper()
                        college_name = heading.group(2)
                        continue

                    if not tokens:
                        continue

                    if not re.fullmatch(
                        r"[A-Z]{2}", tokens[0]
                    ):
                        continue

                    numeric = tokens[1:]

                    if sum(
                        bool(re.fullmatch(r"\d+", v))
                        for v in numeric
                    ) < 10:
                        continue

                    if (
                        len(numeric) != 25
                        or not all(
                            re.fullmatch(r"\d+", v)
                            for v in numeric
                        )
                        or not college
                    ):

                        rejected.append({
                            "page": page_no,
                            "panel": panel + 1,
                            "college": college,
                            "text": text
                        })

                        continue

                    values = list(map(int, numeric))

                    if sum(values[:-1]) != values[-1]:

                        rejected.append({
                            "page": page_no,
                            "panel": panel + 1,
                            "college": college,
                            "text": text,
                            "reason": "ROW_TOTAL_MISMATCH"
                        })

                        continue

                    records.append({
                        "quota": "HK",
                        "college_code": college,
                        "college_name": college_name,
                        "course_code": tokens[0],
                        "seats": values[-1],
                        "page": page_no,
                        "panel": panel + 1,
                        "y": round(y, 2),
                        "source_sha256": locks[hk_path],
                        "raw_line": text
                    })

            page.close()

    observed = {
        key(row): row["seats"]
        for row in records
    }

    changed = [
        list(k) for k, value in baseline.items()
        if observed.get(k) != value
    ]

    extras = [
        row for row in records
        if key(row) not in baseline
    ]

    seats = sum(row["seats"] for row in records)

    valid = (
        seats == 8912
        and len(observed) == len(records)
        and not changed
        and not rejected
    )

    report = {
        "profile": [x_tol, y_tol],
        "records": len(records),
        "seats": seats,
        "baseline_changes": len(changed),
        "duplicate_keys": len(records) - len(observed),
        "rejected_lines": len(rejected),
        "additional_records": extras,
        "rejected_samples": rejected[:50],
        "valid": valid
    }

    return records, report

reports = []
passing = defaultdict(list)

for profile in profiles:

    records, report = parse_profile(*profile)

    reports.append(report)

    print(
        "HK_PROFILE:", profile,
        "| SEATS:", report["seats"],
        "| BASELINE_CHANGES:", report["baseline_changes"],
        "| REJECTED:", report["rejected_lines"],
        "| VALID:", report["valid"],
        flush=True
    )

    if report["valid"]:

        signature = tuple(sorted(
            (
                r["college_code"],
                r["course_code"],
                r["seats"]
            )
            for r in records
        ))

        passing[signature].append(records)

save("hk-repair-attempts.json", reports)

hk_pass = (
    len(passing) == 1
    and len(next(iter(passing.values()))) >= 2
)

if hk_pass:

    hk = next(iter(passing.values()))[0]

    added = [
        r for r in hk
        if key(r) not in baseline
    ]

    assert sum(r["seats"] for r in added) == 28

    save("hk-recovered-records.json", added)
    save("hk-reconciled-matrix.json", hk)

    print("HK_MATRIX: RECONCILED")
    print("HK_RECOVERED_ROWS:", len(added))

else:

    hk = []

    print("HK_MATRIX: UNRESOLVED")
    print("HK_EXCLUDED_FROM_NEW_MAPPINGS: YES")

# General evidence remains usable independently.

available = defaultdict(set)
evidence = defaultdict(list)

for row in general + hk:

    if row["seats"] <= 0:
        continue

    college = row["college_code"]
    code = row["course_code"]

    available[college].add(code)

    evidence[(college, code)].append({
        "quota": row["quota"],
        "seats": row["seats"],
        "page": row["page"],
        "panel": row["panel"],
        "source_sha256": row["source_sha256"]
    })

reference_by_name = defaultdict(set)

for row in reference["entries"]:
    reference_by_name[
        normalize(row["name"])
    ].add(row["code"])

updated = []

for programme in registry:

    row = dict(programme)

    college = row["college_code"]
    codes = available[college]

    exact = set(row["bulletin_exact_codes"])

    aliases = set()

    for name in row["label_variants"]:

        normalized = normalize(name)

        for prefix in ("btechin", "btech"):

            if normalized.startswith(prefix):

                aliases.update(
                    reference_by_name.get(
                        normalized[len(prefix):],
                        set()
                    )
                )

    exact_match = exact & codes
    alias_match = aliases & codes

    proposed = None

    if len(exact) == 1 and len(exact_match) == 1:

        proposed = next(iter(exact_match))
        status = "EXACT_REFERENCE_MATRIX_CANDIDATE"

    elif (
        hk_pass
        and len(exact) > 1
        and len(exact_match) == 1
    ):

        proposed = next(iter(exact_match))
        status = "MATRIX_DISAMBIGUATION_CANDIDATE"

    elif not exact and len(aliases) == 1 and len(alias_match) == 1:

        proposed = next(iter(alias_match))
        status = "DEGREE_ALIAS_CANDIDATE"

    else:

        status = "IDENTITY_REVIEW_REQUIRED"

    row.update({
        "proposed_kea_code": proposed,
        "official_kea_code": None,
        "crosswalk_status": status,
        "matrix_evidence": (
            evidence[(college, proposed)]
            if proposed else []
        ),
        "approved": False
    })

    updated.append(row)

pairs = defaultdict(list)

for row in updated:

    if row["proposed_kea_code"]:

        pairs[
            (row["college_code"], row["proposed_kea_code"])
        ].append(row)

collisions = []

for pair, items in pairs.items():

    if len(items) > 1:

        collisions.append({
            "college_code": pair[0],
            "course_code": pair[1],
            "programmes": [
                r["programme_id"] for r in items
            ]
        })

        for row in items:

            row["proposed_kea_code"] = None
            row["crosswalk_status"] = "CODE_COLLISION"
            row["matrix_evidence"] = []

save("2025-programme-crosswalk.json", updated)
save("mapping-collisions.json", collisions)

statuses = Counter()
record_statuses = Counter()

for row in updated:

    statuses[row["crosswalk_status"]] += 1
    record_statuses[row["crosswalk_status"]] += row["records"]

proposed = [
    row for row in updated
    if row["proposed_kea_code"]
]

unresolved = [
    row for row in updated
    if not row["proposed_kea_code"]
]

save("mapped-programme-candidates.json", proposed)
save("unresolved-programmes.json", unresolved)

assert all(
    sha(path) == digest
    for path, digest in locks.items()
)

assert len(proposed) + len(unresolved) == 1587

assert sum(
    row["records"] for row in updated
) == 55940

assert all(
    not row["approved"]
    and row["official_kea_code"] is None
    for row in updated
)

summary = {
    "general_matrix": "PASS",
    "hk_matrix": (
        "RECONCILED_CANDIDATE"
        if hk_pass else "NEEDS_REVIEW"
    ),
    "mapping_scope": (
        "GENERAL_AND_HK"
        if hk_pass else "GENERAL_ONLY"
    ),
    "total_programmes": len(updated),
    "proposed_programmes": len(proposed),
    "proposed_records": sum(
        r["records"] for r in proposed
    ),
    "unresolved_programmes": len(unresolved),
    "unresolved_records": sum(
        r["records"] for r in unresolved
    ),
    "programme_status_counts": dict(statuses),
    "record_status_counts": dict(record_statuses),
    "mapping_collisions": len(collisions),
    "official_codes_approved": 0,
    "original_files_unchanged": True,
    "database_writes": 0,
    "publication": "NONE"
}

save("summary.json", summary)

print("\n========== CROSSWALK V2 SUMMARY ==========")

for name, value in summary.items():
    print(name.upper() + ":", value)

print("REPORT_DIRECTORY:", out)