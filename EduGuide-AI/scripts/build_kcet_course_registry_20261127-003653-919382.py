import sys
import re
import csv
import json
import hashlib
import urllib.request

from pathlib import Path
from collections import Counter, defaultdict
from datetime import datetime, timezone

import pdfplumber

ROOT = Path(sys.argv[1])
VERIFY = ROOT / "data/verification"

SOURCE = VERIFY / "kcet-numeric-final-v1-20261126-190457-752199"

STAMP = datetime.now(timezone.utc).strftime(
    "%Y%m%d-%H%M%S-%f"
)

OUT = VERIFY / ("kcet-course-registry-v1-" + STAMP)
OUT.mkdir()

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def load(path):
    return json.loads(path.read_text(encoding="utf-8"))

def save(name, obj):
    with (OUT / name).open("x", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=True)

def clean(text):
    return " ".join((text or "").split())

def compact(text):
    return re.sub(r"\s+", "", text.casefold())

def normalized(text):

    text = text.casefold()
    text = text.replace("&", " and ")

    text = re.sub(
        r"\bengg\b", "engineering", text
    )

    text = text.replace(
        "computers science", "computer science"
    )

    return re.sub(r"[^a-z0-9]", "", text)

def internal_id(college, label):

    value = "KCET|2025|" + college + "|" + compact(label)

    return "KCET-P-" + hashlib.sha256(
        value.encode("utf-8")
    ).hexdigest()[:24]

summary = load(SOURCE / "summary.json")
manifest = load(SOURCE / "candidate-manifest.json")

assert summary["saved_table_numeric_audit"] == "PASS"
assert summary["total_candidate_records"] == 206216
assert len(manifest) == 24

print("NUMERICAL_EVIDENCE: PASS")

# Obtain the published KEA bulletin from an identified mirror.
# Preserve provenance; do not describe mirror hosting as direct KEA.

url = (
    "https://beadmission.com/pdf/notifications/"
    "kea-ugcet-nformation-bulletin-2025.pdf"
)

pdf_path = OUT / "KEA-UGCET-2025-bulletin-mirror.pdf"

request = urllib.request.Request(
    url,
    headers={"User-Agent": "Mozilla/5.0"}
)

with urllib.request.urlopen(request, timeout=30) as response:

    raw = response.read(25 * 1024 * 1024 + 1)

    final_url = response.geturl()

assert raw.startswith(b"%PDF-")
assert len(raw) <= 25 * 1024 * 1024

pdf_path.write_bytes(raw)

print("BULLETIN_DOWNLOADED:", pdf_path.name)
print("BULLETIN_SHA256:", sha(pdf_path))

reference = defaultdict(set)
reference_evidence = []

with pdfplumber.open(pdf_path) as pdf:

    assert len(pdf.pages) >= 8

    page7 = pdf.pages[6]

    assert "Engineering Course codes" in (
        page7.extract_text() or ""
    )

    for page_index in (6, 7):

        page = pdf.pages[page_index]

        tables = sorted(
            page.find_tables(),
            key=lambda table: table.bbox[1]
        )

        candidates = []

        for table in tables:

            matrix = table.extract()

            pairs = []

            for row in matrix:

                cells = [
                    clean(value) for value in row
                    if clean(value)
                ]

                for i in range(len(cells) - 1):

                    code = cells[i]

                    name = cells[i + 1]

                    if (
                        re.fullmatch(r"[A-Z]{2}", code)
                        and len(name) >= 5
                        and not re.fullmatch(
                            r"[A-Z]{2}", name
                        )
                    ):

                        pairs.append((code, name))

            candidates.append(pairs)

        if not candidates:
            raise RuntimeError("Bulletin table missing")

        # The engineering table is the largest code
        # table on each of these two pages.

        selected = max(candidates, key=len)

        if len(selected) < 30:
            raise RuntimeError(
                "Insufficient engineering course pairs"
            )

        for code, name in selected:

            reference[code].add(name)

            reference_evidence.append({
                "code": code,
                "name": name,
                "pdf_page": page_index + 1
            })

        print(
            "BULLETIN_PAGE:", page_index + 1,
            "| COURSE_PAIRS:", len(selected)
        )

anchors = {
    "AD": "Artificial Intelligence And Data Science",
    "AI": "Artificial Intelligence and Machine Learning",
    "CE": "Civil Engineering",
    "ME": "Mechanical Engineering",
    "CK": "Civil Engineering (Kannada Medium)"
}

for code, name in anchors.items():

    assert normalized(name) in {
        normalized(v)
        for v in reference[code]
    }, "Bulletin anchor mismatch: " + code

assert len(reference) >= 90

print("BULLETIN_REFERENCE_ANCHORS: PASS")
print("REFERENCE_CODES:", len(reference))

save("bulletin-course-reference.json", {
    "source_url": url,
    "final_url": final_url,
    "source_sha256": sha(pdf_path),
    "provenance": "KEA_DOCUMENT_MIRROR",
    "entries": reference_evidence
})

# Load only the reconciled candidate inventory.

locks = {}
historical_codes = defaultdict(set)
historical_names = defaultdict(set)
historical_exact = defaultdict(set)

programmes = defaultdict(list)

total = 0

for slot, item in sorted(manifest.items()):

    path = Path(item["csv"])

    assert sha(path) == item["sha256"]

    locks[path] = item["sha256"]

    count = 0

    with path.open(
        encoding="utf-8-sig", newline=""
    ) as f:

        for row in csv.DictReader(f):

            count += 1

            college = row["college_code"]
            branch = row["branch"]
            code = row["branch_code"].upper()

            if row["year"] != "2025":

                if code:

                    historical_codes[college].add(code)

                    historical_names[
                        (college, code)
                    ].add(branch)

                    historical_exact[
                        (college, normalized(branch))
                    ].add(code)

                continue

            key = (college, compact(branch))

            programmes[key].append({
                "slot": slot,
                "college": row["college"],
                "branch": branch,
                "raw_course": row["raw_course"],
                "category": row["category"],
                "rank": row["closing_rank"],
                "page": row["source_page"],
                "table": row["table_index"],
                "row": row["row_index"],
                "column": row["column_index"],
                "source_sha256": row["source_sha256"]
            })

    assert count == item["records"]

    total += count

assert total == 206216

reference_by_name = defaultdict(set)

for code, names in reference.items():

    for name in names:

        reference_by_name[
            normalized(name)
        ].add(code)

registry = []
record_mapping = []
collisions = []

print("\n========== COURSE REGISTRY ==========")

for (college, key), rows in sorted(programmes.items()):

    labels = Counter(
        row["branch"] for row in rows
    )

    label = labels.most_common(1)[0][0]

    pid = internal_id(college, label)

    exact_codes = set()

    for variant in labels:

        exact_codes.update(
            reference_by_name.get(
                normalized(variant), set()
            )
        )

    same_college_codes = (
        exact_codes
        & historical_codes.get(college, set())
    )

    old_exact = set()

    for variant in labels:

        old_exact.update(
            historical_exact.get(
                (college, normalized(variant)),
                set()
            )
        )

    if len(exact_codes) == 1:

        status = "BULLETIN_NAME_MATCH_CANDIDATE"

        proposed = next(iter(exact_codes))

    elif len(exact_codes) > 1:

        status = "MULTIPLE_BULLETIN_CODES"

        proposed = None

    else:

        status = "COURSE_ALIAS_REVIEW_REQUIRED"

        proposed = None

    # Detect whether normalization would combine
    # separate programmes within one dataset.

    physical_rows = defaultdict(set)

    for row in rows:

        physical_rows[row["slot"]].add((
            row["page"],
            row["table"],
            row["row"]
        ))

    conflicting_slots = [
        slot for slot, positions in physical_rows.items()
        if len(positions) > 1
    ]

    if conflicting_slots:

        status = "PHYSICAL_PROGRAMME_COLLISION"
        proposed = None

        collisions.append({
            "programme_id": pid,
            "college_code": college,
            "labels": dict(labels),
            "slots": conflicting_slots
        })

    registry.append({
        "programme_id": pid,
        "college_code": college,
        "college_names": sorted({
            row["college"] for row in rows
        }),
        "course_label": label,
        "label_variants": dict(labels),
        "records": len(rows),
        "bulletin_exact_codes": sorted(exact_codes),
        "same_college_historical_codes": sorted(
            same_college_codes
        ),
        "same_college_exact_historical_names": sorted(
            old_exact
        ),
        "proposed_kea_code": proposed,
        "official_kea_code": None,
        "status": status,
        "approved": False
    })

    # Never change the original cutoff records.
    # Maintain a separate source-linked identity map.

    for row in rows:

        record_mapping.append({
            "programme_id": pid,
            "slot": row["slot"],
            "source_sha256": row["source_sha256"],
            "page": row["page"],
            "table": row["table"],
            "row": row["row"],
            "column": row["column"],
            "category": row["category"],
            "closing_rank": row["rank"],
            "identity_status": status
        })

assert len(record_mapping) == 55940

assert len({
    row["programme_id"] for row in registry
}) == len(registry)

assert len({
    (
        row["slot"], row["page"],
        row["table"], row["row"],
        row["column"]
    )
    for row in record_mapping
}) == len(record_mapping)

save("2025-programme-registry.json", registry)
save("programme-collisions.json", collisions)

with (OUT / "2025-record-identity-map.jsonl").open(
    "x", encoding="utf-8"
) as f:

    for row in record_mapping:
        f.write(json.dumps(row) + "\n")

status_counts = Counter(
    row["status"] for row in registry
)

record_counts = Counter()

for row in registry:

    record_counts[row["status"]] += row["records"]

# Collect unresolved names together instead of
# printing thousands of college-specific entries.

unresolved = defaultdict(Counter)

for row in registry:

    if row["proposed_kea_code"] is None:

        unresolved[
            row["course_label"]
        ][row["status"]] += row["records"]

save("unresolved-course-labels.json", {
    name: dict(counts)
    for name, counts in sorted(unresolved.items())
})

for name, counts in sorted(unresolved.items()):

    print(
        "UNRESOLVED:", name,
        "| RECORDS:", sum(counts.values())
    )

unchanged = all(
    sha(path) == digest
    for path, digest in locks.items()
)

assert unchanged

final = {
    "historical_records_checked": total,
    "2025_records_linked": len(record_mapping),
    "college_programmes": len(registry),
    "reference_course_codes": len(reference),
    "programme_status_counts": dict(status_counts),
    "record_status_counts": dict(record_counts),
    "physical_programme_collisions": len(collisions),
    "unresolved_course_labels": len(unresolved),
    "official_codes_automatically_approved": 0,
    "original_candidates_unchanged": unchanged,
    "database_writes": 0,
    "publication": "NONE"
}

save("summary.json", final)

print("\n========== COURSE REGISTRY SUMMARY ==========")

for key, value in final.items():
    print(key.upper() + ":", value)

print("REPORT_DIRECTORY:", OUT)