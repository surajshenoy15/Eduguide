import csv
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pdfplumber


root = Path(sys.argv[1])

csv_path = (
    root /
    "data/historical/COMEDK_2024_Round1.csv"
)

pdf_path = (
    root /
    "data/verification/official-snapshots/"
    "comedk-2024-round1-official-20240712.pdf"
)

verify_dir = (
    root /
    "data/verification"
)

expected_csv_sha = (
    "76e7c8d2f9a938d87b1886648e6bad9c"
    "51098df13122580767d0ee3210fa2436"
)

expected_pdf_sha = (
    "51eee72a21c08e44d80aa8ab8865fd4e"
    "7fe4acd6d2abed23f50918a4401a86db"
)


def sha256(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


if not csv_path.is_file():
    raise RuntimeError(
        "COMEDK 2024 Round 1 CSV missing."
    )

if not pdf_path.is_file():
    raise RuntimeError(
        "Official COMEDK 2024 Round 1 PDF missing."
    )


csv_sha = sha256(csv_path)
pdf_sha = sha256(pdf_path)


if csv_sha != expected_csv_sha:
    raise RuntimeError(
        "CSV SHA256 mismatch."
    )

if pdf_sha != expected_pdf_sha:
    raise RuntimeError(
        "Official PDF SHA256 mismatch."
    )


with csv_path.open(
    encoding="utf-8-sig",
    newline=""
) as f:

    reader = csv.DictReader(f)
    csv_rows = list(reader)


categories = Counter(
    r["category"].strip()
    for r in csv_rows
)


print(
    "\n========== COMEDK 2024 ROUND 1 LAYOUT DISCOVERY =========="
)

print("CSV_SHA256:", csv_sha)
print("PDF_SHA256:", pdf_sha)
print("CSV_ROWS:", len(csv_rows))
print("CSV_GM:", categories.get("GM", 0))
print("CSV_KKR:", categories.get("KKR", 0))


if len(csv_rows) != 1196:
    raise RuntimeError(
        "Expected 1196 CSV rows."
    )

if categories.get("GM", 0) != 864:
    raise RuntimeError(
        "Expected 864 GM rows."
    )

if categories.get("KKR", 0) != 332:
    raise RuntimeError(
        "Expected 332 KKR rows."
    )


header_re = re.compile(
    r"^([A-Z]{2,4})[-–]"
)

college_re = re.compile(
    r"^E\d{3}$"
)

page_records = []


with pdfplumber.open(pdf_path) as doc:

    print("PDF_PAGES:", len(doc.pages))

    if len(doc.pages) != 112:
        raise RuntimeError(
            "Expected official PDF to contain 112 pages."
        )


    for page_no, page in enumerate(
        doc.pages,
        1
    ):

        words = page.extract_words()

        headers = []

        for word in words:

            text = word["text"].strip()

            match = header_re.match(text)

            if match:

                headers.append({
                    "code": match.group(1),
                    "text": text,
                    "x0": round(
                        float(word["x0"]),
                        2
                    ),
                    "top": round(
                        float(word["top"]),
                        2
                    ),
                })


        # Deduplicate repeated extraction of same code
        # while preserving left-to-right order.
        by_code = {}

        for item in sorted(
            headers,
            key=lambda x: (
                x["x0"],
                x["top"]
            )
        ):

            if item["code"] not in by_code:
                by_code[
                    item["code"]
                ] = item


        ordered_headers = list(
            by_code.values()
        )

        codes = [
            item["code"]
            for item in ordered_headers
        ]


        college_words = [
            word
            for word in words
            if college_re.match(
                word["text"].strip()
            )
        ]


        college_codes = [
            word["text"].strip()
            for word in college_words
        ]


        page_text = (
            page.extract_text()
            or ""
        )

        gm_count = len(
            re.findall(
                r"\bGM\b",
                page_text
            )
        )

        kkr_count = len(
            re.findall(
                r"\bKKR\b",
                page_text
            )
        )


        page_records.append({
            "page": page_no,
            "headers": codes,
            "header_count": len(codes),
            "college_anchor_count":
                len(college_codes),
            "unique_colleges":
                len(set(college_codes)),
            "gm_tokens": gm_count,
            "kkr_tokens": kkr_count,
        })


print(
    "\n========== PAGE HEADER MAP =========="
)

for item in page_records:

    print(
        "PAGE={:03d} HEADERS={} COLLEGE_ANCHORS={} "
        "UNIQUE_COLLEGES={} GM={} KKR={}".format(
            item["page"],
            "|".join(
                item["headers"]
            )
            if item["headers"]
            else "NONE",
            item["college_anchor_count"],
            item["unique_colleges"],
            item["gm_tokens"],
            item["kkr_tokens"],
        )
    )


print(
    "\n========== CONTIGUOUS LAYOUT GROUPS =========="
)

groups = []

start = 1
current = page_records[0]["headers"]


for index in range(
    1,
    len(page_records)
):

    headers = page_records[
        index
    ]["headers"]

    if headers != current:

        groups.append({
            "start_page": start,
            "end_page": index,
            "headers": current,
        })

        start = index + 1
        current = headers


groups.append({
    "start_page": start,
    "end_page": len(page_records),
    "headers": current,
})


for i, group in enumerate(
    groups,
    1
):

    print(
        "GROUP={} PAGES={}-{} HEADER_COUNT={} HEADERS={}".format(
            i,
            group["start_page"],
            group["end_page"],
            len(
                group["headers"]
            ),
            "|".join(
                group["headers"]
            )
            if group["headers"]
            else "NONE",
        )
    )


all_codes = []

for group in groups:
    all_codes.extend(
        group["headers"]
    )


unique_codes = []

for code in all_codes:

    if code not in unique_codes:
        unique_codes.append(
            code
        )


print(
    "\n========== COURSE CODE SUMMARY =========="
)

print(
    "UNIQUE_OFFICIAL_CODES:",
    len(unique_codes)
)

print(
    "OFFICIAL_CODES:",
    "|".join(unique_codes)
)


# Search entire PDF for notices / rename notes.
notice_patterns = [
    "CHANGED TO",
    "NOW CHANGED",
    "COURSE CODE",
    "ROBOTICS",
    "AUTOMATION",
]

notice_hits = []


with pdfplumber.open(pdf_path) as doc:

    for page_no, page in enumerate(
        doc.pages,
        1
    ):

        text = (
            page.extract_text()
            or ""
        )

        upper = text.upper()

        hits = [
            pattern
            for pattern in notice_patterns
            if pattern in upper
        ]

        if hits:

            # Only keep bottom/notice-like text fragments.
            lines = [
                line.strip()
                for line in text.splitlines()
                if any(
                    pattern in line.upper()
                    for pattern in notice_patterns
                )
            ]

            if lines:

                notice_hits.append({
                    "page": page_no,
                    "patterns": hits,
                    "lines": lines[:10],
                })


print(
    "\n========== POSSIBLE NOTICE / RENAME LINES =========="
)

if notice_hits:

    for item in notice_hits:

        print(
            "PAGE:",
            item["page"]
        )

        for line in item["lines"]:

            print(
                " ",
                line
            )

else:

    print(
        "NOTICE_LINES: NONE"
    )


stamp = datetime.now(
    timezone.utc
).strftime(
    "%Y%m%d-%H%M%S-%f"
)


report_path = (
    verify_dir /
    (
        "comedk-2024-r1-layout-v1-"
        + stamp
        + ".json"
    )
)


report = {
    "dataset":
        "COMEDK 2024 Round 1",

    "csv_sha256":
        csv_sha,

    "official_pdf_sha256":
        pdf_sha,

    "csv_rows":
        len(csv_rows),

    "gm":
        categories.get(
            "GM",
            0
        ),

    "kkr":
        categories.get(
            "KKR",
            0
        ),

    "pdf_pages":
        112,

    "layout_groups":
        groups,

    "unique_official_course_codes":
        unique_codes,

    "unique_official_course_code_count":
        len(unique_codes),

    "possible_notice_lines":
        notice_hits,

    "numeric_reconciliation":
        "NOT_YET_PERFORMED",

    "database_validation":
        "NOT_YET_PERFORMED",

    "final_verdict":
        "NEEDS_REVIEW",

    "database_writes":
        0,

    "source_csv_modified":
        False,

    "publication_authorized":
        False,

    "created_at_utc":
        datetime.now(
            timezone.utc
        ).isoformat(),
}


with report_path.open(
    "x",
    encoding="utf-8"
) as f:

    json.dump(
        report,
        f,
        indent=2,
        ensure_ascii=False
    )


print(
    "\n========== LAYOUT DISCOVERY SUMMARY =========="
)

print(
    "PDF_PAGES:",
    112
)

print(
    "LAYOUT_GROUPS:",
    len(groups)
)

print(
    "UNIQUE_OFFICIAL_CODES:",
    len(unique_codes)
)

print(
    "REPORT:",
    report_path
)

print(
    "NUMERIC_RECONCILIATION: PENDING"
)

print(
    "DATABASE_WRITES: NONE"
)

print(
    "SOURCE_CSV_CHANGES: NONE"
)

print(
    "PUBLICATION: NONE"
)

print(
    "FINAL_VERDICT: NEEDS_REVIEW"
)
