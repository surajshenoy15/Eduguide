import sys
import re
import csv
import json
import hashlib

from pathlib import Path
from decimal import Decimal
from datetime import datetime, timezone
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed

import pdfplumber

GENERAL = """
1G 1K 1R 2AG 2AK 2AR 2BG 2BK 2BR
3AG 3AK 3AR 3BG 3BK 3BR GM GMK GMR
SCG SCK SCR STG STK STR
""".split()

HK = """
1H 1KH 1RH 2AH 2AKH 2ARH 2BH 2BKH 2BRH
3AH 3AKH 3ARH 3BH 3BKH 3BRH GMH GMKH GMRH
SCH SCKH SCRH STH STKH STRH
""".split()

SETTINGS = {
    "vertical_strategy": "lines",
    "horizontal_strategy": "lines",
    "snap_tolerance": 2,
    "join_tolerance": 2,
    "intersection_tolerance": 3
}

COLLEGE = re.compile(
    r"^(?:College:\s*|\d+\s+)?"
    r"(E\d{3,4})\b\s*(.*)",
    re.I
)

FIELDS = [
    "exam", "year", "round", "quota",
    "college_code", "college", "branch_code",
    "branch", "category", "closing_rank",
    "source_sha256", "source_page",
    "table_index", "row_index", "column_index",
    "raw_rank", "raw_course", "scope"
]

def sha(path):
    return hashlib.sha256(
        Path(path).read_bytes()
    ).hexdigest()

def normalize(text):
    return " ".join((text or "").split())

def parse_rank(raw):

    text = (raw or "").strip()

    if text in ("--", "-", "\u2013", "\u2014"):
        return None

    # Repair only a decimal explicitly wrapped
    # across lines within the same physical cell.

    text = re.sub(
        r"(?<=\.)\s+(?=\d)", "", text
    )

    text = re.sub(
        r"(?<=\d)\s+(?=\.)", "", text
    )

    if not re.fullmatch(
        r"\d+(?:\.\d+)?", text
    ):
        raise ValueError("Invalid numeric cell")

    rank = Decimal(text)

    if not Decimal(1) <= rank <= Decimal(5000000):
        raise ValueError("Rank outside validation range")

    return rank


def page_lines(page):

    words = page.extract_words(
        x_tolerance=0.8,
        y_tolerance=2
    )

    groups = []

    for word in sorted(
        words, key=lambda w: w["top"]
    ):

        if (
            not groups
            or abs(
                word["top"] - groups[-1][0]
            ) > 2
        ):
            groups.append([
                word["top"], [word]
            ])

        else:
            groups[-1][1].append(word)

    return [
        (
            y,
            " ".join(
                w["text"]
                for w in sorted(
                    group, key=lambda w: w["x0"]
                )
            )
        )
        for y, group in groups
    ]


def extract(job):

    slot, source, out = job

    out = Path(out)

    year, rnd, quota = slot.split("-")

    year = int(year)
    rnd = int(rnd[1:])

    base = set(
        HK if quota == "HK" else GENERAL
    )

    allowed = base | (
        {"GMPH"} if quota == "HK"
        else {"GMP", "NRI", "OPN", "OTH"}
    )

    assert sha(source["path"]) == source["sha256"]

    rows = []
    issues = []
    page_stats = []
    counts = Counter()

    def flag(page, table, reason, **details):

        issues.append({
            "page": page,
            "table": table,
            "reason": reason,
            **details
        })

    raw_path = out / (slot + "-raw-tables.jsonl")

    with pdfplumber.open(source["path"]) as pdf, \
         raw_path.open("x", encoding="utf-8") as raw_file:

        page_count = len(pdf.pages)

        for page_no, page in enumerate(pdf.pages, 1):

            before = len(rows)

            lines = page_lines(page)

            college_headers = []

            for y, text in lines:

                match = COLLEGE.match(text)

                if match:
                    college_headers.append((
                        y,
                        match.group(1).upper(),
                        match.group(2).strip()
                    ))

            physical_headers = [
                y for y, text in lines
                if base.issubset(
                    set(text.upper().split())
                )
            ]

            tables = sorted(
                page.find_tables(SETTINGS),
                key=lambda t: t.bbox[1]
            )

            matched_headers = set()
            valid_tables = 0

            for table_no, table in enumerate(tables, 1):

                matrix = table.extract(
                    x_tolerance=1,
                    y_tolerance=2
                )

                raw_file.write(json.dumps({
                    "page": page_no,
                    "table": table_no,
                    "bbox": table.bbox,
                    "matrix": matrix
                }, ensure_ascii=False) + "\n")

                if not matrix:
                    continue

                header_index = None
                categories = None

                for index, row in enumerate(matrix):

                    codes = [
                        normalize(cell).upper()
                        for cell in row[1:]
                    ]

                    if (
                        base.issubset(codes)
                        and set(codes).issubset(allowed)
                        and len(codes) == len(set(codes))
                    ):
                        header_index = index
                        categories = codes
                        break

                if header_index is None:

                    flag(
                        page_no, table_no,
                        "TABLE_HEADER_UNRESOLVED",
                        sample=matrix[:2]
                    )

                    continue

                valid_tables += 1

                for i, y in enumerate(
                    physical_headers
                ):
                    if (
                        table.bbox[1] - 3
                        <= y
                        <= table.bbox[3]
                    ):
                        matched_headers.add(i)

                preceding = [
                    h for h in college_headers
                    if h[0] < table.bbox[1]
                ]

                if not preceding:

                    flag(
                        page_no, table_no,
                        "COLLEGE_HEADER_UNRESOLVED"
                    )

                    continue

                _, college_code, college_name = preceding[-1]

                for row_no, row in enumerate(
                    matrix[header_index + 1:],
                    header_index + 2
                ):

                    if not any(
                        normalize(c) for c in row
                    ):
                        continue

                    if len(row) != len(categories) + 1:

                        flag(
                            page_no, table_no,
                            "COLUMN_COUNT_MISMATCH",
                            row=row_no,
                            cells=row
                        )

                        continue

                    raw_course = row[0] or ""
                    label = normalize(raw_course)

                    if not label:

                        flag(
                            page_no, table_no,
                            "COURSE_NAME_MISSING",
                            row=row_no,
                            cells=row
                        )

                        continue

                    if year < 2025:

                        match = re.match(
                            r"^([A-Z][A-Z0-9]{1,5})"
                            r"\s+(.+)$",
                            label,
                            re.I
                        )

                        if match:

                            branch_code = (
                                match.group(1).upper()
                            )

                            branch = match.group(2)

                        else:

                            branch_code = ""
                            branch = label

                            flag(
                                page_no, table_no,
                                "COURSE_CODE_UNRESOLVED",
                                row=row_no,
                                course=label
                            )

                    else:

                        # Preserve official names.
                        # Do not fabricate branch codes.

                        branch_code = ""
                        branch = label

                    scope = (
                        "NON_ENGINEERING_REVIEW"
                        if branch_code == "AR"
                        or "ARCHITECTURE" in branch.upper()
                        else "ENGINEERING_CANDIDATE"
                    )

                    counts["course_rows"] += 1

                    for col, (category, raw) in enumerate(
                        zip(categories, row[1:]), 1
                    ):

                        counts["physical_rank_cells"] += 1

                        try:

                            rank = parse_rank(raw)

                        except ValueError:

                            counts["invalid_cells"] += 1

                            flag(
                                page_no, table_no,
                                "INVALID_RANK_CELL",
                                row=row_no,
                                category=category,
                                raw=raw
                            )

                            continue

                        if rank is None:

                            counts["dash_cells"] += 1
                            continue

                        counts["numeric_cells"] += 1

                        if rank % 1:

                            counts["fractional_ranks"] += 1

                        if rank * 2 != (
                            rank * 2
                        ).to_integral_value():

                            counts["non_half_ranks"] += 1

                        scale = max(
                            0,
                            -rank.normalize()
                                 .as_tuple().exponent
                        )

                        counts["maximum_decimal_scale"] = max(
                            counts["maximum_decimal_scale"],
                            scale
                        )

                        rows.append({
                            "exam": "KCET",
                            "year": year,
                            "round": rnd,
                            "quota": quota,
                            "college_code": college_code,
                            "college": college_name,
                            "branch_code": branch_code,
                            "branch": branch,
                            "category": category,
                            "closing_rank": format(rank, "f"),
                            "source_sha256": source["sha256"],
                            "source_page": page_no,
                            "table_index": table_no,
                            "row_index": row_no,
                            "column_index": col,
                            "raw_rank": raw,
                            "raw_course": raw_course,
                            "scope": scope
                        })

            if not valid_tables:

                flag(
                    page_no, None,
                    "NO_VALID_TABLE"
                )

            for i, y in enumerate(physical_headers):

                if i not in matched_headers:

                    flag(
                        page_no, None,
                        "UNMATCHED_PHYSICAL_HEADER",
                        y=y
                    )

            page_stats.append({
                "page": page_no,
                "tables": len(tables),
                "valid_tables": valid_tables,
                "physical_headers": len(physical_headers),
                "records": len(rows) - before
            })

            if page_no % 10 == 0:

                print(
                    slot,
                    "| PAGE", page_no, "/", page_count,
                    "| RECORDS:", len(rows),
                    flush=True
                )

            page.close()

    assert counts["numeric_cells"] == len(rows)

    assert counts["physical_rank_cells"] == (
        counts["numeric_cells"]
        + counts["dash_cells"]
        + counts["invalid_cells"]
    )

    duplicate_keys = Counter(
        (
            r["college_code"],
            r["branch_code"] or r["branch"].casefold(),
            r["category"]
        )
        for r in rows
    )

    duplicates = [
        {"key": key, "count": count}
        for key, count in duplicate_keys.items()
        if count > 1
    ]

    csv_path = out / (slot + ".csv")

    with csv_path.open(
        "x", newline="", encoding="utf-8"
    ) as f:

        writer = csv.DictWriter(
            f, fieldnames=FIELDS
        )

        writer.writeheader()
        writer.writerows(rows)

    review_path = out / (slot + "-review.json")

    review_path.write_text(
        json.dumps({
            "source": source,
            "issues": issues,
            "duplicate_keys": duplicates,
            "page_stats": page_stats,
            "counts": dict(counts)
        }, indent=2),
        encoding="utf-8"
    )

    assert sha(source["path"]) == source["sha256"]

    return {
        "slot": slot,
        "pages": page_count,
        "records": len(rows),
        "fractional_ranks": counts["fractional_ranks"],
        "non_half_ranks": counts["non_half_ranks"],
        "maximum_decimal_scale": counts["maximum_decimal_scale"],
        "review_issues": len(issues),
        "issues_by_reason": dict(Counter(
            issue["reason"] for issue in issues
        )),
        "duplicate_keys": len(duplicates),
        "unresolved_branch_codes": sum(
            not r["branch_code"] for r in rows
        ),
        "csv": str(csv_path),
        "csv_sha256": sha(csv_path),
        "raw_tables_sha256": sha(raw_path),
        "status": "CANDIDATE_ONLY"
    }


def main():

    root = Path(sys.argv[1])

    verify = root / "data/verification"

    previous = verify / (
        "kcet-geometry-v2-20261126-185016-515480"
    )

    manifest = json.loads(
        (previous / "source-manifest.json").read_text(
            encoding="utf-8"
        )
    )

    assert len(manifest) == 24

    stamp = datetime.now(timezone.utc).strftime(
        "%Y%m%d-%H%M%S-%f"
    )

    out = verify / ("kcet-physical-v3-" + stamp)

    out.mkdir()

    (out / "source-manifest.json").write_text(
        json.dumps(manifest, indent=2),
        encoding="utf-8"
    )

    results = []
    failures = []

    print("SOURCE_DATASETS: 24")
    print("PARALLEL_WORKERS: 3")
    print("OUTPUT:", out, flush=True)

    # Decimal preservation tests.

    assert parse_rank("19245.75") == Decimal("19245.75")
    assert parse_rank("248135.\n5") == Decimal("248135.5")
    assert parse_rank("--") is None

    print("DECIMAL_PARSER_TEST: PASS")

    with ProcessPoolExecutor(
        max_workers=3
    ) as pool:

        futures = {
            pool.submit(
                extract, (slot, source, out)
            ): slot
            for slot, source in manifest.items()
        }

        for future in as_completed(futures):

            slot = futures[future]

            try:

                result = future.result()

                results.append(result)

                print(
                    "COMPLETED:", slot,
                    "| RECORDS:", result["records"],
                    "| FRACTIONAL:", result["fractional_ranks"],
                    "| NON_HALF:", result["non_half_ranks"],
                    "| REVIEW:", result["review_issues"],
                    flush=True
                )

            except Exception as exc:

                failures.append({
                    "slot": slot,
                    "error": repr(exc)
                })

                print(
                    "FAILED:", slot, repr(exc),
                    flush=True
                )

            (out / "progress.json").write_text(
                json.dumps({
                    "completed": results,
                    "failures": failures
                }, indent=2),
                encoding="utf-8"
            )

    unchanged = all(
        sha(source["path"]) == source["sha256"]
        for source in manifest.values()
    )

    anchors = {
        "2022-R1-GENERAL": [
            ("E001", "CE", "2BR", "130565"),
            ("E001", "CE", "3AG", "56151")
        ],
        "2025-R2-GENERAL": [
            ("E001", "", "GM", "53340.5")
        ]
    }

    anchor_results = []

    for slot, checks in anchors.items():

        path = out / (slot + ".csv")

        if not path.exists():
            continue

        with path.open(
            encoding="utf-8", newline=""
        ) as f:
            records = list(csv.DictReader(f))

        for college, branch, category, rank in checks:

            found = any(
                r["college_code"] == college
                and r["branch_code"] == branch
                and r["category"] == category
                and Decimal(r["closing_rank"]) == Decimal(rank)
                and (
                    branch
                    or "CIVIL" in r["branch"].upper()
                )
                for r in records
            )

            anchor_results.append({
                "slot": slot,
                "college": college,
                "category": category,
                "rank": rank,
                "pass": found
            })

    summary = {
        "datasets_completed": len(results),
        "datasets_nonempty": sum(
            r["records"] > 0 for r in results
        ),
        "candidate_records": sum(
            r["records"] for r in results
        ),
        "fractional_ranks": sum(
            r["fractional_ranks"] for r in results
        ),
        "non_half_ranks": sum(
            r["non_half_ranks"] for r in results
        ),
        "maximum_decimal_scale": max(
            (r["maximum_decimal_scale"] for r in results),
            default=0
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
        "anchor_checks": anchor_results,
        "failed_datasets": failures,
        "sources_unchanged": unchanged,
        "results": sorted(
            results, key=lambda r: r["slot"]
        ),
        "database_writes": 0,
        "publication": "NONE",
        "status": "CANDIDATE_ONLY"
    }

    report = out / "summary.json"

    report.write_text(
        json.dumps(summary, indent=2),
        encoding="utf-8"
    )

    print("\n========== KCET PHYSICAL V3 SUMMARY ==========")

    for key, value in summary.items():

        if key != "results":
            print(key.upper() + ":", value)

    print("SUMMARY_JSON:", report)

    if (
        failures
        or len(results) != 24
        or summary["datasets_nonempty"] != 24
        or not unchanged
        or len(anchor_results) != 3
        or not all(a["pass"] for a in anchor_results)
    ):
        sys.exit(1)


if __name__ == "__main__":
    main()