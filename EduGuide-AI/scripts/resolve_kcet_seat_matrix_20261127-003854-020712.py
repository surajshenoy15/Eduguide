import sys
import re
import json
import hashlib
import urllib.request

from pathlib import Path
from collections import Counter, defaultdict
from datetime import datetime, timezone

import pdfplumber

root = Path(sys.argv[1])
verify = root / "data/verification"

registry_dir = verify / (
    "kcet-course-registry-v1-20261126-190654-454978"
)

stamp = datetime.now(timezone.utc).strftime(
    "%Y%m%d-%H%M%S-%f"
)

out = verify / ("kcet-seat-crosswalk-v1-" + stamp)
out.mkdir()

def load(path):
    return json.loads(path.read_text(encoding="utf-8"))

def save(name, data):
    with (out / name).open("x", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=True)

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def normalize(text):

    text = text.casefold().replace("&", " and ")

    text = re.sub(
        r"\bengg\b", "engineering", text
    )

    return re.sub(r"[^a-z0-9]", "", text)

registry_path = registry_dir / "2025-programme-registry.json"
reference_path = registry_dir / "bulletin-course-reference.json"

locks = {
    registry_path: sha(registry_path),
    reference_path: sha(reference_path)
}

registry = load(registry_path)
reference = load(reference_path)

assert len(registry) == 1587
assert sum(r["records"] for r in registry) == 55940

reference_names = defaultdict(set)

for row in reference["entries"]:
    reference_names[row["code"]].add(row["name"])

reference_by_name = defaultdict(set)

for code, names in reference_names.items():
    for name in names:
        reference_by_name[normalize(name)].add(code)

KEA = (
    "https://cetonline.karnataka.gov.in/"
    "keawebentry456/ugcet2025/"
)

sources = {
    "GENERAL": {
        "url": KEA + "BULL_ENGG_FREE_2025kannada.pdf",
        "expected_seats": 63824,
        "expected_numeric_columns": 26
    },
    "HK": {
        "url": KEA + "BULL_ENGG_FREE_HK_2025kannada.pdf",
        "expected_seats": 8912,
        "expected_numeric_columns": 25
    }
}

def lines(words):

    groups = []

    for word in sorted(words, key=lambda w: w["top"]):

        if not groups or abs(
            word["top"] - groups[-1][0]
        ) > 1.3:

            groups.append([word["top"], [word]])

        else:
            groups[-1][1].append(word)

    return [
        (
            y,
            sorted(group, key=lambda w: w["x0"])
        )
        for y, group in groups
    ]

matrix_records = []
matrix_reports = []
issues = []

print("\n========== OFFICIAL SEAT MATRIX EXTRACTION ==========")

for quota, source in sources.items():

    path = out / ("KEA-2025-" + quota + ".pdf")

    request = urllib.request.Request(
        source["url"],
        headers={"User-Agent": "Mozilla/5.0"}
    )

    with urllib.request.urlopen(
        request, timeout=30
    ) as response:

        raw = response.read(20 * 1024 * 1024 + 1)
        final_url = response.geturl()

    assert raw.startswith(b"%PDF-")
    assert len(raw) <= 20 * 1024 * 1024

    path.write_bytes(raw)
    sha_value = sha(path)

    college = None
    college_name = None

    rows = []
    source_issues = []

    with pdfplumber.open(path) as pdf:

        assert len(pdf.pages) == 8

        for page_no, page in enumerate(pdf.pages, 1):

            words = page.extract_words(
                x_tolerance=0.5,
                y_tolerance=1.3
            )

            # These seat matrices use three separate
            # vertical panels on each physical page.
            boundaries = [
                0,
                page.width * 0.324,
                page.width * 0.635,
                page.width
            ]

            before = len(rows)

            for panel in range(3):

                left = boundaries[panel]
                right = boundaries[panel + 1]

                panel_words = [
                    w for w in words
                    if left <= w["x0"] < right
                ]

                for y, group in lines(panel_words):

                    tokens = [w["text"] for w in group]

                    if not tokens:
                        continue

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

                    code = tokens[0]

                    if not re.fullmatch(
                        r"[A-Z]{2}", code
                    ):
                        continue

                    numeric = tokens[1:]

                    if len(numeric) < 10:
                        continue

                    if not all(
                        re.fullmatch(r"\d+", v)
                        for v in numeric
                    ):
                        continue

                    if (
                        len(numeric)
                        != source["expected_numeric_columns"]
                    ):

                        source_issues.append({
                            "page": page_no,
                            "panel": panel + 1,
                            "reason": "COLUMN_COUNT_MISMATCH",
                            "text": text
                        })

                        continue

                    values = list(map(int, numeric))

                    if sum(values[:-1]) != values[-1]:

                        source_issues.append({
                            "page": page_no,
                            "panel": panel + 1,
                            "reason": "ROW_TOTAL_MISMATCH",
                            "text": text
                        })

                        continue

                    if not college:

                        source_issues.append({
                            "page": page_no,
                            "panel": panel + 1,
                            "reason": "COLLEGE_UNRESOLVED",
                            "text": text
                        })

                        continue

                    rows.append({
                        "quota": quota,
                        "college_code": college,
                        "college_name": college_name,
                        "course_code": code,
                        "seats": values[-1],
                        "page": page_no,
                        "panel": panel + 1,
                        "y": round(y, 2),
                        "source_sha256": sha_value
                    })

            print(
                quota,
                "| PAGE:", page_no,
                "| PROGRAMMES:", len(rows) - before,
                flush=True
            )

            page.close()

    observed = sum(row["seats"] for row in rows)

    duplicate_pairs = [
        list(key)
        for key, count in Counter(
            (r["college_code"], r["course_code"])
            for r in rows
        ).items()
        if count > 1
    ]

    anchor_codes = sorted({
        row["course_code"] for row in rows
        if row["college_code"] == "E001"
    })

    anchor_pass = {
        "AD", "CE", "CS", "EC", "EE", "IE", "ME"
    }.issubset(anchor_codes)

    valid = (
        observed == source["expected_seats"]
        and not source_issues
        and not duplicate_pairs
        and anchor_pass
    )

    report = {
        "quota": quota,
        "source_url": source["url"],
        "final_url": final_url,
        "sha256": sha(path),
        "programme_rows": len(rows),
        "expected_seats": source["expected_seats"],
        "observed_seats": observed,
        "E001_codes": anchor_codes,
        "anchor_pass": anchor_pass,
        "duplicate_pairs": duplicate_pairs,
        "issues": source_issues,
        "status": "PASS" if valid else "NEEDS_REVIEW"
    }

    matrix_reports.append(report)
    matrix_records.extend(rows)

    print("MATRIX_RESULT:", json.dumps(report))

save("seat-matrix-records.json", matrix_records)
save("seat-matrix-audit.json", matrix_reports)

matrix_pass = all(
    row["status"] == "PASS"
    for row in matrix_reports
)

print("SEAT_MATRIX_AUDIT:", "PASS" if matrix_pass else "NEEDS_REVIEW")

# Only use audited matrices to propose mappings.

college_codes = defaultdict(set)

if matrix_pass:

    for row in matrix_records:

        if row["seats"] > 0:

            college_codes[
                row["college_code"]
            ].add(row["course_code"])

updated = []

for programme in registry:

    row = dict(programme)

    available = college_codes.get(
        row["college_code"], set()
    )

    exact = set(row["bulletin_exact_codes"])

    # A degree prefix can explain a description
    # difference, but it must not silently approve it.

    aliases = set()

    for variant in row["label_variants"]:

        key = normalize(variant)

        aliases.update(
            reference_by_name.get(key, set())
        )

        for prefix in ("btechin", "btech"):

            if key.startswith(prefix):

                aliases.update(
                    reference_by_name.get(
                        key[len(prefix):], set()
                    )
                )

    possible = exact & available
    alias_possible = aliases & available

    if not matrix_pass:

        status = "MATRIX_AUDIT_REQUIRED"
        proposed = None

    elif len(exact) == 1 and len(possible) == 1:

        status = "BULLETIN_AND_MATRIX_MATCH"
        proposed = next(iter(possible))

    elif len(exact) > 1 and len(possible) == 1:

        status = "MATRIX_DISAMBIGUATION_CANDIDATE"
        proposed = next(iter(possible))

    elif not exact and len(alias_possible) == 1:

        status = "DEGREE_ALIAS_CANDIDATE"
        proposed = next(iter(alias_possible))

    elif exact or aliases:

        status = "COLLEGE_CODE_REVIEW_REQUIRED"
        proposed = None

    else:

        status = "COURSE_ALIAS_REVIEW_REQUIRED"
        proposed = None

    row.update({
        "seat_matrix_codes": sorted(available),
        "seat_matrix_exact_candidates": sorted(possible),
        "seat_matrix_alias_candidates": sorted(alias_possible),
        "proposed_kea_code": proposed,
        "official_kea_code": None,
        "crosswalk_status": status,
        "approved": False
    })

    updated.append(row)

# Detect two different programme identities being
# assigned the same college/course-code pair.

pairs = defaultdict(list)

for row in updated:

    if row["proposed_kea_code"]:

        pairs[(
            row["college_code"],
            row["proposed_kea_code"]
        )].append(row)

collisions = []

for pair, rows in pairs.items():

    if len(rows) > 1:

        collisions.append({
            "college_code": pair[0],
            "course_code": pair[1],
            "labels": [r["course_label"] for r in rows]
        })

        for row in rows:

            row["proposed_kea_code"] = None
            row["crosswalk_status"] = (
                "COLLEGE_COURSE_COLLISION"
            )

save("2025-programme-crosswalk.json", updated)
save("mapping-collisions.json", collisions)

status_counts = Counter()
record_counts = Counter()
unresolved = defaultdict(int)

for row in updated:

    status = row["crosswalk_status"]

    status_counts[status] += 1
    record_counts[status] += row["records"]

    if not row["proposed_kea_code"]:

        unresolved[
            row["course_label"]
        ] += row["records"]

save("unresolved-course-labels.json", dict(unresolved))

for name, count in sorted(
    unresolved.items(),
    key=lambda item: -item[1]
)[:25]:

    print("UNRESOLVED:", name, "| RECORDS:", count)

unchanged = all(
    sha(path) == digest
    for path, digest in locks.items()
)

assert unchanged

summary = {
    "seat_matrix_audit": (
        "PASS" if matrix_pass else "NEEDS_REVIEW"
    ),
    "matrix_programme_rows": len(matrix_records),
    "cutoff_programmes": len(updated),
    "cutoff_records": sum(r["records"] for r in updated),
    "programme_status_counts": dict(status_counts),
    "record_status_counts": dict(record_counts),
    "proposed_programmes": sum(
        bool(r["proposed_kea_code"])
        for r in updated
    ),
    "proposed_records": sum(
        r["records"] for r in updated
        if r["proposed_kea_code"]
    ),
    "mapping_collisions": len(collisions),
    "unresolved_labels": len(unresolved),
    "official_codes_approved": 0,
    "original_registry_unchanged": unchanged,
    "database_writes": 0,
    "publication": "NONE"
}

save("summary.json", summary)

print("\n========== SEAT CROSSWALK SUMMARY ==========")

for key, value in summary.items():
    print(key.upper() + ":", value)

print("REPORT_DIRECTORY:", out)

if not matrix_pass:
    sys.exit(1)