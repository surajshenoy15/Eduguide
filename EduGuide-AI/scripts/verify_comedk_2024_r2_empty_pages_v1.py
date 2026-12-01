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

target_pages = [
    8,
    16,
    24,
    32,
    40,
    48,
    56,
    64,
    72,
]


def sha256(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


if sha256(pdf_path) != expected_pdf_sha:
    raise RuntimeError(
        "Official PDF checksum mismatch."
    )


print(
    "\n========== COMEDK 2024 ROUND 2 EMPTY-PAGE DIAGNOSTIC =========="
)

print(
    "PDF_SHA256:",
    expected_pdf_sha
)


report_pages = {}


with pdfplumber.open(
    pdf_path
) as doc:

    if len(doc.pages) != 72:
        raise RuntimeError(
            "Expected 72-page PDF."
        )


    for page_no in target_pages:

        page = doc.pages[
            page_no - 1
        ]

        text = (
            page.extract_text(
                x_tolerance=2,
                y_tolerance=2
            )
            or ""
        )

        lines = [
            line.strip()
            for line in text.splitlines()
            if line.strip()
        ]


        words = page.extract_words()


        print(
            "\n============================================================"
        )

        print(
            "PAGE:",
            page_no
        )

        print(
            "TEXT_LINES:",
            len(
                lines
            )
        )

        print(
            "WORD_COUNT:",
            len(
                words
            )
        )


        print(
            "\nFIRST_TEXT_LINES:"
        )

        for line in lines[:20]:

            print(
                line
            )


        # --------------------------------------------
        # Detect any header-like code tokens anywhere
        # in the upper half of the page.
        # --------------------------------------------

        header_candidates = []


        for index, word in enumerate(
            words
        ):

            if float(
                word["top"]
            ) > 350.0:
                continue


            token = (
                word["text"]
                .strip()
            )


            direct = re.match(
                r"^([A-Z]{2,4})[-–]",
                token
            )


            if direct:

                header_candidates.append({
                    "code":
                        direct.group(1),

                    "token":
                        token,

                    "x0":
                        round(
                            float(
                                word["x0"]
                            ),
                            3
                        ),

                    "top":
                        round(
                            float(
                                word["top"]
                            ),
                            3
                        ),
                })

                continue


            if not re.fullmatch(
                r"[A-Z]{2,4}",
                token
            ):
                continue


            for following in words[
                index + 1:
                index + 6
            ]:

                if abs(
                    float(
                        following["top"]
                    )
                    -
                    float(
                        word["top"]
                    )
                ) > 4.0:
                    continue


                gap = (
                    float(
                        following["x0"]
                    )
                    -
                    float(
                        word["x1"]
                    )
                )


                if (
                    gap < -3.0
                    or
                    gap > 15.0
                ):
                    continue


                next_text = (
                    following["text"]
                    .strip()
                )


                if (
                    next_text == "-"
                    or
                    next_text == "–"
                    or
                    next_text.startswith("-")
                    or
                    next_text.startswith("–")
                ):

                    header_candidates.append({
                        "code":
                            token,

                        "token":
                            token + " [split]",

                        "x0":
                            round(
                                float(
                                    word["x0"]
                                ),
                                3
                            ),

                        "top":
                            round(
                                float(
                                    word["top"]
                                ),
                                3
                            ),
                    })

                    break


        dedup_headers = {}

        for item in sorted(
            header_candidates,
            key=lambda x: (
                x["x0"],
                x["top"]
            )
        ):

            if item[
                "code"
            ] not in dedup_headers:

                dedup_headers[
                    item["code"]
                ] = item


        print(
            "\nHEADER_CANDIDATES:"
        )

        if dedup_headers:

            for item in dedup_headers.values():

                print(
                    "CODE={} TOKEN={} X0={} TOP={}".format(
                        item["code"],
                        repr(
                            item["token"]
                        ),
                        item["x0"],
                        item["top"],
                    )
                )

        else:

            print(
                "NONE"
            )


        # --------------------------------------------
        # Find apparent data rows.
        # COMEDK college codes look like E001 etc.
        # --------------------------------------------

        college_lines = [
            line
            for line in lines
            if re.search(
                r"\bE\d{3}\b",
                line
            )
        ]


        gm_lines = [
            line
            for line in college_lines
            if re.search(
                r"\bGM\b",
                line
            )
        ]


        numeric_tokens = []


        for word in words:

            cleaned = (
                word["text"]
                .replace(
                    ",",
                    ""
                )
                .strip()
            )


            if re.fullmatch(
                r"\d{1,6}",
                cleaned
            ):

                numeric_tokens.append({
                    "value":
                        cleaned,

                    "x0":
                        round(
                            float(
                                word["x0"]
                            ),
                            3
                        ),

                    "x1":
                        round(
                            float(
                                word["x1"]
                            ),
                            3
                        ),

                    "top":
                        round(
                            float(
                                word["top"]
                            ),
                            3
                        ),
                })


        print(
            "\nCOLLEGE_ROW_LINES:",
            len(
                college_lines
            )
        )

        print(
            "GM_COLLEGE_ROW_LINES:",
            len(
                gm_lines
            )
        )

        print(
            "NUMERIC_TOKENS:",
            len(
                numeric_tokens
            )
        )


        if college_lines:

            print(
                "\nCOLLEGE_ROW_EXAMPLES:"
            )

            for line in college_lines[:12]:

                print(
                    line
                )


        print(
            "\nNUMERIC_TOKEN_EXAMPLES:"
        )

        for item in numeric_tokens[:25]:

            print(
                "VALUE={} X0={} X1={} TOP={}".format(
                    item["value"],
                    item["x0"],
                    item["x1"],
                    item["top"],
                )
            )


        # --------------------------------------------
        # Overall classification.
        # --------------------------------------------

        has_data_rows = (
            len(
                college_lines
            ) > 0
        )

        has_headers = (
            len(
                dedup_headers
            ) > 0
        )


        if (
            not has_data_rows
            and
            not has_headers
        ):

            classification = (
                "LIKELY_BLANK_OR_SEPARATOR"
            )

        elif (
            has_data_rows
            and
            not has_headers
        ):

            classification = (
                "DATA_CONTINUATION_WITHOUT_DETECTED_HEADER"
            )

        elif (
            has_data_rows
            and
            has_headers
        ):

            classification = (
                "DATA_PAGE_WITH_HEADER_OUTSIDE_V1_WINDOW"
            )

        else:

            classification = (
                "HEADER_OR_NONDATA_PAGE"
            )


        print(
            "\nCLASSIFICATION:",
            classification
        )


        report_pages[
            str(
                page_no
            )
        ] = {
            "text_line_count":
                len(
                    lines
                ),

            "word_count":
                len(
                    words
                ),

            "header_candidates":
                list(
                    dedup_headers.values()
                ),

            "college_row_lines":
                len(
                    college_lines
                ),

            "gm_college_row_lines":
                len(
                    gm_lines
                ),

            "numeric_token_count":
                len(
                    numeric_tokens
                ),

            "classification":
                classification,
        }


summary_counts = {}


for item in report_pages.values():

    status = item[
        "classification"
    ]

    summary_counts[
        status
    ] = (
        summary_counts.get(
            status,
            0
        )
        +
        1
    )


print(
    "\n========== EMPTY-PAGE CLASSIFICATION SUMMARY =========="
)


for key in sorted(
    summary_counts
):

    print(
        "{}: {}".format(
            key,
            summary_counts[
                key
            ]
        )
    )


stamp = datetime.now(
    timezone.utc
).strftime(
    "%Y%m%d-%H%M%S-%f"
)


report_path = (
    verify_dir /
    (
        "comedk-2024-r2-empty-pages-v1-"
        + stamp
        + ".json"
    )
)


report = {
    "dataset":
        "COMEDK 2024 Round 2 Phase 2",

    "official_pdf_sha256":
        expected_pdf_sha,

    "target_pages":
        target_pages,

    "pages":
        report_pages,

    "summary":
        summary_counts,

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
    "\n========== DIAGNOSTIC SUMMARY =========="
)

print(
    "TARGET_PAGES:",
    "|".join(
        str(x)
        for x in target_pages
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
