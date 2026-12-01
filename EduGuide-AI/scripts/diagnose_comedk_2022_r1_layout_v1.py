import hashlib
import re
import sys
from collections import Counter
from pathlib import Path

import pdfplumber


pdf_path = Path(sys.argv[1])

EXPECTED_PDF_SHA = (
    "6d817296e0f5c4f61619ab13b5a9e667"
    "17f18dc6b3eb2aabdf765bb6724fc7f5"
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


def word_y(word):
    return (
        float(word["top"])
        +
        float(word["bottom"])
    ) / 2.0


if sha256(pdf_path) != EXPECTED_PDF_SHA:
    raise RuntimeError(
        "Official PDF checksum mismatch."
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


    first_pages_text = norm(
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


    lower = (
        first_pages_text
        .lower()
    )


    engineering = (
        "engineering"
        in lower
    )

    year_2022 = (
        "2022"
        in lower
    )

    round1 = (
        "round 1"
        in lower
        or
        "round-1"
        in lower
        or
        "round1"
        in lower
    )

    cutoff = (
        "cut-off"
        in lower
        or
        "cut off"
        in lower
        or
        "cutoff"
        in lower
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
        "YEAR_2022="
        + str(
            year_2022
        ).upper()
    )

    print(
        "ROUND_1="
        + str(
            round1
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
        + first_pages_text[:500]
    )


    identity_pass = (
        engineering
        and
        year_2022
        and
        round1
        and
        cutoff
    )


    if not identity_pass:

        raise RuntimeError(
            "PDF identity did not safely confirm "
            "COMEDK Engineering 2022 Round 1 cutoff."
        )


    # ==================================================
    # FIRST-PAGE HEADER INSPECTION
    # ==================================================

    first_words = (
        doc.pages[0]
        .extract_words()
    )


    top_words = [
        word
        for word in first_words
        if float(
            word["top"]
        ) <= 280.0
    ]


    print(
        "\n========== FIRST PAGE TOP WORDS =========="
    )


    for word in top_words:

        value = (
            word["text"]
            .strip()
        )

        if not value:
            continue

        print(
            "TEXT={!r} X0={:.2f} X1={:.2f} TOP={:.2f}".format(
                value,
                float(
                    word["x0"]
                ),
                float(
                    word["x1"]
                ),
                float(
                    word["top"]
                ),
            )
        )


    top_text = norm(
        " ".join(
            word["text"]
            for word in top_words
        )
    ).lower()


    has_college_code_header = (
        "college code"
        in top_text
    )

    has_college_name_header = (
        "college name"
        in top_text
    )

    has_course_name_header = (
        "course name"
        in top_text
    )

    has_cutoff_header = (
        "cutoff"
        in top_text
        or
        "cut-off"
        in top_text
        or
        "cut off"
        in top_text
    )


    header_gm_words = [
        word
        for word in top_words
        if (
            word["text"]
            .strip()
            .upper()
            ==
            "GM"
        )
    ]


    header_kkr_words = [
        word
        for word in top_words
        if (
            word["text"]
            .strip()
            .upper()
            ==
            "KKR"
        )
    ]


    # Course-matrix-style top headers such as
    # CS-..., EC-..., AI-...
    matrix_header_tokens = []


    for word in top_words:

        value = (
            word["text"]
            .strip()
        )


        match = re.match(
            r"^([A-Z]{2,4})[-–]",
            value
        )


        if match:

            code = (
                match.group(1)
                .upper()
            )


            if code not in {
                "GM",
                "KKR",
            }:

                matrix_header_tokens.append({
                    "code":
                        code,

                    "text":
                        value,

                    "x0":
                        float(
                            word["x0"]
                        ),

                    "top":
                        float(
                            word["top"]
                        ),
                })


    print(
        "\n========== HEADER SIGNALS =========="
    )

    print(
        "HAS_COLLEGE_CODE_HEADER="
        + str(
            has_college_code_header
        ).upper()
    )

    print(
        "HAS_COLLEGE_NAME_HEADER="
        + str(
            has_college_name_header
        ).upper()
    )

    print(
        "HAS_COURSE_NAME_HEADER="
        + str(
            has_course_name_header
        ).upper()
    )

    print(
        "HAS_CUTOFF_HEADER="
        + str(
            has_cutoff_header
        ).upper()
    )

    print(
        "TOP_GM_HEADER_TOKENS="
        + str(
            len(
                header_gm_words
            )
        )
    )

    print(
        "TOP_KKR_HEADER_TOKENS="
        + str(
            len(
                header_kkr_words
            )
        )
    )

    print(
        "TOP_MATRIX_COURSE_TOKENS="
        + str(
            len(
                matrix_header_tokens
            )
        )
    )


    if matrix_header_tokens:

        print(
            "TOP_MATRIX_CODES="
            +
            "|".join(
                item["code"]
                for item
                in matrix_header_tokens
            )
        )


    # ==================================================
    # PAGE-BY-PAGE PHYSICAL SIGNALS
    # ==================================================

    total_college_codes = 0
    total_gm_tokens = 0
    total_kkr_tokens = 0

    page_signals = []


    print(
        "\n========== PAGE PHYSICAL SIGNALS =========="
    )


    for page_no, page in enumerate(
        doc.pages,
        1
    ):

        words = (
            page.extract_words()
        )


        college_codes = [
            word
            for word in words
            if re.fullmatch(
                r"E\d{3}",
                word[
                    "text"
                ].strip()
            )
        ]


        gm_tokens = [
            word
            for word in words
            if (
                word[
                    "text"
                ].strip()
                .upper()
                ==
                "GM"
            )
        ]


        kkr_tokens = [
            word
            for word in words
            if (
                word[
                    "text"
                ].strip()
                .upper()
                ==
                "KKR"
            )
        ]


        row_course_tokens = [
            word
            for word in words
            if re.match(
                r"^[A-Z]{2,4}[-–]",
                word[
                    "text"
                ].strip()
            )
        ]


        pure_numbers = [
            word
            for word in words
            if re.fullmatch(
                r"\d+",
                word[
                    "text"
                ].strip()
            )
        ]


        total_college_codes += len(
            college_codes
        )

        total_gm_tokens += len(
            gm_tokens
        )

        total_kkr_tokens += len(
            kkr_tokens
        )


        page_signals.append({
            "page":
                page_no,

            "college_codes":
                len(
                    college_codes
                ),

            "gm":
                len(
                    gm_tokens
                ),

            "kkr":
                len(
                    kkr_tokens
                ),

            "course_tokens":
                len(
                    row_course_tokens
                ),

            "numbers":
                len(
                    pure_numbers
                ),
        })


        print(
            "PAGE={:02d} COLLEGE_CODES={} GM={} KKR={} "
            "COURSE_CODE_TOKENS={} NUMERIC_TOKENS={}".format(
                page_no,
                len(
                    college_codes
                ),
                len(
                    gm_tokens
                ),
                len(
                    kkr_tokens
                ),
                len(
                    row_course_tokens
                ),
                len(
                    pure_numbers
                ),
            )
        )


    # ==================================================
    # FORMAT CLASSIFICATION
    # ==================================================

    row_table_headers = (
        has_college_code_header
        and
        has_college_name_header
        and
        has_course_name_header
    )


    if (
        row_table_headers
        and
        len(
            header_gm_words
        )
        >
        0
        and
        len(
            header_kkr_words
        )
        >
        0
    ):

        detected_format = (
            "ROW_TABLE_GM_KKR_COLUMNS"
        )


    elif (
        row_table_headers
        and
        has_cutoff_header
    ):

        detected_format = (
            "ROW_TABLE_SINGLE_CUTOFF"
        )


    elif len(
        matrix_header_tokens
    ) >= 3:

        detected_format = (
            "COURSE_MATRIX"
        )


    else:

        detected_format = (
            "UNKNOWN_NEEDS_REVIEW"
        )


    print(
        "\n========== GLOBAL SIGNAL TOTALS =========="
    )

    print(
        "TOTAL_COLLEGE_CODE_TOKENS="
        + str(
            total_college_codes
        )
    )

    print(
        "TOTAL_GM_TOKENS="
        + str(
            total_gm_tokens
        )
    )

    print(
        "TOTAL_KKR_TOKENS="
        + str(
            total_kkr_tokens
        )
    )


    print(
        "\n========== FORMAT CLASSIFICATION =========="
    )

    print(
        "DETECTED_FORMAT="
        + detected_format
    )


    if detected_format == (
        "ROW_TABLE_GM_KKR_COLUMNS"
    ):

        print(
            "NEXT_VERIFIER_STRATEGY="
            "PHYSICAL_ROW_TABLE_WITH_GM_KKR_CUTOFF_COLUMNS"
        )


    elif detected_format == (
        "ROW_TABLE_SINGLE_CUTOFF"
    ):

        print(
            "NEXT_VERIFIER_STRATEGY="
            "PHYSICAL_ROW_TABLE_WITH_CATEGORY_ROWS_OR_SINGLE_CUTOFF"
        )


    elif detected_format == (
        "COURSE_MATRIX"
    ):

        print(
            "NEXT_VERIFIER_STRATEGY="
            "MATRIX_COLUMN_GEOMETRY"
        )


    else:

        print(
            "NEXT_VERIFIER_STRATEGY="
            "MANUAL_LAYOUT_DIAGNOSTIC_REQUIRED"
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