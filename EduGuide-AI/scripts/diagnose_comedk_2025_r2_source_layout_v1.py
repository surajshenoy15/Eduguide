import hashlib
import re
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

import pdfplumber


pdf_path = Path(sys.argv[1])

EXPECTED_PAGES = 70

BLOCKS = [
    (1, 7),
    (8, 14),
    (15, 21),
    (22, 28),
    (29, 35),
    (36, 42),
    (43, 49),
    (50, 56),
    (57, 63),
    (64, 70),
]


def normalize(text):
    return " ".join(
        (text or "").split()
    )


def center_x(word):
    return (
        float(word["x0"])
        +
        float(word["x1"])
    ) / 2.0


def detect_headers(words):

    header_words = [
        word
        for word in words
        if float(word["top"]) <= 190.0
    ]

    found = defaultdict(list)

    for index, word in enumerate(
        header_words
    ):

        text = word["text"].strip()

        direct = re.match(
            r"^([A-Z]{2,4})[-–]",
            text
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
                    "x0": float(word["x0"]),
                    "center": center_x(word),
                    "top": float(word["top"]),
                    "text": text,
                    "mode": "DIRECT",
                })

            continue


        if not re.fullmatch(
            r"[A-Z]{2,4}",
            text
        ):
            continue


        code = text

        if code in {
            "GM",
            "KKR",
            "PAGE",
            "SEAT",
        }:
            continue


        for following in header_words[
            index + 1:
            index + 8
        ]:

            if abs(
                float(following["top"])
                -
                float(word["top"])
            ) > 5.0:
                continue


            gap = (
                float(following["x0"])
                -
                float(word["x1"])
            )

            if not (
                -3.0 <= gap <= 18.0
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

                found[code].append({
                    "x0":
                        float(word["x0"]),

                    "center":
                        center_x(word),

                    "top":
                        float(word["top"]),

                    "text":
                        text,

                    "mode":
                        "SPLIT",
                })

                break


    result = {}

    for code, candidates in found.items():

        result[code] = sorted(
            candidates,
            key=lambda item: (
                item["top"],
                item["x0"],
            )
        )[0]


    return result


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
            f"Expected 70 pages, found {pages}"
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

        "ROUND_2":
            "Round 2" in first_text,

        "CUTOFF":
            (
                "Cut Off" in first_text
                or
                "Cut-off" in first_text
            ),

        "DATE_12_08_2025":
            "12.08.2025" in first_text,

        "HAS_KKR":
            "KKR" in first_text,
    }


    for key, value in checks.items():

        print(
            key
            + "="
            + str(value).upper()
        )


    print(
        "FIRST_PAGE_TITLE="
        + first_text[:180]
    )

    print(
        "LAST_PAGE_TEXT="
        + last_text[-180:]
    )


    if not all(checks.values()):

        raise RuntimeError(
            "Official Round 2 PDF identity validation failed."
        )


    all_stable_codes = []

    block_layouts = []


    print(
        "\n========== PHYSICAL HEADER BLOCKS =========="
    )


    for block_number, (
        start_page,
        end_page
    ) in enumerate(
        BLOCKS,
        1
    ):

        occurrences = defaultdict(
            list
        )


        for page_no in range(
            start_page,
            end_page + 1
        ):

            words = (
                doc.pages[
                    page_no - 1
                ]
                .extract_words()
            )

            headers = detect_headers(
                words
            )


            for code, item in headers.items():

                occurrences[
                    code
                ].append({
                    "page":
                        page_no,

                    **item,
                })


        stable = []


        for code, items in occurrences.items():

            pages_seen = len({
                item["page"]
                for item in items
            })


            if pages_seen != 7:
                continue


            centers = [
                item["center"]
                for item in items
            ]


            stable.append({
                "code":
                    code,

                "pages":
                    pages_seen,

                "median_x":
                    statistics.median(
                        centers
                    ),

                "min_x":
                    min(centers),

                "max_x":
                    max(centers),
            })


        stable.sort(
            key=lambda item:
                item["median_x"]
        )


        codes = [
            item["code"]
            for item in stable
        ]


        block_layouts.append(
            codes
        )


        print(
            "BLOCK={} PAGES={}-{} STABLE_COUNT={} HEADERS={}".format(
                block_number,
                start_page,
                end_page,
                len(codes),
                "|".join(codes)
                    if codes
                    else "NONE",
            )
        )


        for item in stable:

            print(
                "  {} | PAGES={} | MEDIAN_X={:.3f} | RANGE={:.3f}-{:.3f}".format(
                    item["code"],
                    item["pages"],
                    item["median_x"],
                    item["min_x"],
                    item["max_x"],
                )
            )


        all_stable_codes.extend(
            codes
        )


    unique_codes = list(
        dict.fromkeys(
            all_stable_codes
        )
    )


    duplicate_codes = [
        code
        for code, count
        in Counter(
            all_stable_codes
        ).items()
        if count > 1
    ]


    block_sizes = [
        len(codes)
        for codes in block_layouts
    ]


    print(
        "\n========== GLOBAL LAYOUT SUMMARY =========="
    )

    print(
        "LAYOUT_BLOCKS="
        + str(
            len(block_layouts)
        )
    )

    print(
        "BLOCK_COLUMN_COUNTS="
        + "|".join(
            str(x)
            for x in block_sizes
        )
    )

    print(
        "TOTAL_STABLE_BLOCK_COLUMNS="
        + str(
            len(
                all_stable_codes
            )
        )
    )

    print(
        "UNIQUE_STABLE_CODES="
        + str(
            len(
                unique_codes
            )
        )
    )

    print(
        "STABLE_CODE_UNIVERSE="
        + "|".join(
            unique_codes
        )
    )

    print(
        "DUPLICATE_STABLE_CODES="
        + (
            "|".join(
                duplicate_codes
            )
            if duplicate_codes
            else "NONE"
        )
    )


    if len(block_layouts) != 10:
        raise RuntimeError(
            "Expected ten Round 2 layout blocks."
        )


    if len(unique_codes) != 69:
        raise RuntimeError(
            f"Expected 69 unique course codes, found {len(unique_codes)}."
        )


    if duplicate_codes:
        raise RuntimeError(
            "Course code appears in multiple physical blocks."
        )


    if block_sizes != [
        7,7,7,7,7,7,7,7,7,6
    ]:
        raise RuntimeError(
            "Unexpected Round 2 block column counts: "
            + repr(block_sizes)
        )


    print(
        "OFFICIAL_PDF_IDENTITY=PASS"
    )

    print(
        "LAYOUT_DISCOVERY=PASS"
    )