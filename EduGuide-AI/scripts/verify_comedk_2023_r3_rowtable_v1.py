import csv
import hashlib
import json
import re
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import pdfplumber


root = Path(sys.argv[1])

csv_path = (
    root /
    "data/historical/COMEDK_2023_Round3.csv"
)

pdf_path = (
    root /
    "data/pdfs/comedk/"
    "COMEDK ROUND 3 2023 OFFICIAL.pdf"
)

verify_dir = (
    root /
    "data/verification"
)


EXPECTED_CSV_SHA = (
    "2460777b32657b2cc2fb63385bec24d05"
    "b8e242ffb1ea775a013ef6a9d917830"
)

EXPECTED_PDF_SHA = (
    "c4f04a6b6dc9b7f5fe54fdcd5bdde35a"
    "43d1777d3d9387b787ce73636f421bdd"
)

EXPECTED_RECORDS = 455
EXPECTED_PAGES = 18


def sha256(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


def norm(value):
    return " ".join(
        str(value or "")
        .replace("\n", " ")
        .split()
    )


def numeric_key(row):
    return (
        norm(row["college_code"]).upper(),
        int(row["closing_rank"]),
    )


# ==================================================
# SOURCE LOCK
# ==================================================

csv_sha = sha256(
    csv_path
)

pdf_sha = sha256(
    pdf_path
)


if csv_sha != EXPECTED_CSV_SHA:
    raise RuntimeError(
        "2023 R3 CSV checksum mismatch."
    )

if pdf_sha != EXPECTED_PDF_SHA:
    raise RuntimeError(
        "2023 R3 official PDF checksum mismatch."
    )


with csv_path.open(
    encoding="utf-8-sig",
    newline=""
) as f:

    csv_rows = list(
        csv.DictReader(f)
    )


if len(csv_rows) != EXPECTED_RECORDS:
    raise RuntimeError(
        f"Expected {EXPECTED_RECORDS} CSV rows."
    )


categories = Counter(
    norm(row["category"]).upper()
    for row in csv_rows
)


if categories != Counter({
    "GM": 455
}):
    raise RuntimeError(
        "Unexpected CSV category distribution: "
        + repr(categories)
    )


csv_numeric = Counter(
    numeric_key(row)
    for row in csv_rows
)


csv_numeric_dupes = sum(
    count - 1
    for count in csv_numeric.values()
    if count > 1
)


print(
    "\n========== SOURCE LOCK =========="
)

print(
    "CSV_SHA256:",
    csv_sha
)

print(
    "PDF_SHA256:",
    pdf_sha
)

print(
    "CSV_RECORDS:",
    len(csv_rows)
)

print(
    "CSV_GM:",
    categories["GM"]
)

print(
    "CSV_NUMERIC_DUPLICATES:",
    csv_numeric_dupes
)


# Build lookup. If duplicate numeric keys exist,
# keep all possibilities instead of silently choosing.
csv_by_numeric = defaultdict(
    list
)

for row in csv_rows:

    csv_by_numeric[
        numeric_key(row)
    ].append(
        row
    )


# ==================================================
# PDF ROW-TABLE PARSER
#
# Official format:
#
# College Code | College Name | Course Name | Cutoff
#
# Example:
# E001 Acharya ... AE-Aeronautical Engineering 63649
# ==================================================

parsed_rows = []
unparsed_records = []
page_stats = []


def should_ignore(line):

    value = norm(
        line
    )

    lower = value.lower()

    if not value:
        return True

    if lower.startswith(
        "round3 cut-off ranks"
    ):
        return True

    if (
        "college code"
        in lower
        and
        "course name"
        in lower
        and
        "cutoff"
        in lower
    ):
        return True

    if re.fullmatch(
        r"page\s+\d+\s+of\s+\d+",
        lower
    ):
        return True

    return False


def parse_record(
    text,
    page_no,
    record_no
):

    text = norm(
        text
    )


    # Anchor:
    #   college code at beginning
    #   official course code before "-"
    #   cutoff rank at end
    #
    # College/course names may contain punctuation,
    # parentheses, "&", hyphens, etc.
    match = re.match(
        r"^(E\d{3})\s+"
        r"(.+?)\s+"
        r"([A-Z]{2,4})[-–]"
        r"\s*(.+?)\s+"
        r"(\d+)$",
        text
    )


    if not match:

        return None


    college_code = (
        match.group(1)
        .upper()
    )

    college_name = norm(
        match.group(2)
    )

    official_course_code = (
        match.group(3)
        .upper()
    )

    official_course_name = norm(
        match.group(4)
    )

    closing_rank = int(
        match.group(5)
    )


    return {
        "page":
            page_no,

        "record_no":
            record_no,

        "college_code":
            college_code,

        "college_name":
            college_name,

        "official_course_code":
            official_course_code,

        "official_course_name":
            official_course_name,

        "category":
            "GM",

        "closing_rank":
            closing_rank,

        "raw_text":
            text,
    }


with pdfplumber.open(
    pdf_path
) as doc:

    if len(doc.pages) != EXPECTED_PAGES:
        raise RuntimeError(
            f"Expected {EXPECTED_PAGES} PDF pages, "
            f"found {len(doc.pages)}."
        )


    first_text = norm(
        doc.pages[0].extract_text()
    )


    identity_pass = (
        "Round3" in first_text
        and
        "Engineering" in first_text
        and
        "26.08.2023" in first_text
    )


    print(
        "\n========== PDF IDENTITY =========="
    )

    print(
        "PDF_PAGES:",
        len(doc.pages)
    )

    print(
        "ROUND3_ENGINEERING_2023:",
        (
            "PASS"
            if identity_pass
            else
            "NEEDS_REVIEW"
        )
    )


    if not identity_pass:
        raise RuntimeError(
            "Official PDF identity validation failed."
        )


    global_record_no = 0


    for page_no, page in enumerate(
        doc.pages,
        1
    ):

        raw_text = (
            page.extract_text(
                x_tolerance=2,
                y_tolerance=3,
            )
            or ""
        )


        lines = [
            norm(line)
            for line in raw_text.splitlines()
            if not should_ignore(line)
        ]


        # Each logical record begins with E###.
        # Continuation lines are appended until the next
        # college-code anchor.
        blocks = []

        current = None


        for line in lines:

            if re.match(
                r"^E\d{3}\b",
                line
            ):

                if current:

                    blocks.append(
                        current
                    )

                current = line

            else:

                if current:

                    current += (
                        " "
                        +
                        line
                    )


        if current:

            blocks.append(
                current
            )


        page_parsed = 0
        page_unparsed = 0


        for block in blocks:

            global_record_no += 1

            parsed = parse_record(
                block,
                page_no,
                global_record_no
            )


            if parsed is None:

                page_unparsed += 1

                unparsed_records.append({
                    "page":
                        page_no,

                    "record_no":
                        global_record_no,

                    "raw_text":
                        block,
                })

                continue


            page_parsed += 1

            parsed_rows.append(
                parsed
            )


        page_stats.append({
            "page":
                page_no,

            "blocks":
                len(blocks),

            "parsed":
                page_parsed,

            "unparsed":
                page_unparsed,
        })


print(
    "\n========== PAGE PARSE AUDIT =========="
)


for item in page_stats:

    print(
        "PAGE={:02d} BLOCKS={} PARSED={} UNPARSED={}".format(
            item["page"],
            item["blocks"],
            item["parsed"],
            item["unparsed"],
        )
    )


print(
    "\n========== PDF ROW EXTRACTION =========="
)

print(
    "PDF_PARSED_RECORDS:",
    len(parsed_rows)
)

print(
    "PDF_UNPARSED_RECORDS:",
    len(unparsed_records)
)


if unparsed_records:

    print(
        "\nUNPARSED EXAMPLES:"
    )

    for item in unparsed_records[:25]:

        print(
            json.dumps(
                item,
                ensure_ascii=False
            )
        )


# ==================================================
# NUMERIC RECONCILIATION
# ==================================================

pdf_numeric = Counter(
    (
        row["college_code"],
        row["closing_rank"],
    )
    for row in parsed_rows
)


pdf_numeric_dupes = sum(
    count - 1
    for count in pdf_numeric.values()
    if count > 1
)


missing = list(
    (
        csv_numeric
        -
        pdf_numeric
    ).elements()
)


extra = list(
    (
        pdf_numeric
        -
        csv_numeric
    ).elements()
)


matched = (
    EXPECTED_RECORDS
    -
    len(missing)
)


print(
    "\n========== NUMERIC RECONCILIATION =========="
)

print(
    "CSV_RECORDS:",
    EXPECTED_RECORDS
)

print(
    "PDF_RECORDS:",
    len(parsed_rows)
)

print(
    "MATCHED_RECORDS:",
    matched
)

print(
    "CSV_MISSING_FROM_PDF:",
    len(missing)
)

print(
    "PDF_EXTRA_RECORDS:",
    len(extra)
)

print(
    "PDF_NUMERIC_DUPLICATES:",
    pdf_numeric_dupes
)


if missing:

    print(
        "\nMISSING EXAMPLES:"
    )

    for item in missing[:25]:
        print(item)


if extra:

    print(
        "\nEXTRA EXAMPLES:"
    )

    for item in extra[:25]:
        print(item)


numeric_pass = (
    len(parsed_rows)
        == EXPECTED_RECORDS
    and
    len(unparsed_records)
        == 0
    and
    len(missing)
        == 0
    and
    len(extra)
        == 0
)


print(
    "NUMERIC_RECONCILIATION:",
    (
        "PASS"
        if numeric_pass
        else
        "NEEDS_REVIEW"
    )
)


# ==================================================
# OFFICIAL COURSE -> CSV BRANCH CROSSWALK
# ==================================================

crosswalk = defaultdict(
    lambda: {
        "internal_codes":
            set(),

        "internal_names":
            set(),

        "official_names":
            set(),

        "records":
            0,

        "ambiguous_numeric_matches":
            0,
    }
)


row_evidence = []
ambiguous_matches = []


if numeric_pass:

    for pdf_row in parsed_rows:

        key = (
            pdf_row[
                "college_code"
            ],
            pdf_row[
                "closing_rank"
            ],
        )


        candidates = csv_by_numeric[
            key
        ]


        if len(candidates) != 1:

            ambiguous_matches.append({
                "key":
                    key,

                "candidate_count":
                    len(candidates),

                "pdf":
                    pdf_row,
            })

            continue


        source = candidates[0]


        official_code = (
            pdf_row[
                "official_course_code"
            ]
        )


        internal_code = norm(
            source[
                "branch_code"
            ]
        )


        internal_name = norm(
            source[
                "branch"
            ]
        )


        crosswalk[
            official_code
        ][
            "internal_codes"
        ].add(
            internal_code
        )

        crosswalk[
            official_code
        ][
            "internal_names"
        ].add(
            internal_name
        )

        crosswalk[
            official_code
        ][
            "official_names"
        ].add(
            pdf_row[
                "official_course_name"
            ]
        )

        crosswalk[
            official_code
        ][
            "records"
        ] += 1


        row_evidence.append({
            **pdf_row,

            "csv_college_name":
                norm(
                    source[
                        "college"
                    ]
                ),

            "csv_branch_code":
                internal_code,

            "csv_branch_name":
                internal_name,
        })


crosswalk_rows = []
crosswalk_conflicts = []


print(
    "\n========== OFFICIAL -> INTERNAL CROSSWALK =========="
)


for official_code in sorted(
    crosswalk
):

    item = crosswalk[
        official_code
    ]


    internal_codes = sorted(
        item[
            "internal_codes"
        ]
    )

    internal_names = sorted(
        item[
            "internal_names"
        ]
    )

    official_names = sorted(
        item[
            "official_names"
        ]
    )


    status = (
        "PASS"
        if (
            len(internal_codes) == 1
            and
            len(internal_names) == 1
        )
        else
        "REVIEW"
    )


    result = {
        "official_course_code":
            official_code,

        "official_course_names":
            "|".join(
                official_names
            ),

        "internal_branch_codes":
            "|".join(
                internal_codes
            ),

        "internal_branch_names":
            "|".join(
                internal_names
            ),

        "records":
            item[
                "records"
            ],

        "status":
            status,
    }


    crosswalk_rows.append(
        result
    )


    print(
        "{} -> {} | {} | RECORDS={} | {}".format(
            official_code,
            "|".join(
                internal_codes
            ),
            "|".join(
                internal_names
            ),
            item[
                "records"
            ],
            status,
        )
    )


    if status == "REVIEW":

        crosswalk_conflicts.append(
            result
        )


print(
    "CROSSWALK_ENTRIES:",
    len(crosswalk_rows)
)

print(
    "CROSSWALK_CONFLICTS:",
    len(
        crosswalk_conflicts
    )
)

print(
    "AMBIGUOUS_NUMERIC_MATCHES:",
    len(
        ambiguous_matches
    )
)


semantic_pass = (
    numeric_pass
    and
    len(
        ambiguous_matches
    ) == 0
    and
    len(
        crosswalk_conflicts
    ) == 0
)


print(
    "SEMANTIC_VALIDATION:",
    (
        "PASS"
        if semantic_pass
        else
        "NEEDS_REVIEW"
    )
)


# ==================================================
# EVIDENCE FILES
# ==================================================

stamp = datetime.now(
    timezone.utc
).strftime(
    "%Y%m%d-%H%M%S-%f"
)


pdf_records_path = (
    verify_dir /
    (
        "comedk-2023-r3-pdf-records-rowtable-v1-"
        + stamp
        + ".csv"
    )
)


with pdf_records_path.open(
    "x",
    encoding="utf-8-sig",
    newline=""
) as f:

    fields = [
        "page",
        "record_no",
        "college_code",
        "college_name",
        "official_course_code",
        "official_course_name",
        "category",
        "closing_rank",
        "raw_text",
    ]


    writer = csv.DictWriter(
        f,
        fieldnames=fields
    )

    writer.writeheader()

    writer.writerows(
        parsed_rows
    )


row_evidence_path = (
    verify_dir /
    (
        "comedk-2023-r3-row-equivalence-v1-"
        + stamp
        + ".csv"
    )
)


with row_evidence_path.open(
    "x",
    encoding="utf-8-sig",
    newline=""
) as f:

    fields = [
        "page",
        "record_no",
        "college_code",
        "college_name",
        "official_course_code",
        "official_course_name",
        "category",
        "closing_rank",
        "raw_text",
        "csv_college_name",
        "csv_branch_code",
        "csv_branch_name",
    ]


    writer = csv.DictWriter(
        f,
        fieldnames=fields
    )

    writer.writeheader()

    writer.writerows(
        row_evidence
    )


crosswalk_path = (
    verify_dir /
    (
        "comedk-2023-r3-course-crosswalk-rowtable-v1-"
        + stamp
        + ".csv"
    )
)


with crosswalk_path.open(
    "x",
    encoding="utf-8-sig",
    newline=""
) as f:

    fields = [
        "official_course_code",
        "official_course_names",
        "internal_branch_codes",
        "internal_branch_names",
        "records",
        "status",
    ]


    writer = csv.DictWriter(
        f,
        fieldnames=fields
    )

    writer.writeheader()

    writer.writerows(
        crosswalk_rows
    )


summary_path = (
    verify_dir /
    (
        "comedk-2023-r3-rowtable-summary-v1-"
        + stamp
        + ".json"
    )
)


summary = {
    "dataset":
        "COMEDK 2023 Round 3",

    "format":
        "row_table",

    "official_notified_date":
        "2023-08-26",

    "csv_sha256":
        EXPECTED_CSV_SHA,

    "official_pdf_sha256":
        EXPECTED_PDF_SHA,

    "pdf_pages":
        EXPECTED_PAGES,

    "csv_records":
        EXPECTED_RECORDS,

    "pdf_parsed_records":
        len(
            parsed_rows
        ),

    "unparsed_pdf_records":
        len(
            unparsed_records
        ),

    "matched_records":
        matched,

    "missing_from_pdf":
        len(
            missing
        ),

    "pdf_extra_records":
        len(
            extra
        ),

    "csv_numeric_duplicates":
        csv_numeric_dupes,

    "pdf_numeric_duplicates":
        pdf_numeric_dupes,

    "numeric_reconciliation":
        (
            "PASS"
            if numeric_pass
            else
            "NEEDS_REVIEW"
        ),

    "crosswalk_entries":
        len(
            crosswalk_rows
        ),

    "crosswalk_conflicts":
        len(
            crosswalk_conflicts
        ),

    "ambiguous_numeric_matches":
        len(
            ambiguous_matches
        ),

    "semantic_validation":
        (
            "PASS"
            if semantic_pass
            else
            "NEEDS_REVIEW"
        ),

    "database_validation":
        "PENDING_FRESH_CHECK",

    "source_csv_modified":
        False,

    "source_pdf_modified":
        False,

    "database_writes":
        0,

    "publication":
        "NONE",

    "final_verdict":
        "NEEDS_REVIEW",

    "pdf_records_evidence":
        str(
            pdf_records_path
        ),

    "row_equivalence_evidence":
        str(
            row_evidence_path
        ),

    "crosswalk_evidence":
        str(
            crosswalk_path
        ),

    "created_at_utc":
        datetime.now(
            timezone.utc
        ).isoformat(),
}


with summary_path.open(
    "x",
    encoding="utf-8"
) as f:

    json.dump(
        summary,
        f,
        indent=2,
        ensure_ascii=False
    )


print(
    "\n========== FINAL 2023 R3 SUMMARY =========="
)

print(
    "CSV_RECORDS:",
    EXPECTED_RECORDS
)

print(
    "PDF_PARSED_RECORDS:",
    len(parsed_rows)
)

print(
    "NUMERIC_RECONCILIATION:",
    (
        "PASS"
        if numeric_pass
        else
        "NEEDS_REVIEW"
    )
)

print(
    "SEMANTIC_VALIDATION:",
    (
        "PASS"
        if semantic_pass
        else
        "NEEDS_REVIEW"
    )
)

print(
    "PDF_RECORDS_EVIDENCE:",
    pdf_records_path
)

print(
    "ROW_EQUIVALENCE_EVIDENCE:",
    row_evidence_path
)

print(
    "CROSSWALK_EVIDENCE:",
    crosswalk_path
)

print(
    "SUMMARY_REPORT:",
    summary_path
)

print(
    "SOURCE_CSV_MODIFIED: NO"
)

print(
    "SOURCE_PDF_MODIFIED: NO"
)

print(
    "DATABASE_WRITES: NONE"
)

print(
    "PUBLICATION: NONE"
)

print(
    "FINAL_VERDICT: NEEDS_REVIEW"
)


if not numeric_pass:

    raise RuntimeError(
        "2023 R3 PDF numeric reconciliation failed."
    )


if not semantic_pass:

    raise RuntimeError(
        "2023 R3 semantic validation requires review."
    )