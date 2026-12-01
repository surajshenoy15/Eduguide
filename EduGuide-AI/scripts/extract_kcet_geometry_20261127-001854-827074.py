import sys
import re
import csv
import json
import hashlib
import statistics

from pathlib import Path
from decimal import Decimal
from datetime import datetime, timezone
from collections import Counter

import fitz

ROOT = Path(sys.argv[1])
VERIFY = ROOT / "data/verification"

STAMP = datetime.now(timezone.utc).strftime(
    "%Y%m%d-%H%M%S-%f"
)

OUT = VERIFY / ("kcet-geometry-v2-" + STAMP)
OUT.mkdir()

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

# Existing source identities established in earlier audits.

originals = {
    "2022-R1-HK": "844b99d78bcd",
    "2022-R2-GENERAL": "b86e42cf7f74",
    "2022-R3-HK": "a24ed3de844b",
    "2023-R1-HK": "45e566c732fb",
    "2023-R2-GENERAL": "0e03e82ad99e",
    "2023-R3-GENERAL": "16a386f858d5",
    "2024-R2-GENERAL": "043cc7151745",
    "2024-R3-HK": "974b4dad82f4",
    "2025-R1-GENERAL": "c19cd85b329f",
    "2025-R1-HK": "c994cd7b6873",
    "2025-R2-GENERAL": "1a62acbf1467",
    "2025-R3-GENERAL": "7e3a53e06183",
    "2025-R3-HK": "cc7294fe5b0b",
}

locked = {
    p: sha(p)
    for p in (ROOT / "data/pdfs").rglob("*.pdf")
}

manifest = {}

for slot, prefix in originals.items():

    matches = [
        p for p, h in locked.items()
        if h.startswith(prefix)
    ]

    if not matches:
        raise RuntimeError(
            "Original source missing: " + slot
        )

    assert len({locked[p] for p in matches}) == 1

    p = sorted(matches)[0]

    manifest[slot] = {
        "path": str(p),
        "sha256": locked[p],
        "provenance": "EXISTING_SOURCE"
    }

identity = json.loads(
    (VERIFY / (
        "kcet-recovered-identity-"
        "20261126-184648-718385.json"
    )).read_text(encoding="utf-8")
)

groups = {}

for row in identity["results"]:

    slot = row["slot"].replace("-FINAL", "")

    groups.setdefault(slot, []).append(row)

for slot, rows in groups.items():

    assert len({r["sha256"] for r in rows}) == 1

    selected = sorted(
        rows,
        key=lambda r: (
            not r["official_host"], r["file"]
        )
    )[0]

    p = Path(selected["file"])

    assert sha(p) == selected["sha256"]

    locked[p] = selected["sha256"]

    manifest[slot] = {
        "path": str(p),
        "sha256": selected["sha256"],
        "provenance": (
            "KEA_DIRECT" if selected["official_host"]
            else "MIRROR"
        )
    }

expected = {
    f"{year}-R{round_no}-{quota}"
    for year in range(2022, 2026)
    for round_no in (1, 2, 3)
    for quota in ("GENERAL", "HK")
}

assert set(manifest) == expected
assert len({m["sha256"] for m in manifest.values()}) == 24

manifest["2023-R1-HK"]["warning"] = (
    "Original title says GENERAL; physical HK headers "
    "previously identified. Provenance review required."
)

manifest["2024-R1-HK"]["warning"] = (
    "Replacement mirror with matching allotment date; "
    "final publication provenance requires review."
)

(OUT / "source-manifest.json").write_text(
    json.dumps(manifest, indent=2),
    encoding="utf-8"
)

print("SOURCE_MANIFEST: 24/24", flush=True)

GENERAL = [
    "1G", "1K", "1R",
    "2AG", "2AK", "2AR",
    "2BG", "2BK", "2BR",
    "3AG", "3AK", "3AR",
    "3BG", "3BK", "3BR",
    "GM", "GMK", "GMR",
    "SCG", "SCK", "SCR",
    "STG", "STK", "STR"
]

HK = [
    "1H", "1KH", "1RH",
    "2AH", "2AKH", "2ARH",
    "2BH", "2BKH", "2BRH",
    "3AH", "3AKH", "3ARH",
    "3BH", "3BKH", "3BRH",
    "GMH", "GMKH", "GMRH",
    "SCH", "SCKH", "SCRH",
    "STH", "STKH", "STRH"
]

RANK = re.compile(r"^\d+(?:\.[05])?$")

COLLEGE = re.compile(
    r"^(?:College:\s*|\d+\s+)?"
    r"(E\d{3,4})\b\s*(.*)",
    re.I
)

META = re.compile(
    r"^(?:KARNATAKA EXAMINATIONS|"
    r"ENGINEERING CUTOFF|NON-INTERACTIVE|"
    r"UGCET|SEAT TYPE|PAGE\s*:?\s*\d|"
    r"\d{2}-[A-Z]{3}-\d{2,4}|COURSE NAME)",
    re.I
)

FIELDS = [
    "exam", "year", "round", "quota",
    "college_code", "college",
    "branch_code", "branch", "category",
    "closing_rank", "source_sha256",
    "source_page", "source_y",
    "geometry_method", "scope"
]

def clustered(items, coordinate, tolerance=1.7):

    groups = []

    for item in sorted(items, key=coordinate):

        y = coordinate(item)

        if not groups or abs(y - groups[-1][0]) > tolerance:
            groups.append([y, [item]])
        else:
            groups[-1][1].append(item)

    return groups

def chars_text(chars):

    ordered = sorted(
        chars, key=lambda c: c["bbox"][0]
    )

    output = []
    previous = None

    for c in ordered:

        x0, _, x1, _ = c["bbox"]

        if previous is not None and x0 - previous > 1.6:
            output.append(" ")

        output.append(c["c"])
        previous = x1

    return "".join(output).strip()

def page_characters(page):

    chars = []

    for block in page.get_text("rawdict")["blocks"]:

        for line in block.get("lines", []):

            for span in line["spans"]:

                chars.extend(
                    c for c in span["chars"]
                    if c["c"].strip()
                )

    return chars

def cy(c):

    return (
        c["bbox"][1] + c["bbox"][3]
    ) / 2

def cx(c):

    return (
        c["bbox"][0] + c["bbox"][2]
    ) / 2

def word_y(w):

    return (w[1] + w[3]) / 2

def category_headers(page, quota):

    base = set(HK if quota == "HK" else GENERAL)

    allowed = base | (
        {"GMPH"} if quota == "HK"
        else {"GMP", "NRI", "OPN", "OTH"}
    )

    headers = []

    for y, words in clustered(
        page.get_text("words"), word_y
    ):

        matches = sorted(
            [
                w for w in words
                if w[4].upper() in allowed
            ],
            key=lambda w: w[0]
        )

        codes = [w[4].upper() for w in matches]

        if not base.issubset(codes):
            continue

        if len(codes) != len(set(codes)):
            continue

        centers = [
            (w[0] + w[2]) / 2
            for w in matches
        ]

        if any(
            b <= a for a, b in
            zip(centers, centers[1:])
        ):
            continue

        headers.append({
            "y": y,
            "codes": codes,
            "centers": centers
        })

    return headers

def grids(centers):

    step = statistics.median(
        b - a for a, b in zip(
            centers, centers[1:]
        )
    )

    midpoints = [
        centers[0] - step / 2
    ] + [
        (a + b) / 2
        for a, b in zip(
            centers, centers[1:]
        )
    ]

    # Independent small boundary shifts expose
    # ambiguous right-aligned numeric cells.

    return [
        (
            f"header-grid-{shift:+.2f}",
            [
                x + step * shift
                for x in midpoints
            ]
        )
        for shift in (0, -0.15, 0.15)
    ]

def decode_row(chars, bounds):

    left = []
    cells = [[] for _ in bounds]

    for c in chars:

        x = cx(c)

        if x < bounds[0]:
            left.append(c)
            continue

        index = len(bounds) - 1

        for i in range(len(bounds) - 1):

            if bounds[i] <= x < bounds[i + 1]:
                index = i
                break

        cells[index].append(c)

    values = []

    for cell in cells:

        text = chars_text(cell)

        text = (
            text.replace(" ", "")
                .replace("\u2013", "-")
                .replace("\u2014", "-")
        )

        if text in ("-", "--"):
            values.append(None)
            continue

        if not RANK.fullmatch(text):
            return None

        value = Decimal(text)

        if not Decimal(1) <= value <= Decimal(5000000):
            return None

        values.append(str(value))

    label = chars_text(left)

    if not label:
        return None

    return label, tuple(values)

def extract(slot, source):

    year, round_name, quota = slot.split("-")

    year = int(year)
    round_no = int(round_name[1:])

    rows = []
    issues = []
    counts = Counter()
    page_stats = []

    college_code = None
    college_name = None
    pending = None

    def flush():

        nonlocal pending

        if pending is None:
            return

        for row in pending:
            rows.append(row)

        pending = None

    def issue(page, y, reason, text):

        issues.append({
            "page": page,
            "y": round(y, 2),
            "reason": reason,
            "text": text[:600]
        })

        counts["review_issues"] += 1

    with fitz.open(source["path"]) as doc:

        for page_index, page in enumerate(doc, 1):

            before = len(rows)
            flush()

            headers = category_headers(page, quota)

            if not headers:

                issue(
                    page_index, 0,
                    "NO_CATEGORY_HEADER",
                    page.get_text()[:300]
                )

                continue

            counts["pages_with_headers"] += 1

            header = None

            char_rows = clustered(
                page_characters(page), cy
            )

            for y, chars in char_rows:

                text = chars_text(chars)

                if not text:
                    continue

                match = COLLEGE.match(text)

                if match:

                    flush()

                    college_code = match.group(1).upper()
                    college_name = match.group(2).strip()

                    continue

                matched_headers = [
                    h for h in headers
                    if abs(h["y"] - y) <= 3
                ]

                if matched_headers:

                    header = matched_headers[0]
                    continue

                if META.match(text):
                    continue

                if header is None:

                    if len(re.findall(r"\d{3,}|--", text)) >= 3:

                        issue(
                            page_index, y,
                            "RANK_LINE_BEFORE_HEADER",
                            text
                        )

                    continue

                candidates = grids(header["centers"])

                first_boundary = min(
                    bounds[0]
                    for _, bounds in candidates
                )

                right_chars = [
                    c for c in chars
                    if cx(c) >= first_boundary
                ]

                right_text = chars_text(right_chars)

                if not right_text:

                    if pending and re.search(
                        r"[A-Za-z]", text
                    ):

                        for row in pending:
                            row["branch"] += " " + text

                    continue

                if not re.search(r"\d|--", right_text):
                    continue

                decoded = []

                for method, bounds in candidates:

                    result = decode_row(chars, bounds)

                    if result is not None:
                        decoded.append((method, result))

                distinct = {
                    result for _, result in decoded
                }

                if len(distinct) != 1:

                    flush()

                    issue(
                        page_index, y,
                        "AMBIGUOUS_GRID" if distinct
                        else "UNPARSED_RANK_ROW",
                        text
                    )

                    continue

                if not college_code:

                    issue(
                        page_index, y,
                        "COLLEGE_IDENTITY_MISSING",
                        text
                    )

                    continue

                flush()

                method, (label, values) = decoded[0]

                if year < 2025:

                    course = re.match(
                        r"^([A-Z][A-Z0-9]{1,5})\s+(.+)$",
                        label
                    )

                    if not course:

                        issue(
                            page_index, y,
                            "COURSE_CODE_UNRESOLVED",
                            label
                        )

                        continue

                    branch_code, branch = course.groups()

                else:

                    # Do not invent official course codes.
                    branch_code = ""
                    branch = label

                scope = (
                    "NON_ENGINEERING_REVIEW"
                    if branch_code == "AR"
                    or "ARCHITECTURE" in branch.upper()
                    else "ENGINEERING_CANDIDATE"
                )

                pending = []

                counts["course_rows"] += 1
                counts["empty_cells"] += values.count(None)

                for category, value in zip(
                    header["codes"], values
                ):

                    if value is None:
                        continue

                    counts["numeric_cells"] += 1

                    if Decimal(value) % 1:

                        counts["fractional_ranks"] += 1

                    pending.append({
                        "exam": "KCET",
                        "year": year,
                        "round": round_no,
                        "quota": quota,
                        "college_code": college_code,
                        "college": college_name,
                        "branch_code": branch_code,
                        "branch": branch,
                        "category": category,
                        "closing_rank": value,
                        "source_sha256": source["sha256"],
                        "source_page": page_index,
                        "source_y": round(y, 2),
                        "geometry_method": method,
                        "scope": scope
                    })

            flush()

            page_stats.append({
                "page": page_index,
                "candidate_ranks": len(rows) - before,
                "category_headers": len(headers)
            })

            if page_index % 25 == 0:

                print(
                    slot,
                    "| PAGE:", page_index,
                    "/", len(doc),
                    "| RANKS:", len(rows),
                    flush=True
                )

        page_count = len(doc)

    keys = Counter(
        (
            r["college_code"],
            r["branch_code"] or r["branch"].casefold(),
            r["category"]
        )
        for r in rows
    )

    duplicate_keys = sum(
        n > 1 for n in keys.values()
    )

    csv_path = OUT / (slot + ".csv")

    with csv_path.open(
        "x", newline="", encoding="utf-8"
    ) as f:

        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    review_path = OUT / (slot + "-review.json")

    review_path.write_text(
        json.dumps({
            "source": source,
            "issues": issues,
            "page_stats": page_stats
        }, indent=2),
        encoding="utf-8"
    )

    return {
        "slot": slot,
        "pages": page_count,
        "pages_with_headers": counts["pages_with_headers"],
        "records": len(rows),
        "fractional_ranks": counts["fractional_ranks"],
        "review_issues": len(issues),
        "duplicate_keys": duplicate_keys,
        "unresolved_branch_codes": sum(
            not r["branch_code"] for r in rows
        ),
        "non_engineering_records": sum(
            r["scope"] != "ENGINEERING_CANDIDATE"
            for r in rows
        ),
        "csv": str(csv_path),
        "csv_sha256": sha(csv_path),
        "status": "CANDIDATE_ONLY"
    }

results = []

for slot, source in sorted(manifest.items()):

    result = extract(slot, source)

    results.append(result)

    print(
        "DATASET:", slot,
        "| RECORDS:", result["records"],
        "| FRACTIONAL:", result["fractional_ranks"],
        "| REVIEW:", result["review_issues"],
        "| DUPLICATES:", result["duplicate_keys"],
        flush=True
    )

    # Save progress after every dataset.

    (OUT / "progress.json").write_text(
        json.dumps(results, indent=2),
        encoding="utf-8"
    )

unchanged = all(
    p.exists() and sha(p) == digest
    for p, digest in locked.items()
)

summary = {
    "datasets_processed": len(results),
    "candidate_records": sum(
        r["records"] for r in results
    ),
    "fractional_ranks": sum(
        r["fractional_ranks"] for r in results
    ),
    "review_issues": sum(
        r["review_issues"] for r in results
    ),
    "duplicate_keys": sum(
        r["duplicate_keys"] for r in results
    ),
    "unresolved_branch_codes": sum(
        r["unresolved_branch_codes"] for r in results
    ),
    "sources_unchanged": unchanged,
    "results": results,
    "database_writes": 0,
    "publication": "NONE",
    "status": "EXTRACTION_PREVIEW_ONLY"
}

report = OUT / "summary.json"

report.write_text(
    json.dumps(summary, indent=2),
    encoding="utf-8"
)

print("\n========== KCET EXTRACTION SUMMARY ==========")

for key, value in summary.items():

    if key != "results":
        print(key.upper() + ":", value)

print("SUMMARY_JSON:", report)

assert unchanged
assert len(results) == 24