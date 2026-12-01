import hashlib
import json
import re
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

import pdfplumber


pdf_path = Path(sys.argv[1])

EXPECTED_HASH = (
    "92672f11486570efab5c49f4d5dce13e"
    "1f23f73c0a1b6427842b168b47085c5d"
)

EXPECTED_PAGES = 160

BLOCKS = [
    (1, 16),
    (17, 32),
    (33, 48),
    (49, 64),
    (65, 80),
    (81, 96),
    (97, 112),
    (113, 128),
    (129, 144),
    (145, 160),
]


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


def detect_header_codes(words):

    # Header descriptions in these COMEDK PDFs can extend
    # unusually far downward. We use a generous bound,
    # but only accept CODE-... relationships.
    header_words = [
        word
        for word in words
        if float(word["top"]) <= 350.0
    ]

    found = defaultdict(list)

    for index, word in enumerate(
        header_words
    ):

        text = (
            word["text"]
            .strip()
        )

        # ------------------------------------------
        # Form 1:
        # AD-Artificial
        # ECV-Electronics
        # ------------------------------------------

        direct = re.match(
            r"^([A-Z]{2,4})[-–]",
            text
        )

        if direct:

            code = direct.group(1)

            found[code].append({
                "x0":
                    float(word["x0"]),

                "x1":
                    float(word["x1"]),

                "center":
                    cx(word),

                "top":
                    float(word["top"]),

                "text":
                    text,

                "mode":
                    "DIRECT",
            })

            continue


        # ------------------------------------------
        # Form 2:
        # AR   -
        # AG   -Agriculture
        # ------------------------------------------

        if not re.fullmatch(
            r"[A-Z]{2,4}",
            text
        ):
            continue

        code = text

        # Obvious non-course labels.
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

            top_gap = abs(
                float(following["top"])
                -
                float(word["top"])
            )

            if top_gap > 5.0:
                continue

            horizontal_gap = (
                float(following["x0"])
                -
                float(word["x1"])
            )

            if horizontal_gap < -3.0:
                continue

            if horizontal_gap > 18.0:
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

                found[code].append({
                    "x0":
                        float(word["x0"]),

                    "x1":
                        float(word["x1"]),

                    "center":
                        cx(word),

                    "top":
                        float(word["top"]),

                    "text":
                        text,

                    "next_text":
                        following_text,

                    "mode":
                        "SPLIT",
                })

                break


    # One physical anchor per code/page.
    result = {}

    for code, candidates in found.items():

        chosen = sorted(
            candidates,
            key=lambda item: (
                item["top"],
                item["x0"],
            )
        )[0]

        result[code] = chosen

    return result


if sha256(pdf_path) != EXPECTED_HASH:
    raise RuntimeError(
        "Official PDF hash changed."
    )


with pdfplumber.open(
    pdf_path
) as doc:

    if len(doc.pages) != EXPECTED_PAGES:
        raise RuntimeError(
            "Expected 160 pages."
        )

    all_stable_codes = []

    print(
        "\n========== PHYSICAL HEADER ANALYSIS =========="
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

        page_results = {}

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

            headers = detect_header_codes(
                words
            )

            page_results[
                page_no
            ] = headers

            for code, item in headers.items():

                occurrences[
                    code
                ].append({
                    "page":
                        page_no,

                    **item,
                })


        stable = []

        near_stable = []

        for code, items in occurrences.items():

            count = len({
                item["page"]
                for item in items
            })

            centers = [
                item["center"]
                for item in items
            ]

            median_center = (
                statistics.median(
                    centers
                )
            )

            record = {
                "code":
                    code,

                "pages":
                    count,

                "median_x":
                    median_center,

                "min_x":
                    min(centers),

                "max_x":
                    max(centers),
            }

            if count == 16:
                stable.append(
                    record
                )

            elif count >= 12:
                near_stable.append(
                    record
                )


        stable.sort(
            key=lambda item:
                item["median_x"]
        )

        near_stable.sort(
            key=lambda item:
                item["median_x"]
        )


        print(
            "\nBLOCK={} PAGES={}-{}".format(
                block_number,
                start_page,
                end_page,
            )
        )

        print(
            "STABLE_HEADER_COUNT={}".format(
                len(stable)
            )
        )

        print(
            "STABLE_HEADERS={}".format(
                "|".join(
                    item["code"]
                    for item in stable
                )
                if stable
                else "NONE"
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


        print(
            "NEAR_STABLE_COUNT={}".format(
                len(near_stable)
            )
        )

        for item in near_stable:

            print(
                "  NEAR {} | PAGES={} | MEDIAN_X={:.3f}".format(
                    item["code"],
                    item["pages"],
                    item["median_x"],
                )
            )


        all_stable_codes.extend(
            item["code"]
            for item in stable
        )


        # ------------------------------------------
        # First page raw detected anchors
        # ------------------------------------------

        first = page_results[
            start_page
        ]

        print(
            "FIRST_PAGE_DETECTED_ANCHORS:"
        )

        anchors = sorted(
            first.items(),
            key=lambda pair:
                pair[1]["x0"]
        )

        for code, item in anchors:

            print(
                "  {} | X0={:.3f} | CENTER={:.3f} | TOP={:.3f} | MODE={} | TEXT={}".format(
                    code,
                    item["x0"],
                    item["center"],
                    item["top"],
                    item["mode"],
                    item["text"],
                )
            )


        # ------------------------------------------
        # Show suspicious uppercase/hyphen words
        # from first page header area so nothing
        # can remain hidden.
        # ------------------------------------------

        words = (
            doc.pages[
                start_page - 1
            ]
            .extract_words()
        )

        suspicious = []

        for word in words:

            if float(word["top"]) > 180.0:
                continue

            text = (
                word["text"]
                .strip()
            )

            if (
                re.fullmatch(
                    r"[A-Z]{2,4}",
                    text
                )
                or
                re.match(
                    r"^[A-Z]{2,4}[-–]",
                    text
                )
                or
                text in {
                    "-",
                    "–",
                }
            ):

                suspicious.append(
                    word
                )


        suspicious.sort(
            key=lambda word: (
                float(word["top"]),
                float(word["x0"]),
            )
        )


        print(
            "FIRST_PAGE_HEADER_WORDS:"
        )

        for word in suspicious:

            print(
                "  TEXT={} X0={:.3f} X1={:.3f} TOP={:.3f}".format(
                    word["text"],
                    float(word["x0"]),
                    float(word["x1"]),
                    float(word["top"]),
                )
            )


    unique_stable = list(
        dict.fromkeys(
            all_stable_codes
        )
    )

    duplicates = [
        code
        for code, count
        in Counter(
            all_stable_codes
        ).items()
        if count > 1
    ]


    print(
        "\n========== GLOBAL HEADER SUMMARY =========="
    )

    print(
        "BLOCK_COUNT=10"
    )

    print(
        "TOTAL_STABLE_BLOCK_COLUMNS={}".format(
            len(
                all_stable_codes
            )
        )
    )

    print(
        "UNIQUE_STABLE_CODES={}".format(
            len(
                unique_stable
            )
        )
    )

    print(
        "STABLE_CODE_UNIVERSE={}".format(
            "|".join(
                unique_stable
            )
        )
    )

    print(
        "DUPLICATE_STABLE_CODES={}".format(
            "|".join(
                duplicates
            )
            if duplicates
            else "NONE"
        )
    )

    print(
        "HEADER_DIAGNOSTIC=COMPLETE"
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