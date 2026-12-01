import hashlib
import re
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

import pdfplumber


pdf_path = Path(sys.argv[1])

EXPECTED_HASH = (
    "4134cc9addb077e594916c5ab8efb8c8"
    "a5be7feb4f3615262820f7343bdeb841"
)

EXPECTED_PAGES = 70


def sha256(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


def cx(word):
    return (
        float(word["x0"])
        +
        float(word["x1"])
    ) / 2.0


def detect_page_headers(words):

    # 2025 R2 clearly uses a different vertical/page
    # arrangement from R1. Do not assume header top.
    #
    # Header columns physically live on the right-hand
    # side of the page. Restrict x to avoid college names.
    candidates = [
        word
        for word in words
        if (
            350.0 <= float(word["x0"])
            and
            float(word["top"]) <= 360.0
        )
    ]

    found = defaultdict(list)

    for index, word in enumerate(candidates):

        value = word["text"].strip()

        # ----------------------------------------------
        # Normal token:
        # AI-Artificial
        # AE-
        # ECV-
        # ----------------------------------------------
        m = re.match(
            r"^([A-Z]{2,4})[-–]",
            value
        )

        if m:

            code = m.group(1)

            if code not in {
                "GM",
                "KKR",
                "PAGE",
                "SEAT",
            }:

                found[code].append({
                    "x0": float(word["x0"]),
                    "x1": float(word["x1"]),
                    "center": cx(word),
                    "top": float(word["top"]),
                    "text": value,
                    "mode": "DIRECT",
                })

            continue

        # ----------------------------------------------
        # Split token:
        #
        # IAR   -
        # IDA   -
        # ----------------------------------------------
        if not re.fullmatch(
            r"[A-Z]{2,4}",
            value
        ):
            continue

        if value in {
            "GM",
            "KKR",
            "PAGE",
            "SEAT",
        }:
            continue

        for following in candidates[
            index + 1:
            index + 10
        ]:

            top_gap = abs(
                float(following["top"])
                -
                float(word["top"])
            )

            if top_gap > 6.0:
                continue

            horizontal_gap = (
                float(following["x0"])
                -
                float(word["x1"])
            )

            if not (
                -3.0
                <= horizontal_gap
                <= 22.0
            ):
                continue

            next_value = (
                following["text"]
                .strip()
            )

            if (
                next_value == "-"
                or
                next_value == "–"
                or
                next_value.startswith("-")
                or
                next_value.startswith("–")
            ):

                found[value].append({
                    "x0":
                        float(word["x0"]),

                    "x1":
                        float(word["x1"]),

                    "center":
                        cx(word),

                    "top":
                        float(word["top"]),

                    "text":
                        value,

                    "mode":
                        "SPLIT",
                })

                break

    # ----------------------------------------------
    # A course header should be one physical anchor.
    # Prefer the leftmost/highest candidate.
    # ----------------------------------------------
    anchors = {}

    for code, items in found.items():

        anchors[code] = sorted(
            items,
            key=lambda item: (
                item["top"],
                item["x0"],
            )
        )[0]

    # Physical left -> right order is authoritative.
    ordered = sorted(
        anchors.items(),
        key=lambda pair:
            pair[1]["center"]
    )

    return ordered


if sha256(pdf_path) != EXPECTED_HASH:
    raise RuntimeError(
        "Official PDF checksum changed."
    )


with pdfplumber.open(pdf_path) as doc:

    if len(doc.pages) != EXPECTED_PAGES:
        raise RuntimeError(
            f"Expected 70 pages, found {len(doc.pages)}."
        )

    page_codes = {}
    page_anchors = {}

    print(
        "\n========== PAGE-BY-PAGE HEADER DISCOVERY =========="
    )

    for page_no, page in enumerate(
        doc.pages,
        1
    ):

        words = page.extract_words()

        ordered = detect_page_headers(
            words
        )

        codes = tuple(
            code
            for code, _ in ordered
        )

        page_codes[page_no] = codes

        page_anchors[page_no] = {
            code: item
            for code, item in ordered
        }

        print(
            "PAGE={:02d} COUNT={} HEADERS={}".format(
                page_no,
                len(codes),
                "|".join(codes)
                    if codes
                    else "NONE",
            )
        )


    # --------------------------------------------------
    # Group consecutive pages that genuinely have the
    # same physical course-column layout.
    # --------------------------------------------------

    runs = []

    start = 1
    previous = page_codes[1]

    for page_no in range(
        2,
        EXPECTED_PAGES + 1
    ):

        current = page_codes[
            page_no
        ]

        if current != previous:

            runs.append({
                "start":
                    start,

                "end":
                    page_no - 1,

                "codes":
                    previous,
            })

            start = page_no
            previous = current

    runs.append({
        "start":
            start,

        "end":
            EXPECTED_PAGES,

        "codes":
            previous,
    })


    print(
        "\n========== ADAPTIVE LAYOUT RUNS =========="
    )

    for index, run in enumerate(
        runs,
        1
    ):

        print(
            "RUN={} PAGES={}-{} PAGE_COUNT={} COLUMN_COUNT={} HEADERS={}".format(
                index,
                run["start"],
                run["end"],
                run["end"]
                    -
                    run["start"]
                    +
                    1,
                len(
                    run["codes"]
                ),
                "|".join(
                    run["codes"]
                )
                if run["codes"]
                else "NONE",
            )
        )


    # --------------------------------------------------
    # Find dominant/repeated page layouts.
    # --------------------------------------------------

    layout_counter = Counter(
        page_codes.values()
    )

    print(
        "\n========== REPEATED PAGE LAYOUTS =========="
    )

    for codes, count in sorted(
        layout_counter.items(),
        key=lambda item: (
            -item[1],
            item[0],
        )
    ):

        pages = [
            str(page_no)
            for page_no, page_layout
            in page_codes.items()
            if page_layout == codes
        ]

        print(
            "COUNT={} PAGES={} HEADERS={}".format(
                count,
                ",".join(pages),
                "|".join(codes)
                    if codes
                    else "NONE",
            )
        )


    # --------------------------------------------------
    # Universe of all physically detected codes.
    # --------------------------------------------------

    all_codes = []

    for page_no in range(
        1,
        EXPECTED_PAGES + 1
    ):

        for code in page_codes[
            page_no
        ]:

            if code not in all_codes:
                all_codes.append(
                    code
                )


    print(
        "\n========== GLOBAL COURSE CODE UNIVERSE =========="
    )

    print(
        "UNIQUE_DETECTED_CODES="
        + str(
            len(all_codes)
        )
    )

    print(
        "DETECTED_CODE_UNIVERSE="
        + "|".join(
            all_codes
        )
    )


    # --------------------------------------------------
    # Per-code presence + X position consistency.
    # --------------------------------------------------

    code_pages = defaultdict(
        list
    )

    code_centers = defaultdict(
        list
    )


    for page_no, anchors in (
        page_anchors.items()
    ):

        for code, item in anchors.items():

            code_pages[
                code
            ].append(
                page_no
            )

            code_centers[
                code
            ].append(
                item[
                    "center"
                ]
            )


    print(
        "\n========== COURSE ANCHOR SUMMARY =========="
    )

    for code in all_codes:

        pages = code_pages[
            code
        ]

        centers = code_centers[
            code
        ]

        print(
            "{} | PAGES={} | PAGE_LIST={} | MEDIAN_X={:.3f} | X_RANGE={:.3f}-{:.3f}".format(
                code,
                len(pages),
                ",".join(
                    str(page)
                    for page in pages
                ),
                statistics.median(
                    centers
                ),
                min(
                    centers
                ),
                max(
                    centers
                ),
            )
        )


    # --------------------------------------------------
    # Inspect pages with suspicious column counts.
    # Expected course sheets should normally have
    # 6 or 7 physical columns.
    # --------------------------------------------------

    suspicious_pages = [
        page_no
        for page_no, codes
        in page_codes.items()
        if len(codes) not in {
            6,
            7,
        }
    ]


    print(
        "\n========== SUSPICIOUS PAGES =========="
    )

    print(
        "SUSPICIOUS_PAGE_COUNT="
        + str(
            len(
                suspicious_pages
            )
        )
    )

    print(
        "SUSPICIOUS_PAGES="
        + (
            "|".join(
                str(page)
                for page in suspicious_pages
            )
            if suspicious_pages
            else "NONE"
        )
    )


    # --------------------------------------------------
    # Raw header words from suspicious pages, or from
    # first page if all pages look structurally valid.
    # --------------------------------------------------

    inspection_pages = (
        suspicious_pages[:10]
        if suspicious_pages
        else [1]
    )


    print(
        "\n========== RAW HEADER WORD INSPECTION =========="
    )

    for page_no in inspection_pages:

        words = (
            doc.pages[
                page_no - 1
            ]
            .extract_words()
        )

        possible = []

        for word in words:

            if float(word["x0"]) < 350.0:
                continue

            if float(word["top"]) > 360.0:
                continue

            value = (
                word["text"]
                .strip()
            )

            if (
                re.fullmatch(
                    r"[A-Z]{2,4}",
                    value
                )
                or
                re.match(
                    r"^[A-Z]{2,4}[-–]",
                    value
                )
                or
                value in {
                    "-",
                    "–",
                }
            ):

                possible.append(
                    word
                )


        possible.sort(
            key=lambda word: (
                float(
                    word[
                        "top"
                    ]
                ),
                float(
                    word[
                        "x0"
                    ]
                ),
            )
        )


        print(
            "\nPAGE={}".format(
                page_no
            )
        )


        for word in possible:

            print(
                "  TEXT={} X0={:.3f} X1={:.3f} TOP={:.3f}".format(
                    word[
                        "text"
                    ],
                    float(
                        word[
                            "x0"
                        ]
                    ),
                    float(
                        word[
                            "x1"
                        ]
                    ),
                    float(
                        word[
                            "top"
                        ]
                    ),
                )
            )


    print(
        "\n========== DIAGNOSTIC VERDICT =========="
    )

    print(
        "PDF_PAGES=70"
    )

    print(
        "LAYOUT_RUNS="
        + str(
            len(runs)
        )
    )

    print(
        "UNIQUE_PAGE_LAYOUTS="
        + str(
            len(
                layout_counter
            )
        )
    )

    print(
        "UNIQUE_COURSE_CODES="
        + str(
            len(
                all_codes
            )
        )
    )

    print(
        "HEADER_DIAGNOSTIC_V2=COMPLETE"
    )

print(
    "SOURCE_FILES_MODIFIED=NO"
)

print(
    "DATABASE_WRITES=NONE"
)

print(
    "PUBLICATION=NONE"
)