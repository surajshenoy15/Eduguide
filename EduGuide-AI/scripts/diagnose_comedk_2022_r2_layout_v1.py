import hashlib
import re
import sys
from collections import Counter
from pathlib import Path

import pdfplumber


pdf_path = Path(sys.argv[1])

EXPECTED_PDF_SHA = (
    "bc03d205a37839bf157ee2fd30225ef2"
    "d493178a4be318353828dca0f5afd393"
)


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


if sha256(pdf_path) != EXPECTED_PDF_SHA:
    raise RuntimeError(
        "Official PDF checksum mismatch."
    )


with pdfplumber.open(pdf_path) as doc:

    page_count = len(doc.pages)

    print(
        "PDF_PAGES="
        + str(page_count)
    )


    # ==============================================
    # IDENTITY
    # ==============================================

    first_text = norm(
        " ".join(
            (
                doc.pages[i].extract_text()
                or ""
            )
            for i in range(
                min(3, page_count)
            )
        )
    )

    lower = first_text.lower()

    identity = {
        "engineering":
            "engineering" in lower,

        "year_2022":
            "2022" in lower,

        "round_2":
            (
                "round 2" in lower
                or
                "round-2" in lower
                or
                "round2" in lower
            ),

        "cutoff":
            (
                "cut off" in lower
                or
                "cut-off" in lower
                or
                "cutoff" in lower
            ),
    }


    print(
        "\n========== PDF IDENTITY =========="
    )

    for key, value in identity.items():
        print(
            key.upper()
            + "="
            + str(value).upper()
        )


    print(
        "IDENTITY_TEXT="
        + first_text[:700]
    )


    if not all(identity.values()):
        raise RuntimeError(
            "PDF identity validation failed."
        )


    # ==============================================
    # PAGE SIGNALS
    # ==============================================

    page_data = []

    total_college_codes = 0
    total_gm = 0
    total_hkr = 0
    total_kkr = 0
    total_numeric = 0


    print(
        "\n========== PAGE PHYSICAL SIGNALS =========="
    )


    for page_no, page in enumerate(
        doc.pages,
        1
    ):

        words = page.extract_words()


        college_codes = [
            w
            for w in words
            if re.fullmatch(
                r"E\d{3}",
                w["text"].strip()
            )
        ]


        gm_tokens = [
            w
            for w in words
            if (
                w["text"]
                .strip()
                .upper()
                ==
                "GM"
            )
        ]


        hkr_tokens = [
            w
            for w in words
            if (
                w["text"]
                .strip()
                .upper()
                ==
                "HKR"
            )
        ]


        kkr_tokens = [
            w
            for w in words
            if (
                w["text"]
                .strip()
                .upper()
                ==
                "KKR"
            )
        ]


        numeric_tokens = [
            w
            for w in words
            if re.fullmatch(
                r"\d+",
                w["text"].strip()
            )
        ]


        row_course_tokens = [
            w
            for w in words
            if re.match(
                r"^[A-Z]{2,4}[-–]",
                w["text"].strip()
            )
        ]


        total_college_codes += len(
            college_codes
        )

        total_gm += len(
            gm_tokens
        )

        total_hkr += len(
            hkr_tokens
        )

        total_kkr += len(
            kkr_tokens
        )

        total_numeric += len(
            numeric_tokens
        )


        item = {
            "page":
                page_no,

            "college_codes":
                len(college_codes),

            "gm":
                len(gm_tokens),

            "hkr":
                len(hkr_tokens),

            "kkr":
                len(kkr_tokens),

            "course_code_tokens":
                len(row_course_tokens),

            "numeric_tokens":
                len(numeric_tokens),
        }


        page_data.append(item)


        print(
            "PAGE={:02d} COLLEGE_CODES={} GM={} "
            "HKR={} KKR={} COURSE_CODE_TOKENS={} "
            "NUMERIC_TOKENS={}".format(
                page_no,
                item["college_codes"],
                item["gm"],
                item["hkr"],
                item["kkr"],
                item["course_code_tokens"],
                item["numeric_tokens"],
            )
        )


    print(
        "\n========== GLOBAL SIGNAL TOTALS =========="
    )

    print(
        "TOTAL_COLLEGE_CODE_TOKENS="
        + str(total_college_codes)
    )

    print(
        "TOTAL_GM_TOKENS="
        + str(total_gm)
    )

    print(
        "TOTAL_HKR_TOKENS="
        + str(total_hkr)
    )

    print(
        "TOTAL_KKR_TOKENS="
        + str(total_kkr)
    )

    print(
        "TOTAL_NUMERIC_TOKENS="
        + str(total_numeric)
    )


    # ==============================================
    # FIRST-PAGE HEADER SAMPLE
    # ==============================================

    print(
        "\n========== FIRST PAGE HEADER SAMPLE =========="
    )


    first_words = (
        doc.pages[0]
        .extract_words()
    )


    for word in first_words:

        top = float(
            word["top"]
        )

        if not (
            45.0
            <=
            top
            <=
            115.0
        ):
            continue


        print(
            "TEXT={!r} X0={:.2f} X1={:.2f} TOP={:.2f}".format(
                word["text"],
                float(word["x0"]),
                float(word["x1"]),
                top,
            )
        )


    # ==============================================
    # REPEATING PAGE-PATTERN DISCOVERY
    #
    # We compare only ordered college codes and
    # category tokens to discover page blocks.
    # ==============================================

    page_sequences = {}


    for page_no, page in enumerate(
        doc.pages,
        1
    ):

        words = page.extract_words()


        college_words = [
            w
            for w in words
            if re.fullmatch(
                r"E\d{3}",
                w["text"].strip()
            )
        ]


        category_words = [
            w
            for w in words
            if (
                w["text"]
                .strip()
                .upper()
                in {
                    "GM",
                    "HKR",
                    "KKR",
                }
            )
        ]


        college_words.sort(
            key=lambda w: (
                float(w["top"]),
                float(w["x0"]),
            )
        )


        category_words.sort(
            key=lambda w: (
                float(w["top"]),
                float(w["x0"]),
            )
        )


        page_sequences[
            page_no
        ] = {
            "colleges":
                tuple(
                    w["text"]
                    .strip()
                    .upper()
                    for w
                    in college_words
                ),

            "categories":
                tuple(
                    w["text"]
                    .strip()
                    .upper()
                    for w
                    in category_words
                ),
        }


    # Discover exact repeated layouts.
    groups = []

    assigned = set()


    for page_no in range(
        1,
        page_count + 1
    ):

        if page_no in assigned:
            continue


        group = [
            page_no
        ]

        assigned.add(
            page_no
        )


        ref = page_sequences[
            page_no
        ]


        for other in range(
            page_no + 1,
            page_count + 1
        ):

            if other in assigned:
                continue


            if (
                page_sequences[other]
                ==
                ref
            ):

                group.append(
                    other
                )

                assigned.add(
                    other
                )


        groups.append(
            group
        )


    print(
        "\n========== REPEATED PAGE PATTERNS =========="
    )

    print(
        "UNIQUE_PAGE_PATTERNS="
        + str(
            len(groups)
        )
    )


    for index, group in enumerate(
        groups,
        1
    ):

        print(
            "PATTERN={} PAGES={} COUNT={}".format(
                index,
                ",".join(
                    str(page)
                    for page
                    in group
                ),
                len(group),
            )
        )


    # ==============================================
    # MATRIX / ROW TABLE CLASSIFICATION
    # ==============================================

    first_top_text = norm(
        " ".join(
            word["text"]
            for word
            in first_words
            if float(
                word["top"]
            )
            <=
            115.0
        )
    ).lower()


    has_seat_category = (
        "seat category"
        in first_top_text
    )


    has_college_name = (
        "college name"
        in first_top_text
    )


    has_course_name = (
        "course name"
        in first_top_text
    )


    has_college_code = (
        "college code"
        in first_top_text
    )


    # 2022 R1 matrix showed many full course-name
    # headers across the X axis and repeated college
    # sequences.
    likely_matrix = (
        has_seat_category
        and
        total_college_codes
        >
        390
    )


    likely_row_table = (
        has_college_name
        and
        has_course_name
        and
        total_college_codes
        <=
        450
    )


    if likely_matrix:

        detected = (
            "COURSE_MATRIX"
        )

        strategy = (
            "MATRIX_GEOMETRY_WITH_GM_ROWS"
        )


    elif likely_row_table:

        detected = (
            "ROW_TABLE"
        )

        strategy = (
            "ROW_TABLE_GEOMETRY"
        )


    else:

        detected = (
            "UNKNOWN_NEEDS_REVIEW"
        )

        strategy = (
            "DEEPER_LAYOUT_DIAGNOSTIC"
        )


    print(
        "\n========== FORMAT CLASSIFICATION =========="
    )

    print(
        "HAS_SEAT_CATEGORY_HEADER="
        + str(
            has_seat_category
        ).upper()
    )

    print(
        "HAS_COLLEGE_NAME_HEADER="
        + str(
            has_college_name
        ).upper()
    )

    print(
        "HAS_COLLEGE_CODE_HEADER="
        + str(
            has_college_code
        ).upper()
    )

    print(
        "HAS_COURSE_NAME_HEADER="
        + str(
            has_course_name
        ).upper()
    )

    print(
        "DETECTED_FORMAT="
        + detected
    )

    print(
        "NEXT_VERIFIER_STRATEGY="
        + strategy
    )


    print(
        "\n========== SAFETY =========="
    )

    print(
        "PDF_IDENTITY=PASS"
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