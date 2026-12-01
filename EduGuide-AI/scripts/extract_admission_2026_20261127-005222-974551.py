import sys
import re
import csv
import json
import hashlib

from pathlib import Path
from decimal import Decimal
from collections import Counter
from datetime import datetime, timezone
from concurrent.futures import ProcessPoolExecutor, as_completed

import pdfplumber

SETTINGS = {
    "vertical_strategy": "lines",
    "horizontal_strategy": "lines",
    "snap_tolerance": 2,
    "join_tolerance": 2,
    "intersection_tolerance": 3
}

FIELDS = [
    "exam", "year", "round", "quota",
    "college_code", "college", "branch_code",
    "branch", "category", "closing_rank",
    "document_stage", "source_sha256",
    "source_page", "table_index", "row_index",
    "column_index", "raw_rank", "raw_course",
    "production_approved"
]

ANCHORS = {
    "COMEDK-2026-R1": ("GM", "AI", "28215"),
    "COMEDK-2026-R2": ("KKR", "AI", "80525"),
    "COMEDK-2026-R3": ("GM", "AI", "47135"),
    "COMEDK-2026-R4": ("GM", "AI", "76612"),
    "KCET-2026-R1-GENERAL": ("GM", "", "3571"),
    "KCET-2026-R1-HK": ("GMH", "", "4352"),
    "KCET-2026-R2-GENERAL": ("GM", "", "5743"),
    "KCET-2026-R2-HK": ("GMH", "", "6198")
}

def sha(path):
    return hashlib.sha256(
        Path(path).read_bytes()
    ).hexdigest()

def clean(value):
    return " ".join((value or "").split())

def compact(value):
    return re.sub(r"\s+", "", clean(value)).casefold()

def save(path, data):
    Path(path).write_text(
        json.dumps(data, indent=2, ensure_ascii=True),
        encoding="utf-8"
    )

def parse_rank(raw, exam):

    text = (raw or "").strip()

    if text in ("", "-", "--", "\u2013", "\u2014"):
        return None

    # Repair decimal wrapping inside a single
    # physical cell, never across separate cells.

    if re.fullmatch(
        r"\d+\s*\.\s*\d+(?:\s+\d+)*",
        text
    ):
        text = re.sub(r"\s+", "", text)

    if not re.fullmatch(r"\d+(?:\.\d+)?", text):
        raise ValueError("Invalid numeric cell")

    value = Decimal(text)

    if not Decimal(1) <= value <= Decimal(5000000):
        raise ValueError("Rank outside supported range")

    if exam == "COMEDK" and value % 1:
        raise ValueError("Fractional COMEDK rank")

    if value != value.quantize(Decimal("0.000001")):
        raise ValueError("Rank exceeds six decimal places")

    return value

def college_headers(page):

    words = page.extract_words(
        x_tolerance=0.8,
        y_tolerance=2
    )

    groups = []

    for word in sorted(words, key=lambda w: w["top"]):

        if not groups or abs(
            word["top"] - groups[-1][0]
        ) > 2:

            groups.append([word["top"], [word]])

        else:

            groups[-1][1].append(word)

    headings = []

    for y, group in groups:

        text = " ".join(
            w["text"]
            for w in sorted(group, key=lambda w: w["x0"])
        )

        match = re.match(
            r"^(?:College\s*:\s*|\d+\s+)?"
            r"(E\d{3,4})\b\s*[:\-]?\s*(.+)$",
            text,
            re.I
        )

        if match:

            headings.append({
                "y": y,
                "code": match.group(1).upper(),
                "name": match.group(2).strip()
            })

    return headings

def extract(job):

    slot, source, output = job

    out = Path(output)

    path = Path(source["path"])

    assert sha(path) == source["sha256"]

    parts = slot.split("-")

    exam = parts[0]
    round_no = int(parts[2][1:])
    quota = parts[3] if exam == "KCET" else "GENERAL"

    expected_categories = None

    if exam == "KCET":

        expected_categories = [
            clean(c).upper()
            for c in source["table_samples"][0]["header"][1:]
        ]

        assert len(expected_categories) == (
            37 if quota == "GENERAL" else 34
        )

        assert len(set(expected_categories)) == len(
            expected_categories
        )

    rows = []
    issues = []
    counts = Counter()
    page_stats = []

    seen_positions = set()

    pending_college = None

    def flag(page, table, reason, **details):

        issues.append({
            "page": page,
            "table": table,
            "reason": reason,
            **details
        })

    raw_path = out / (slot + "-raw-tables.jsonl")

    with pdfplumber.open(path) as pdf, \
         raw_path.open("x", encoding="utf-8") as raw_file:

        page_count = len(pdf.pages)

        assert page_count == source["pages"]

        for pn, page in enumerate(pdf.pages, 1):

            before = len(rows)

            tables = sorted(
                page.find_tables(SETTINGS),
                key=lambda t: (t.bbox[1], t.bbox[0])
            )

            headings = (
                college_headers(page)
                if exam == "KCET" else []
            )

            previous_pending = pending_college
            pending_college = None

            recognized = 0

            for tn, table in enumerate(tables, 1):

                matrix = table.extract(
                    x_tolerance=1,
                    y_tolerance=2
                )

                raw_file.write(json.dumps({
                    "page": pn,
                    "table": tn,
                    "bbox": table.bbox,
                    "college_headers": headings,
                    "matrix": matrix
                }, ensure_ascii=True) + "\n")

                if not matrix:

                    flag(pn, tn, "EMPTY_TABLE")
                    continue

                header = [
                    clean(c) for c in matrix[0]
                ]

                if exam == "COMEDK":

                    if [
                        compact(c) for c in header[:3]
                    ] != [
                        "collegecode",
                        "collegename",
                        "seatcategory"
                    ]:

                        flag(
                            pn, tn,
                            "COMEDK_HEADER_UNRESOLVED",
                            header=header
                        )

                        continue

                    branches = []

                    for label in header[3:]:

                        match = re.fullmatch(
                            r"([A-Z][A-Z0-9]{1,9})"
                            r"\s*[-\u2013]\s*(.+)",
                            label
                        )

                        if not match:
                            break

                        branches.append((
                            match.group(1),
                            match.group(2)
                        ))

                    if (
                        not branches
                        or len(branches) != len(header) - 3
                        or len({
                            code for code, _ in branches
                        }) != len(branches)
                    ):

                        flag(
                            pn, tn,
                            "COMEDK_BRANCH_HEADER_UNRESOLVED",
                            header=header
                        )

                        continue

                else:

                    categories = [
                        c.upper() for c in header[1:]
                    ]

                    if (
                        compact(header[0]) != "coursename"
                        or len(categories) != len(
                            expected_categories
                        )
                        or set(categories) != set(
                            expected_categories
                        )
                    ):

                        flag(
                            pn, tn,
                            "KCET_HEADER_UNRESOLVED",
                            header=header
                        )

                        continue

                    preceding = [
                        h for h in headings
                        if h["y"] < table.bbox[1]
                    ]

                    if preceding:

                        heading = preceding[-1]

                    elif tn == 1 and previous_pending:

                        heading = previous_pending

                        counts["page_break_continuations"] += 1

                    else:

                        flag(
                            pn, tn,
                            "KCET_COLLEGE_HEADER_UNRESOLVED"
                        )

                        continue

                recognized += 1

                for rn, cells in enumerate(matrix[1:], 2):

                    if not any(clean(c) for c in cells):
                        continue

                    if len(cells) != len(header):

                        flag(
                            pn, tn, "ROW_WIDTH_MISMATCH",
                            row=rn, cells=cells
                        )

                        continue

                    if exam == "COMEDK":

                        college_code = clean(cells[0]).upper()
                        college = clean(cells[1])
                        category = clean(cells[2]).upper()

                        if (
                            not re.fullmatch(
                                r"E\d{3,4}", college_code
                            )
                            or not college
                            or category not in {"GM", "KKR"}
                        ):

                            flag(
                                pn, tn,
                                "COMEDK_ROW_IDENTITY_REVIEW",
                                row=rn, cells=cells
                            )

                            continue

                        candidates = [
                            (
                                col,
                                category,
                                branch_code,
                                branch,
                                matrix[0][col]
                            )
                            for col, (branch_code, branch)
                            in enumerate(branches, 3)
                        ]

                    else:

                        college_code = heading["code"]
                        college = heading["name"]

                        branch = clean(cells[0])

                        if not branch:

                            flag(
                                pn, tn,
                                "KCET_COURSE_NAME_MISSING",
                                row=rn, cells=cells
                            )

                            continue

                        candidates = [
                            (
                                col,
                                category,
                                "",
                                branch,
                                cells[0]
                            )
                            for col, category
                            in enumerate(categories, 1)
                        ]

                    for (
                        col, category, branch_code,
                        branch, raw_course
                    ) in candidates:

                        raw = cells[col]

                        counts["rank_cells_examined"] += 1

                        try:

                            rank = parse_rank(raw, exam)

                        except ValueError as exc:

                            counts["invalid_rank_cells"] += 1

                            flag(
                                pn, tn,
                                "INVALID_RANK_CELL",
                                row=rn,
                                column=col,
                                raw=raw,
                                error=str(exc)
                            )

                            continue

                        if rank is None:

                            counts["empty_rank_cells"] += 1
                            continue

                        counts["numeric_rank_cells"] += 1

                        if rank % 1:
                            counts["fractional_ranks"] += 1

                        scale = max(
                            0,
                            -rank.normalize().as_tuple().exponent
                        )

                        counts["maximum_decimal_scale"] = max(
                            counts["maximum_decimal_scale"],
                            scale
                        )

                        pos = (pn, tn, rn, col)

                        assert pos not in seen_positions

                        seen_positions.add(pos)

                        rows.append({
                            "exam": exam,
                            "year": 2026,
                            "round": round_no,
                            "quota": quota,
                            "college_code": college_code,
                            "college": college,
                            "branch_code": branch_code,
                            "branch": branch,
                            "category": category,
                            "closing_rank": format(rank, "f"),
                            "document_stage": source[
                                "document_stage"
                            ],
                            "source_sha256": source["sha256"],
                            "source_page": pn,
                            "table_index": tn,
                            "row_index": rn,
                            "column_index": col,
                            "raw_rank": raw,
                            "raw_course": raw_course,
                            "production_approved": False
                        })

            # Carry a heading only if it occurs after
            # the final physical table on this page.
            # Do not blindly inherit the previous college.

            if exam == "KCET" and headings:

                last_table_bottom = max(
                    (t.bbox[3] for t in tables),
                    default=0
                )

                trailing = [
                    h for h in headings
                    if h["y"] > last_table_bottom
                ]

                if len(trailing) == 1:

                    pending_college = trailing[0]

                elif len(trailing) > 1:

                    flag(
                        pn, None,
                        "MULTIPLE_TRAILING_COLLEGE_HEADERS",
                        headings=trailing
                    )

            if not recognized and not pending_college:

                flag(
                    pn, None,
                    "NO_RECOGNIZED_TABLE",
                    text=(page.extract_text() or "")[:1000]
                )


            page_stats.append({
                "page": pn,
                "tables": len(tables),
                "recognized_tables": recognized,
                "records": len(rows) - before,
                "college_headers": headings,
                "pending_college": pending_college,
                "previous_pending_college": previous_pending
            })

            if pn % 10 == 0 or pn == page_count:

                print(
                    slot,
                    "| PAGE", pn, "/", page_count,
                    "| RECORDS:", len(rows),
                    "| ISSUES:", len(issues),
                    flush=True
                )

            page.close()

    if pending_college:

        flag(
            page_count, None,
            "UNCONSUMED_FINAL_COLLEGE_HEADER",
            heading=pending_college
        )

    assert counts["numeric_rank_cells"] == len(rows)

    assert counts["rank_cells_examined"] == (
        counts["numeric_rank_cells"]
        + counts["empty_rank_cells"]
        + counts["invalid_rank_cells"]
    )

    logical_keys = Counter(
        (
            r["college_code"],
            r["branch_code"] or compact(r["branch"]),
            r["category"]
        )
        for r in rows
    )

    duplicates = [
        {"key": key, "count": count}
        for key, count in logical_keys.items()
        if count > 1
    ]

    anchor_category, anchor_branch, anchor_rank = ANCHORS[slot]

    anchor_pass = any(
        r["source_page"] == 1
        and r["table_index"] == 1
        and r["row_index"] == 2
        and r["category"] == anchor_category
        and r["branch_code"] == anchor_branch
        and Decimal(r["closing_rank"]) == Decimal(anchor_rank)
        and (
            r["college_code"] == "E001"
            if exam == "COMEDK"
            else "ARTIFICIAL" in r["branch"].upper()
        )
        for r in rows
    )

    if not anchor_pass:
        flag(1, 1, "PILOT_NUMERIC_ANCHOR_FAILED")

    csv_path = out / (slot + ".csv")

    with csv_path.open(
        "x", encoding="utf-8", newline=""
    ) as f:

        writer = csv.DictWriter(
            f, fieldnames=FIELDS
        )

        writer.writeheader()
        writer.writerows(rows)

    review_path = out / (slot + "-review.json")

    save(review_path, {
        "source": source,
        "issues": issues,
        "duplicates": duplicates,
        "counts": dict(counts),
        "page_stats": page_stats
    })

    assert sha(path) == source["sha256"]

    return {
        "slot": slot,
        "document_stage": source["document_stage"],
        "pages": page_count,
        "records": len(rows),
        "colleges": len({
            r["college_code"] for r in rows
        }),
        "distinct_programmes": len({
            (
                r["college_code"],
                r["branch_code"] or compact(r["branch"])
            )
            for r in rows
        }),
        "category_counts": dict(Counter(
            r["category"] for r in rows
        )),
        "fractional_ranks": counts["fractional_ranks"],
        "maximum_decimal_scale": counts[
            "maximum_decimal_scale"
        ],
        "review_issues": len(issues),
        "issues_by_reason": dict(Counter(
            issue["reason"] for issue in issues
        )),
        "duplicate_keys": len(duplicates),
        "pilot_anchor_pass": anchor_pass,
        "csv": str(csv_path),
        "csv_sha256": sha(csv_path),
        "raw_tables_sha256": sha(raw_path),
        "source_sha256": source["sha256"],
        "extraction_status": (
            "CANDIDATE_COMPLETE"
            if rows and not issues
            and not duplicates and anchor_pass
            else "NEEDS_REVIEW"
        ),
        "production_approved": False
    }

def main():

    root = Path(sys.argv[1])

    verify = root / "data/verification"

    acquisition = verify / (
        "admission-2026-acquisition-v1-20261126-192043-934266"
    )

    manifest = json.loads(
        (acquisition / "source-manifest.json").read_text(
            encoding="utf-8"
        )
    )

    sources = {
        slot: source
        for slot, source in manifest.items()
        if source["status"] == "SOURCE_CANDIDATE_ACQUIRED"
    }

    assert len(sources) == 8
    assert sum(r["pages"] for r in sources.values()) == 755

    assert len({
        r["sha256"] for r in sources.values()
    }) == 8

    assert all(
        sha(r["path"]) == r["sha256"]
        for r in sources.values()
    )

    stamp = datetime.now(timezone.utc).strftime(
        "%Y%m%d-%H%M%S-%f"
    )

    out = verify / ("admission-2026-extraction-v1-" + stamp)

    out.mkdir()

    save(out / "source-manifest.json", manifest)

    assert parse_rank(
        "77697.84\n375", "KCET"
    ) == Decimal("77697.84375")

    assert parse_rank("7848.5", "KCET") == Decimal("7848.5")
    assert parse_rank("28215", "COMEDK") == Decimal("28215")
    assert parse_rank("--", "KCET") is None

    print("DECIMAL_PARSER: PASS")
    print("DATASETS:", len(sources))
    print("TOTAL_PAGES: 755")
    print("PARALLEL_WORKERS: 3")
    print("OUTPUT:", out, flush=True)

    results = []
    failures = []

    with ProcessPoolExecutor(max_workers=3) as pool:

        futures = {
            pool.submit(
                extract, (slot, source, out)
            ): slot
            for slot, source in sources.items()
        }

        for future in as_completed(futures):

            slot = futures[future]

            try:

                result = future.result()

                results.append(result)

                print(
                    "COMPLETED:", slot,
                    "| RECORDS:", result["records"],
                    "| ISSUES:", result["review_issues"],
                    "| DUPLICATES:", result["duplicate_keys"],
                    "| ANCHOR:", result["pilot_anchor_pass"],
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

            save(out / "progress.json", {
                "results": results,
                "failures": failures
            })

    unchanged = all(
        sha(r["path"]) == r["sha256"]
        for r in sources.values()
    )

    stage_counts = Counter()

    for result in results:

        stage_counts[
            result["document_stage"]
        ] += result["records"]

    final = {
        "source_slots": len(manifest),
        "datasets_completed": len(results),
        "datasets_nonempty": sum(
            r["records"] > 0 for r in results
        ),
        "candidate_records": sum(
            r["records"] for r in results
        ),
        "comedk_records": sum(
            r["records"] for r in results
            if r["slot"].startswith("COMEDK")
        ),
        "kcet_records": sum(
            r["records"] for r in results
            if r["slot"].startswith("KCET")
        ),
        "records_by_document_stage": dict(stage_counts),
        "fractional_ranks": sum(
            r["fractional_ranks"] for r in results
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
        "pilot_anchors_passed": sum(
            r["pilot_anchor_pass"] for r in results
        ),
        "unresolved_sources": sorted(
            set(manifest) - set(sources)
        ),
        "failed_datasets": failures,
        "sources_unchanged": unchanged,
        "database_writes": 0,
        "publication": "NONE",
        "production_approved": False,
        "results": sorted(
            results, key=lambda r: r["slot"]
        )
    }

    save(out / "summary.json", final)

    print("\n========== 2026 DATASET RESULTS ==========")

    for result in final["results"]:

        print(
            result["slot"],
            "| RECORDS:", result["records"],
            "| COLLEGES:", result["colleges"],
            "| PROGRAMMES:", result["distinct_programmes"],
            "| REVIEW:", result["issues_by_reason"],
            "| STATUS:", result["extraction_status"]
        )

    print("\n========== 2026 EXTRACTION SUMMARY ==========")

    for name, value in final.items():

        if name != "results":
            print(name.upper() + ":", json.dumps(value))

    print("REPORT_DIRECTORY:", out)

    if (
        failures
        or not unchanged
        or final["datasets_nonempty"] != 8
        or final["pilot_anchors_passed"] != 8
        or final["review_issues"]
        or final["duplicate_keys"]
    ):
        print("EXTRACTION_VERDICT: NEEDS_REVIEW")
        sys.exit(1)

    print("EXTRACTION_VERDICT: CANDIDATE_COMPLETE")

if __name__ == "__main__":
    main()