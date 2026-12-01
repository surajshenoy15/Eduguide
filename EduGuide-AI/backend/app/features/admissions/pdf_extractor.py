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

        from app.core.admission_scope import CATEGORY_SETS

        known = [
            set(CATEGORY_SETS[f"KCET_{period}_{quota}"])
            for period in ("OLD", "2026")
        ]

        assert set(expected_categories) in known, (
            "Unsupported category vocabulary"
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
                    "page_width": page.width,
                    "page_height": page.height,
                    "page_rotation": page.rotation,
                    "cell_boxes": [
                        list(row.cells) for row in table.rows
                    ],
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
                            "year": source["year"],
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
        "csv": str(csv_path),
        "csv_sha256": sha(csv_path),
        "raw_tables_sha256": sha(raw_path),
        "source_sha256": source["sha256"],
        "extraction_status": (
            "CANDIDATE_COMPLETE"
            if rows and not issues
            and not duplicates
            else "NEEDS_REVIEW"
        ),
        "production_approved": False
    }


# ==========================================
# Uploaded PDF adapter
# ==========================================

from app.core.admission_scope import CATEGORY_SETS

MAX_PAGES = 500
MAX_RECORDS = 150000


def inspect_document(path, exam, year, round_no, quota):

    issues = []

    with pdfplumber.open(path) as pdf:

        pages = len(pdf.pages)

        if not 1 <= pages <= MAX_PAGES:
            raise ValueError("PDF page count outside supported limits")

        first = pdf.pages[0]

        text = clean(first.extract_text())

        if not text:
            raise ValueError("Scanned or unreadable PDF")

        if exam == "COMEDK":

            match = re.search(
                r"round\s+(\d+)\s+allotment",
                text, re.I
            )

            notified = re.search(
                r"notified\s+on\s+(\d{1,2}[./-]\d{1,2}[./-]\d{4})",
                text, re.I
            )

            if not match or int(match.group(1)) != round_no:
                raise ValueError("COMEDK round does not match selection")

            if not notified:
                raise ValueError("COMEDK notification date not identified")

            published = datetime.strptime(
                re.sub(r"[/-]", ".", notified.group(1)),
                "%d.%m.%Y"
            ).date()

            if published.year != year:
                raise ValueError("COMEDK document year mismatch")

            if published > datetime.now(timezone.utc).date():
                raise ValueError("Future publication date")

            if not re.search(r"engineering", text, re.I):
                raise ValueError("Engineering document not identified")

            if re.search(
                r"provisional|mock allotment",
                text[:300], re.I
            ):
                issues.append("DOCUMENT_FINALITY_REVIEW")

            stage = "POST_ROUND_ALLOTMENT"
            category_header = None

        else:

            if "KARNATAKA EXAMINATIONS AUTHORITY" not in text.upper():
                raise ValueError("KEA document heading not identified")

            match = re.search(
                r"UGCET\s*-\s*(\d{4})",
                text, re.I
            )

            if not match or int(match.group(1)) != year:
                raise ValueError("KEA document year mismatch")

            if not re.search(
                r"cut.off ranks for engineering",
                text, re.I
            ):
                raise ValueError("Engineering cutoff document not identified")

            if quota == "GENERAL":

                if not re.search(
                    r"seat type:\s*rest of karnataka",
                    text, re.I
                ):
                    raise ValueError("General quota heading mismatch")

            else:

                if not re.search(
                    r"seat type:.*?(?:kalyana|hyderabad)\s+karnataka",
                    text, re.I
                ):
                    raise ValueError("HK quota heading mismatch")

            heading = re.split(
                r"Seat Type:", text, maxsplit=1, flags=re.I
            )[0]

            detected_round = None

            for pattern, number in (
                (r"\b(?:first round|round\s*1)\b", 1),
                (r"\b(?:second round|round\s*2)\b", 2),
                (r"\b(?:third round|round\s*3)\b", 3)
            ):

                if re.search(pattern, heading, re.I):
                    detected_round = number
                    break

            if detected_round is None:

                issues.append("ROUND_NOT_EXPLICIT_IN_DOCUMENT")

            elif detected_round != round_no:

                raise ValueError("KEA round does not match selection")

            if re.search(r"provisional", heading, re.I):

                stage = "PROVISIONAL"
                issues.append("PROVISIONAL_ALLOTMENT")

            else:

                stage = "ALLOTMENT_FINALITY_REVIEW"
                issues.append("DOCUMENT_FINALITY_REVIEW")

            published = None

            category_header = None

            for table in first.find_tables(SETTINGS):

                matrix = table.extract(
                    x_tolerance=1, y_tolerance=2
                )

                if not matrix:
                    continue

                header = [clean(x) for x in matrix[0]]

                if compact(header[0]) == "coursename":
                    category_header = header
                    break

            if not category_header:
                raise ValueError("KEA category header not identified")

            observed = [
                x.upper() for x in category_header[1:]
            ]

            supported = [
                set(CATEGORY_SETS[f"KCET_{period}_{quota}"])
                for period in ("OLD", "2026")
            ]

            if (
                len(observed) != len(set(observed))
                or set(observed) not in supported
            ):
                raise ValueError("Unrecognized category layout")

    return {
        "path": str(path),
        "sha256": sha(path),
        "pages": pages,
        "year": year,
        "document_stage": stage,
        "publication_date": (
            published.isoformat() if published else None
        ),
        "table_samples": [
            {"header": category_header}
        ] if category_header else [],
        "metadata_issues": issues
    }


def reconcile_cells(rows, raw_path, exam):

    positions = {}
    errors = []

    with raw_path.open(encoding="utf-8") as handle:

        for line in handle:

            item = json.loads(line)
            matrix = item["matrix"]

            if not matrix:
                continue

            header = [clean(x) for x in matrix[0]]

            if exam == "KCET":

                if compact(header[0]) != "coursename":
                    continue

                first_rank_column = 1

            else:

                if [
                    compact(x) for x in header[:3]
                ] != [
                    "collegecode",
                    "collegename",
                    "seatcategory"
                ]:
                    continue

                first_rank_column = 3

            for rn, cells in enumerate(matrix[1:], 2):

                for cn in range(first_rank_column, len(cells)):

                    try:
                        rank = parse_rank(cells[cn], exam)
                    except ValueError:
                        continue

                    if rank is not None:

                        key = (
                            item["page"],
                            item["table"],
                            rn,
                            cn
                        )

                        positions[key] = rank

    extracted = {}

    for row in rows:

        key = (
            row["source_page"],
            row["table_index"],
            row["row_index"],
            row["column_index"]
        )

        if key in extracted:
            errors.append("Duplicate source position")

        extracted[key] = Decimal(row["closing_rank"])

    missing = len(set(positions) - set(extracted))
    extra = len(set(extracted) - set(positions))

    mismatches = sum(
        positions[key] != extracted[key]
        for key in positions.keys() & extracted.keys()
    )

    return {
        "numeric_source_cells": len(positions),
        "missing_cells": missing,
        "extra_cells": extra,
        "rank_mismatches": mismatches,
        "duplicate_positions": len(errors),
        "status": (
            "PASS" if rows and not (
                missing or extra or mismatches or errors
            ) else "FAIL"
        ),
        "independent_pdf_extraction": False
    }



def pdfium_box(cell, rotation, width, height):

    x0, y0, x1, y1 = cell

    if rotation == 0:
        return (x0, height-y1, x1, height-y0)

    if rotation == 90:
        return (y0, x0, y1, x1)

    if rotation == 180:
        return (width-x1, y0, width-x0, y1)

    if rotation == 270:
        return (
            height-y1, width-x1,
            height-y0, width-x0
        )

    raise ValueError("Unsupported page rotation")


def cell_text(value):

    return re.sub(r"\s+", "", value or "")


def independent_cell_check(path, raw_path, exam):

    import pypdfium2 as pdfium

    checked = 0
    numeric_cells = 0
    empty_cells = 0
    mismatch_count = 0

    examples = []

    pages = set()
    current_number = None
    page = None
    textpage = None

    document = pdfium.PdfDocument(str(path))

    def flag(item, row, column, expected, observed, reason):

        nonlocal mismatch_count

        mismatch_count += 1

        if len(examples) < 30:

            examples.append({
                "page": item["page"],
                "table": item["table"],
                "row": row,
                "column": column,
                "primary_text": expected,
                "independent_text": observed,
                "reason": reason
            })

    try:

        with raw_path.open(
            encoding="utf-8"
        ) as handle:

            for line in handle:

                item = json.loads(line)

                matrix = item["matrix"]

                if not matrix:
                    continue

                header = [clean(x) for x in matrix[0]]

                if exam == "KCET":

                    if compact(header[0]) != "coursename":
                        continue

                    first_rank_column = 1

                else:

                    if [
                        compact(x) for x in header[:3]
                    ] != [
                        "collegecode",
                        "collegename",
                        "seatcategory"
                    ]:
                        continue

                    first_rank_column = 3

                number = item["page"]

                if number != current_number:

                    if textpage is not None:
                        textpage.close()

                    if page is not None:
                        page.close()

                    page = document[number-1]
                    textpage = page.get_textpage()
                    current_number = number

                pages.add(number)

                width = item["page_width"]
                height = item["page_height"]
                rotation = item["page_rotation"]

                actual_width, actual_height = page.get_size()

                bbox = page.get_bbox()

                if (
                    abs(actual_width-width) > 0.1
                    or abs(actual_height-height) > 0.1
                    or page.get_rotation() != rotation
                    or abs(bbox[0]) > 0.1
                    or abs(bbox[1]) > 0.1
                ):

                    flag(
                        item, None, None, None, None,
                        "PAGE_GEOMETRY_MISMATCH"
                    )

                    continue

                boxes = item["cell_boxes"]

                if len(boxes) != len(matrix):

                    flag(
                        item, None, None, None, None,
                        "TABLE_GEOMETRY_MISMATCH"
                    )

                    continue

                for ri, cells in enumerate(matrix[1:], 1):

                    if len(boxes[ri]) != len(cells):

                        flag(
                            item, ri+1, None, None, None,
                            "ROW_GEOMETRY_MISMATCH"
                        )

                        continue

                    for ci in range(
                        first_rank_column, len(cells)
                    ):

                        expected = cell_text(cells[ci])

                        cell = boxes[ri][ci]

                        if cell is None:

                            flag(
                                item, ri+1, ci,
                                expected, None,
                                "MISSING_PHYSICAL_CELL"
                            )

                            continue

                        coords = pdfium_box(
                            cell, rotation, width, height
                        )

                        observed = cell_text(
                            textpage.get_text_bounded(*coords)
                        )

                        checked += 1

                        if expected != observed:

                            flag(
                                item, ri+1, ci,
                                expected, observed,
                                "INDEPENDENT_TEXT_MISMATCH"
                            )

                            continue

                        try:

                            # Use the unmodified primary text
                            # for strict rank syntax validation.

                            value = parse_rank(
                                cells[ci], exam
                            )

                        except ValueError:

                            flag(
                                item, ri+1, ci,
                                expected, observed,
                                "INVALID_RANK_SYNTAX"
                            )

                            continue

                        if value is None:
                            empty_cells += 1

                        else:
                            numeric_cells += 1

    finally:

        if textpage is not None:
            textpage.close()

        if page is not None:
            page.close()

        document.close()

    return {
        "engine": "PDFium",
        "checked_rank_cells": checked,
        "matched_numeric_cells": numeric_cells,
        "matched_empty_cells": empty_cells,
        "pages_checked": len(pages),
        "mismatch_count": mismatch_count,
        "mismatch_examples": examples,
        "independent_text_engine": True,
        "independent_table_detection": False,
        "status": (
            "PASS"
            if checked and numeric_cells
            and not mismatch_count
            else "FAIL"
        )
    }


def process_pdf(path, output, exam, year, round_no, quota):

    path = Path(path)
    output = Path(output)

    slot = f"{exam}-{year}-R{round_no}"

    if exam == "KCET":
        slot += "-" + quota

    source = inspect_document(
        path, exam, year, round_no, quota
    )

    report = extract((
        slot, source, str(output)
    ))

    csv_path = output / (slot + ".csv")

    with csv_path.open(
        encoding="utf-8", newline=""
    ) as handle:

        rows = list(csv.DictReader(handle))

    if len(rows) > MAX_RECORDS:
        raise ValueError("Maximum extracted record count exceeded")

    for row in rows:

        row["year"] = int(row["year"])
        row["round"] = int(row["round"])
        row["source_page"] = int(row["source_page"])
        row["table_index"] = int(row["table_index"])
        row["row_index"] = int(row["row_index"])
        row["column_index"] = int(row["column_index"])
        row["branch_code"] = row["branch_code"] or None
        row["production_approved"] = False

        if row["year"] != year or row["round"] != round_no:
            raise ValueError("Extracted scope mismatch")

    review = json.loads(
        (output / (slot + "-review.json")).read_text(
            encoding="utf-8"
        )
    )

    reconciliation = reconcile_cells(
        rows,
        output / (slot + "-raw-tables.jsonl"),
        exam
    )

    independent = independent_cell_check(
        path,
        output / (slot + "-raw-tables.jsonl"),
        exam
    )

    issues = list(source["metadata_issues"])

    if (
        independent["status"] != "PASS"
        or independent["matched_numeric_cells"] != len(rows)
    ):
        issues.append("INDEPENDENT_RANK_VERIFICATION_FAILED")

    issues.extend(
        "EXTRACTION: " + str(x)
        for x in report["issues_by_reason"]
    )

    if report["duplicate_keys"]:
        issues.append("DUPLICATE_PROGRAMME_CATEGORY")

    if reconciliation["status"] != "PASS":
        issues.append("NUMERIC_RECONCILIATION_FAILED")

    if not rows:
        issues.append("NO_CUTOFF_RECORDS")

    technical_pass = bool(
        rows
        and report["review_issues"] == 0
        and report["duplicate_keys"] == 0
        and reconciliation["status"] == "PASS"
        and independent["status"] == "PASS"
        and independent["matched_numeric_cells"] == len(rows)
    )

    summary = {
        "exam": exam,
        "year": year,
        "round_no": round_no,
        "quota": quota,
        "document_stage": source["document_stage"],
        "publication_date": source["publication_date"],
        "pdf_sha256": source["sha256"],
        "pages": source["pages"],
        "records": len(rows),
        "colleges": report["colleges"],
        "category_counts": report["category_counts"],
        "fractional_ranks": report["fractional_ranks"],
        "missing_branch_codes": sum(
            not r["branch_code"] for r in rows
        ),
        "duplicate_keys": report["duplicate_keys"],
        "extraction_issues": report["review_issues"],
        "numeric_reconciliation": reconciliation,
        "independent_cell_verification": independent,
        "technical_validation": (
            "PASS" if technical_pass else "FAIL"
        ),
        "issues": issues,
        "issue_examples": review["issues"][:25],
        "production_approved": False,
        "predictions_updated": False,
        "source_authenticity_verified": False
    }

    summary["status"] = (
        "pdf_candidate"
        if technical_pass and not issues
        else "pdf_needs_review"
    )

    save(output / "result.json", {
        "summary": summary,
        "rows": rows
    })

    return summary


if __name__ == "__main__":

    path, output, exam, year, round_no, quota = sys.argv[1:]

    process_pdf(
        path, output, exam,
        int(year), int(round_no), quota
    )
