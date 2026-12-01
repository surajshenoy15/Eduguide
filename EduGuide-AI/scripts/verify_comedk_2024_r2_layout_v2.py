import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pdfplumber


root = Path(sys.argv[1])

pdf_path = (
    root /
    "data/verification/official-snapshots/"
    "comedk-2024-round2-phase2-official-20240807.pdf"
)

verify_dir = (
    root /
    "data/verification"
)

expected_pdf_sha = (
    "dd806d4b39608981f45e895259cda4b8"
    "56fe8c9ba9a0b475ca97fca43f871b30"
)


def sha256(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


if not pdf_path.is_file():
    raise RuntimeError(
        "Official Round 2 Phase 2 PDF missing."
    )

pdf_sha = sha256(
    pdf_path
)

if pdf_sha != expected_pdf_sha:
    raise RuntimeError(
        "Official PDF checksum mismatch."
    )


def detect_header_codes(page):

    words = [
        w
        for w in page.extract_words()
        if (
            float(w["top"]) >= 80.0
            and
            float(w["top"]) <= 350.0
        )
    ]

    candidates = []


    for index, word in enumerate(
        words
    ):

        text = (
            word["text"]
            .strip()
        )


        direct = re.match(
            r"^([A-Z]{2,4})[-–]",
            text
        )


        if direct:

            candidates.append({
                "code":
                    direct.group(1),

                "x0":
                    float(
                        word["x0"]
                    ),

                "x1":
                    float(
                        word["x1"]
                    ),

                "top":
                    float(
                        word["top"]
                    ),

                "token":
                    text,
            })

            continue


        if not re.fullmatch(
            r"[A-Z]{2,4}",
            text
        ):
            continue


        for following in words[
            index + 1:
            index + 5
        ]:

            top_gap = abs(
                float(
                    following["top"]
                )
                -
                float(
                    word["top"]
                )
            )

            if top_gap > 3.0:
                continue


            horizontal_gap = (
                float(
                    following["x0"]
                )
                -
                float(
                    word["x1"]
                )
            )

            if (
                horizontal_gap < -2.0
                or
                horizontal_gap > 12.0
            ):
                continue


            following_text = (
                following["text"]
                .strip()
            )


            if (
                following_text == "-"
                or
                following_text == "–"
                or
                following_text.startswith("-")
                or
                following_text.startswith("–")
            ):

                candidates.append({
                    "code":
                        text,

                    "x0":
                        float(
                            word["x0"]
                        ),

                    "x1":
                        float(
                            word["x1"]
                        ),

                    "top":
                        float(
                            word["top"]
                        ),

                    "token":
                        text + " [split-header]",
                })

                break


    candidates.sort(
        key=lambda item: (
            item["x0"],
            item["top"]
        )
    )


    dedup = {}

    for item in candidates:

        if item["code"] not in dedup:
            dedup[
                item["code"]
            ] = item


    ordered = sorted(
        dedup.values(),
        key=lambda item:
            item["x0"]
    )


    return ordered


print(
    "\n========== COMEDK 2024 ROUND 2 LAYOUT V2 =========="
)

print(
    "PDF_SHA256:",
    pdf_sha
)


page_map = {}

all_codes = []


with pdfplumber.open(
    pdf_path
) as doc:

    pages = len(
        doc.pages
    )

    print(
        "PDF_PAGES:",
        pages
    )

    if pages != 72:
        raise RuntimeError(
            "Expected 72-page official PDF."
        )


    for page_no, page in enumerate(
        doc.pages,
        1
    ):

        headers = detect_header_codes(
            page
        )

        codes = [
            item[
                "code"
            ]
            for item in headers
        ]


        page_map[
            page_no
        ] = {
            "codes":
                codes,

            "headers":
                headers,
        }


        for code in codes:

            if code not in all_codes:

                all_codes.append(
                    code
                )


        print(
            "PAGE={} HEADER_COUNT={} CODES={}".format(
                page_no,
                len(
                    codes
                ),
                "|".join(
                    codes
                )
            )
        )


print(
    "\n========== CONTIGUOUS HEADER BLOCKS =========="
)


blocks = []

block_start = 1
block_codes = tuple(
    page_map[
        1
    ][
        "codes"
    ]
)


for page_no in range(
    2,
    73
):

    codes = tuple(
        page_map[
            page_no
        ][
            "codes"
        ]
    )


    if codes != block_codes:

        blocks.append({
            "start":
                block_start,

            "end":
                page_no - 1,

            "codes":
                list(
                    block_codes
                ),
        })


        block_start = page_no
        block_codes = codes


blocks.append({
    "start":
        block_start,

    "end":
        72,

    "codes":
        list(
            block_codes
        ),
})


for index, block in enumerate(
    blocks,
    1
):

    print(
        "BLOCK={} PAGES={}-{} PAGE_COUNT={} "
        "HEADER_COUNT={} CODES={}".format(
            index,
            block[
                "start"
            ],
            block[
                "end"
            ],
            (
                block[
                    "end"
                ]
                -
                block[
                    "start"
                ]
                +
                1
            ),
            len(
                block[
                    "codes"
                ]
            ),
            "|".join(
                block[
                    "codes"
                ]
            )
        )
    )


print(
    "\n========== UNIQUE OFFICIAL COURSE CODES =========="
)

print(
    "UNIQUE_CODE_COUNT:",
    len(
        all_codes
    )
)

print(
    "UNIQUE_CODES:",
    "|".join(
        all_codes
    )
)


print(
    "\n========== HEADER CONSISTENCY CHECK =========="
)


empty_pages = [
    page_no
    for page_no in range(
        1,
        73
    )
    if not page_map[
        page_no
    ][
        "codes"
    ]
]


print(
    "EMPTY_HEADER_PAGES:",
    (
        "|".join(
            str(x)
            for x in empty_pages
        )
        if empty_pages
        else "NONE"
    )
)


duplicate_block_code_sets = []

seen_block_sets = {}


for index, block in enumerate(
    blocks,
    1
):

    key = tuple(
        block[
            "codes"
        ]
    )

    if key in seen_block_sets:

        duplicate_block_code_sets.append({
            "first_block":
                seen_block_sets[
                    key
                ],

            "duplicate_block":
                index,

            "codes":
                list(
                    key
                ),
        })

    else:

        seen_block_sets[
            key
        ] = index


print(
    "DUPLICATE_NONCONTIGUOUS_BLOCK_LAYOUTS:",
    len(
        duplicate_block_code_sets
    )
)


print(
    "\n========== POSSIBLE NOTICE / SPECIAL LINES =========="
)


notice_hits = []


with pdfplumber.open(
    pdf_path
) as doc:

    for page_no, page in enumerate(
        doc.pages,
        1
    ):

        text = (
            page.extract_text()
            or ""
        )

        for line in text.splitlines():

            upper = line.upper()

            if (
                "CHANGED TO" in upper
                or
                "CHANGE TO" in upper
                or
                "RENAMED" in upper
                or
                "NOW CHANGED" in upper
                or
                "NOTE:" in upper
            ):

                item = {
                    "page":
                        page_no,

                    "text":
                        line.strip(),
                }

                notice_hits.append(
                    item
                )

                print(
                    "PAGE={} TEXT={}".format(
                        page_no,
                        line.strip()
                    )
                )


if not notice_hits:

    print(
        "NONE"
    )


expected_blocks = [
    (1, 8, ["AD","AE","AG","AI","AL","AR","AS"]),
    (9, 16, ["AU","AVE","BD","BM","BP","BT","CA"]),
    (17, 24, ["CB","CBD","CC","CCA","CCS","CD","CE"]),
    (25, 32, ["CG","CH","CI","CK","CM","CNW","CO"]),
    (33, 40, ["COS","CS","CSD","CST","CU","CV","CY"]),
    (41, 48, ["DS","ECE","EC","EE","EIE","EI","ES"]),
    (49, 56, ["ET","IAR","IC","IDA","IM","INT","IP"]),
    (57, 64, ["IS","IST","MAE","MD","ME","MR","MT"]),
    (65, 72, ["PTE","RA","RI","TX","UE","VL","VLS"]),
]

layout_pass = True

if len(blocks) != 9:
    layout_pass = False

if len(all_codes) != 63:
    layout_pass = False

if empty_pages:
    layout_pass = False

if len(blocks) == 9:
    for index, expected in enumerate(expected_blocks):
        start, end, codes = expected
        actual = blocks[index]

        if (
            actual["start"] != start
            or
            actual["end"] != end
            or
            actual["codes"] != codes
        ):
            layout_pass = False

if not layout_pass:
    print(
        "\nLAYOUT_RECONCILIATION: NEEDS_REVIEW"
    )

    raise RuntimeError(
        "Corrected Round 2 layout does not match expected 9x8 structure."
    )

print(
    "\nLAYOUT_RECONCILIATION: PASS"
)

print(
    "LAYOUT_GROUPS: 9"
)

print(
    "PAGES_PER_GROUP: 8"
)

print(
    "OFFICIAL_COURSE_COLUMNS: 63"
)

print(
    "EMPTY_HEADER_PAGES_AFTER_FIX: 0"
)


stamp = datetime.now(
    timezone.utc
).strftime(
    "%Y%m%d-%H%M%S-%f"
)


report_path = (
    verify_dir /
    (
        "comedk-2024-r2-layout-v2-"
        + stamp
        + ".json"
    )
)


report = {
    "dataset":
        "COMEDK 2024 Round 2 Phase 2",

    "official_pdf_sha256":
        pdf_sha,

    "official_pdf_pages":
        72,

    "page_headers":
        {
            str(
                page_no
            ):
                page_map[
                    page_no
                ]
            for page_no in page_map
        },

    "blocks":
        blocks,

    "unique_official_course_codes":
        all_codes,

    "unique_official_course_code_count":
        len(
            all_codes
        ),

    "empty_header_pages":
        empty_pages,

    "duplicate_noncontiguous_block_layouts":
        duplicate_block_code_sets,

    "notice_hits":
        notice_hits,

    "database_writes":
        0,

    "source_csv_modified":
        False,

    "source_pdf_modified":
        False,

    "publication_authorized":
        False,

    "final_verdict":
        "NEEDS_REVIEW",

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
    "\n========== LAYOUT SUMMARY =========="
)

print(
    "PDF_PAGES: 72"
)

print(
    "CONTIGUOUS_BLOCKS:",
    len(
        blocks
    )
)

print(
    "UNIQUE_OFFICIAL_COURSE_CODES:",
    len(
        all_codes
    )
)

print(
    "EMPTY_HEADER_PAGES:",
    len(
        empty_pages
    )
)

print(
    "NOTICE_HITS:",
    len(
        notice_hits
    )
)

print(
    "REPORT:",
    report_path
)

print(
    "DATABASE_WRITES: NONE"
)

print(
    "SOURCE_CSV_CHANGES: NONE"
)

print(
    "SOURCE_PDF_CHANGES: NONE"
)

print(
    "PUBLICATION: NONE"
)

print(
    "FINAL_VERDICT: NEEDS_REVIEW"
)
