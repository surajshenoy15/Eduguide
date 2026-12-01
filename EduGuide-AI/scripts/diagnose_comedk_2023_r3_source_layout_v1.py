import re
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

import pdfplumber


pdf_path = Path(sys.argv[1])


def norm(text):
    return " ".join(
        str(text or "")
        .replace("\n", " ")
        .split()
    )


def center_x(word):
    return (
        float(word["x0"])
        +
        float(word["x1"])
    ) / 2.0


def detect_headers(words):

    # Course-header area only.
    #
    # Deliberately does NOT reuse the old 2023 parser.
    # Supports:
    #
    #   CS-Computer...
    #
    # and split PDF extraction:
    #
    #   CS   -
    #
    header_words = [
        word
        for word in words
        if float(word["top"]) <= 210.0
    ]

    found = defaultdict(list)

    excluded = {
        "GM",
        "KKR",
        "PAGE",
        "SEAT",
        "ROUND",
    }

    for index, word in enumerate(
        header_words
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

            if code not in excluded:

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


        if not re.fullmatch(
            r"[A-Z]{2,4}",
            value
        ):
            continue


        if value in excluded:
            continue


        for following in header_words[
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
                -4.0
                <= gap
                <= 24.0
            ):
                continue


            next_value = (
                following["text"]
                .strip()
            )


            if (
                next_value in {
                    "-",
                    "–",
                }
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


    for code, candidates in found.items():

        anchors[code] = sorted(
            candidates,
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

    page_count = len(
        doc.pages
    )


    print(
        "PDF_PAGES="
        + str(
            page_count
        )
    )


    identity_text = norm(
        " ".join(
            (
                doc.pages[index]
                .extract_text()
                or ""
            )
            for index in range(
                min(
                    3,
                    page_count
                )
            )
        )
    )


    identity_lower = (
        identity_text.lower()
    )


    engineering = (
        "engineering"
        in identity_lower
    )

    round3 = (
        "round 3"
        in identity_lower
        or
        "round-3"
        in identity_lower
        or
        "round3"
        in identity_lower
    )

    cutoff = (
        "cut-off"
        in identity_lower
        or
        "cut off"
        in identity_lower
        or
        "cutoff"
        in identity_lower
    )


    print(
        "\n========== PDF IDENTITY =========="
    )

    print(
        "ENGINEERING="
        + str(
            engineering
        ).upper()
    )

    print(
        "ROUND_3="
        + str(
            round3
        ).upper()
    )

    print(
        "CUTOFF="
        + str(
            cutoff
        ).upper()
    )

    print(
        "IDENTITY_TEXT="
        + identity_text[:300]
    )


    if not (
        engineering
        and
        round3
        and
        cutoff
    ):

        raise RuntimeError(
            "PDF identity does not safely confirm COMEDK Engineering Round 3 cutoff."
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

        words = (
            page.extract_words()
        )


        headers = detect_headers(
            words
        )


        codes = tuple(
            code
            for code, _
            in headers
        )


        page_codes[
            page_no
        ] = codes


        page_anchors[
            page_no
        ] = {
            code: item
            for code, item
            in headers
        }


        print(
            "PAGE={:02d} COUNT={} HEADERS={}".format(
                page_no,
                len(
                    codes
                ),
                (
                    "|".join(
                        codes
                    )
                    if codes
                    else
                    "NONE"
                ),
            )
        )


    # ----------------------------------------------
    # Consecutive physical layout runs.
    # ----------------------------------------------

    runs = []


    if page_count:

        start = 1

        previous = page_codes[
            1
        ]


        for page_no in range(
            2,
            page_count + 1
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
                page_count,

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
                (
                    "|".join(
                        run["codes"]
                    )
                    if run["codes"]
                    else
                    "NONE"
                ),
            )
        )


    # ----------------------------------------------
    # Global header universe.
    # ----------------------------------------------

    unique_codes = []


    for page_no in range(
        1,
        page_count + 1
    ):

        for code in page_codes[
            page_no
        ]:

            if code not in unique_codes:

                unique_codes.append(
                    code
                )


    zero_pages = [
        page_no
        for page_no, codes
        in page_codes.items()
        if not codes
    ]


    print(
        "\n========== GLOBAL LAYOUT SUMMARY =========="
    )

    print(
        "LAYOUT_RUNS="
        + str(
            len(
                runs
            )
        )
    )

    print(
        "UNIQUE_PAGE_LAYOUTS="
        + str(
            len(
                set(
                    page_codes.values()
                )
            )
        )
    )

    print(
        "UNIQUE_COURSE_CODES="
        + str(
            len(
                unique_codes
            )
        )
    )

    print(
        "COURSE_CODE_UNIVERSE="
        + "|".join(
            unique_codes
        )
    )

    print(
        "ZERO_HEADER_PAGES="
        + (
            "|".join(
                str(page)
                for page
                in zero_pages
            )
            if zero_pages
            else
            "NONE"
        )
    )


    # ----------------------------------------------
    # Per-code physical consistency.
    # ----------------------------------------------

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


    for code in unique_codes:

        pages = code_pages[
            code
        ]

        centers = code_centers[
            code
        ]


        print(
            "{} | PAGES={} | PAGE_LIST={} | MEDIAN_X={:.3f} | RANGE={:.3f}-{:.3f}".format(
                code,
                len(
                    pages
                ),
                ",".join(
                    str(page)
                    for page
                    in pages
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


    print(
        "\n========== PAGE COLUMN DISTRIBUTION =========="
    )


    distribution = Counter(
        len(codes)
        for codes
        in page_codes.values()
    )


    for count, frequency in sorted(
        distribution.items()
    ):

        matching_pages = [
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
                    matching_pages
                ),
            )
        )


    if zero_pages:

        raise RuntimeError(
            "One or more pages contain no detectable course headers."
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