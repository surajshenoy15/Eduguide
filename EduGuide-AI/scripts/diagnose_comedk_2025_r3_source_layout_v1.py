import re
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

import pdfplumber


pdf_path = Path(sys.argv[1])

EXPECTED_PAGES = 80


def normalize(value):
    return " ".join(
        (value or "").split()
    )


def center_x(word):
    return (
        float(word["x0"])
        +
        float(word["x1"])
    ) / 2.0


def detect_headers(words):

    # Header columns occupy the right-hand side.
    # Avoid assumptions about exact y-position or
    # the number of pages in a layout block.
    candidates = [
        word
        for word in words
        if (
            float(word["x0"]) >= 350.0
            and
            float(word["top"]) <= 360.0
        )
    ]

    found = defaultdict(list)

    for index, word in enumerate(
        candidates
    ):

        value = (
            word["text"]
            .strip()
        )

        direct = re.match(
            r"^([A-Z]{2,4})[-–]",
            value
        )

        if direct:

            code = direct.group(1)

            if code not in {
                "GM",
                "KKR",
                "PAGE",
                "SEAT",
            }:

                found[code].append({
                    "x0":
                        float(word["x0"]),

                    "x1":
                        float(word["x1"]),

                    "center":
                        center_x(word),

                    "top":
                        float(word["top"]),

                    "text":
                        value,

                    "mode":
                        "DIRECT",
                })

            continue


        # Split header representation, e.g.
        # IAR   -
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

            if abs(
                float(following["top"])
                -
                float(word["top"])
            ) > 6.0:
                continue


            gap = (
                float(following["x0"])
                -
                float(word["x1"])
            )


            if not (
                -3.0 <= gap <= 22.0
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
                        center_x(word),

                    "top":
                        float(word["top"]),

                    "text":
                        value,

                    "mode":
                        "SPLIT",
                })

                break


    anchors = {}

    for code, items in found.items():

        anchors[code] = sorted(
            items,
            key=lambda item: (
                item["top"],
                item["x0"],
            )
        )[0]


    return sorted(
        anchors.items(),
        key=lambda pair:
            pair[1]["center"]
    )


with pdfplumber.open(
    pdf_path
) as doc:

    pages = len(doc.pages)

    print(
        "PDF_PAGES="
        + str(pages)
    )

    if pages != EXPECTED_PAGES:
        raise RuntimeError(
            f"Expected 80 pages, found {pages}"
        )


    first_text = normalize(
        doc.pages[0].extract_text()
    )

    last_text = normalize(
        doc.pages[-1].extract_text()
    )


    checks = {
        "ENGINEERING":
            "Engineering" in first_text,

        "ROUND_3":
            "Round 3" in first_text,

        "CUTOFF":
            (
                "Cut-off" in first_text
                or
                "Cut Off" in first_text
            ),

        "DATE_22_08_2025":
            (
                "22.08.25" in first_text
                or
                "22.08.2025" in first_text
            ),

        "HAS_GM":
            "GM" in first_text,
    }


    print(
        "\n========== PDF IDENTITY =========="
    )


    for key, value in checks.items():

        print(
            key
            + "="
            + str(value).upper()
        )


    print(
        "FIRST_PAGE_TITLE="
        + first_text[:200]
    )

    print(
        "LAST_PAGE_TEXT="
        + last_text[-200:]
    )


    if not all(checks.values()):

        raise RuntimeError(
            "Official Round 3 PDF identity validation failed."
        )


    page_codes = {}
    page_anchors = {}


    print(
        "\n========== PAGE-BY-PAGE HEADERS =========="
    )


    for page_no, page in enumerate(
        doc.pages,
        1
    ):

        words = (
            page.extract_words()
        )


        ordered = detect_headers(
            words
        )


        codes = tuple(
            code
            for code, _
            in ordered
        )


        page_codes[
            page_no
        ] = codes


        page_anchors[
            page_no
        ] = {
            code: item
            for code, item
            in ordered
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
    # Group consecutive pages with identical layout.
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
                (
                    run["end"]
                    -
                    run["start"]
                    +
                    1
                ),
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
    # Course code universe.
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


    layout_counter = Counter(
        page_codes.values()
    )


    print(
        "\n========== GLOBAL LAYOUT SUMMARY =========="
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
        "COURSE_CODE_UNIVERSE="
        + "|".join(
            all_codes
        )
    )


    # --------------------------------------------------
    # Course anchor consistency.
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

        pages_for_code = (
            code_pages[
                code
            ]
        )

        centers = (
            code_centers[
                code
            ]
        )


        print(
            "{} | PAGES={} | PAGE_LIST={} | MEDIAN_X={:.3f} | RANGE={:.3f}-{:.3f}".format(
                code,
                len(
                    pages_for_code
                ),
                ",".join(
                    str(page)
                    for page
                    in pages_for_code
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
    # Identify pages whose header detection looks odd.
    # Do not assume exact expected count yet.
    # --------------------------------------------------

    page_counts = Counter(
        len(codes)
        for codes
        in page_codes.values()
    )


    print(
        "\n========== PAGE COLUMN COUNTS =========="
    )


    for count, frequency in sorted(
        page_counts.items()
    ):

        pages_with_count = [
            str(page_no)
            for page_no, codes
            in page_codes.items()
            if len(codes) == count
        ]


        print(
            "COLUMN_COUNT={} PAGE_COUNT={} PAGES={}".format(
                count,
                frequency,
                ",".join(
                    pages_with_count
                ),
            )
        )


    zero_header_pages = [
        page_no
        for page_no, codes
        in page_codes.items()
        if not codes
    ]


    print(
        "ZERO_HEADER_PAGES="
        + (
            "|".join(
                str(page_no)
                for page_no
                in zero_header_pages
            )
            if zero_header_pages
            else "NONE"
        )
    )


    if zero_header_pages:

        raise RuntimeError(
            "Some PDF pages have no detected course headers."
        )


    print(
        "\nOFFICIAL_PDF_IDENTITY=PASS"
    )

    print(
        "ADAPTIVE_LAYOUT_DISCOVERY=PASS"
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