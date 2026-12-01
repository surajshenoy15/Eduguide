import csv
import hashlib
import re
import sys
from collections import defaultdict
from pathlib import Path

import pdfplumber


root = Path(sys.argv[1])

csv_path = (
    root /
    "data/historical/COMEDK_2023_Round3.csv"
)

pdf_path = (
    root /
    "data/pdfs/comedk/"
    "COMEDK ROUND 3 2023 OFFICIAL.pdf"
)


EXPECTED_CSV_SHA = (
    "2460777b32657b2cc2fb63385bec24d05"
    "b8e242ffb1ea775a013ef6a9d917830"
)

EXPECTED_PDF_SHA = (
    "c4f04a6b6dc9b7f5fe54fdcd5bdde35"
    "a43d1777d3d9387b787ce73636f421bdd"
)


TARGETS = [
    ("E001", 63649),
    ("E012", 77098),
    ("E019", 7559),
    ("E027", 21385),
    ("E032", 26160),
    ("E040", 4405),
    ("E042", 20447),
    ("E062", 58133),
    ("E073", 30847),
    ("E086", 10711),
    ("E095", 15818),
    ("E145", 70278),
    ("E171", 27631),
    ("E194", 68829),
]


def sha256(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


def cy(word):
    return (
        float(word["top"])
        +
        float(word["bottom"])
    ) / 2.0


def cx(word):
    return (
        float(word["x0"])
        +
        float(word["x1"])
    ) / 2.0


if sha256(csv_path) != EXPECTED_CSV_SHA:
    raise RuntimeError(
        "CSV checksum mismatch."
    )

if sha256(pdf_path) != EXPECTED_PDF_SHA:
    raise RuntimeError(
        "PDF checksum mismatch."
    )


with csv_path.open(
    encoding="utf-8-sig",
    newline=""
) as f:

    csv_rows = list(
        csv.DictReader(f)
    )


csv_lookup = {
    (
        row["college_code"].strip().upper(),
        int(row["closing_rank"])
    ): row
    for row in csv_rows
}


for target in TARGETS:

    if target not in csv_lookup:
        raise RuntimeError(
            f"Target missing from locked CSV: {target}"
        )


print(
    "CSV_SHA256="
    + EXPECTED_CSV_SHA
)

print(
    "PDF_SHA256="
    + EXPECTED_PDF_SHA
)

print(
    "TARGET_COUNT="
    + str(len(TARGETS))
)


with pdfplumber.open(
    pdf_path
) as doc:

    if len(doc.pages) != 18:
        raise RuntimeError(
            f"Expected 18 pages, found {len(doc.pages)}"
        )


    first_words = (
        doc.pages[0]
        .extract_words()
    )


    course_header = [
        w
        for w in first_words
        if w["text"].strip().lower()
        == "course"
    ][0]


    cutoff_header = [
        w
        for w in first_words
        if w["text"].strip().lower()
        == "cutoff"
    ][0]


    COURSE_X_MIN = (
        float(course_header["x0"])
        - 20.0
    )

    CUTOFF_X_MIN = (
        float(cutoff_header["x0"])
        - 30.0
    )


    print(
        "COURSE_X_MIN="
        + str(round(COURSE_X_MIN, 3))
    )

    print(
        "CUTOFF_X_MIN="
        + str(round(CUTOFF_X_MIN, 3))
    )


    occurrences = defaultdict(list)


    # --------------------------------------------------
    # Scan every page for the exact 14 closing-rank
    # values, without applying the V2 cutoff-column
    # filter.
    # --------------------------------------------------

    target_rank_values = {
        rank
        for _, rank in TARGETS
    }


    for page_no, page in enumerate(
        doc.pages,
        1
    ):

        words = page.extract_words()


        cutoff_headers = [
            word
            for word in words
            if (
                word["text"]
                .strip()
                .lower()
                ==
                "cutoff"
            )
        ]


        if cutoff_headers:

            page_header_bottom = min(
                float(
                    word["bottom"]
                )
                for word
                in cutoff_headers
            )

        else:

            page_header_bottom = 0.0


        college_words = [
            word
            for word in words
            if re.fullmatch(
                r"E\d{3}",
                word["text"].strip()
            )
        ]


        course_words = [
            word
            for word in words
            if re.match(
                r"^[A-Z]{2,4}[-–]",
                word["text"].strip()
            )
        ]


        numeric_words = [
            word
            for word in words
            if re.fullmatch(
                r"\d+",
                word["text"].strip()
            )
        ]


        for rank_word in numeric_words:

            rank = int(
                rank_word["text"]
            )


            if rank not in target_rank_values:
                continue


            rank_y = cy(
                rank_word
            )


            nearest_colleges = sorted(
                (
                    abs(
                        cy(word)
                        -
                        rank_y
                    ),
                    word["text"].strip(),
                    float(word["x0"]),
                    cy(word),
                )
                for word in college_words
            )


            nearest_courses = sorted(
                (
                    abs(
                        cy(word)
                        -
                        rank_y
                    ),
                    word["text"].strip(),
                    float(word["x0"]),
                    cy(word),
                )
                for word in course_words
            )


            nearest_college = (
                nearest_colleges[0]
                if nearest_colleges
                else None
            )


            nearest_course = (
                nearest_courses[0]
                if nearest_courses
                else None
            )


            occurrences[
                rank
            ].append({
                "page":
                    page_no,

                "rank":
                    rank,

                "rank_x0":
                    float(
                        rank_word["x0"]
                    ),

                "rank_x1":
                    float(
                        rank_word["x1"]
                    ),

                "rank_center_x":
                    cx(
                        rank_word
                    ),

                "rank_y":
                    rank_y,

                "page_header_bottom":
                    page_header_bottom,

                "page_height":
                    float(
                        page.height
                    ),

                "x_filter_pass":
                    float(
                        rank_word["x0"]
                    )
                    >=
                    CUTOFF_X_MIN,

                "top_filter_pass":
                    float(
                        rank_word["top"]
                    )
                    >
                    page_header_bottom
                    + 3.0,

                "bottom_filter_pass":
                    float(
                        rank_word["bottom"]
                    )
                    <
                    float(page.height)
                    - 25.0,

                "nearest_college":
                    (
                        nearest_college[1]
                        if nearest_college
                        else None
                    ),

                "college_y_delta":
                    (
                        nearest_college[0]
                        if nearest_college
                        else None
                    ),

                "college_y":
                    (
                        nearest_college[3]
                        if nearest_college
                        else None
                    ),

                "nearest_course":
                    (
                        nearest_course[1]
                        if nearest_course
                        else None
                    ),

                "course_y_delta":
                    (
                        nearest_course[0]
                        if nearest_course
                        else None
                    ),

                "course_y":
                    (
                        nearest_course[3]
                        if nearest_course
                        else None
                    ),
            })


    print(
        "\n========== TARGET-BY-TARGET DIAGNOSTIC =========="
    )


    resolved = 0
    unresolved = 0

    x_fail = 0
    top_fail = 0
    bottom_fail = 0
    association_fail = 0


    for college_code, rank in TARGETS:

        candidates = (
            occurrences.get(
                rank,
                []
            )
        )


        print(
            "\nTARGET={} RANK={}".format(
                college_code,
                rank
            )
        )

        print(
            "PDF_RANK_OCCURRENCES="
            + str(
                len(candidates)
            )
        )


        matching = [
            item
            for item in candidates
            if item[
                "nearest_college"
            ]
            ==
            college_code
        ]


        if not matching:

            unresolved += 1
            association_fail += 1

            print(
                "EXPECTED_COLLEGE_ASSOCIATION=NOT_FOUND"
            )

            for item in candidates:

                print(
                    "  PAGE={} X0={:.3f} Y={:.3f} "
                    "NEAREST_COLLEGE={} COLLEGE_DY={} "
                    "X_PASS={} TOP_PASS={} BOTTOM_PASS={} "
                    "COURSE={}".format(
                        item["page"],
                        item["rank_x0"],
                        item["rank_y"],
                        item[
                            "nearest_college"
                        ],
                        (
                            round(
                                item[
                                    "college_y_delta"
                                ],
                                3
                            )
                            if item[
                                "college_y_delta"
                            ]
                            is not None
                            else None
                        ),
                        item[
                            "x_filter_pass"
                        ],
                        item[
                            "top_filter_pass"
                        ],
                        item[
                            "bottom_filter_pass"
                        ],
                        item[
                            "nearest_course"
                        ],
                    )
                )

            continue


        # There should normally be exactly one occurrence
        # matching the expected college.
        best = sorted(
            matching,
            key=lambda item:
                item[
                    "college_y_delta"
                ]
        )[0]


        resolved += 1


        reasons = []


        if not best[
            "x_filter_pass"
        ]:

            reasons.append(
                "X_FILTER"
            )

            x_fail += 1


        if not best[
            "top_filter_pass"
        ]:

            reasons.append(
                "TOP_FILTER"
            )

            top_fail += 1


        if not best[
            "bottom_filter_pass"
        ]:

            reasons.append(
                "BOTTOM_FILTER"
            )

            bottom_fail += 1


        if not reasons:

            reasons.append(
                "ROW_ASSOCIATION_OR_ANCHOR_LOGIC"
            )

            association_fail += 1


        print(
            "MATCHED_PAGE="
            + str(
                best[
                    "page"
                ]
            )
        )

        print(
            "RANK_X0="
            + str(
                round(
                    best[
                        "rank_x0"
                    ],
                    3
                )
            )
        )

        print(
            "RANK_Y="
            + str(
                round(
                    best[
                        "rank_y"
                    ],
                    3
                )
            )
        )

        print(
            "NEAREST_COLLEGE="
            + str(
                best[
                    "nearest_college"
                ]
            )
        )

        print(
            "COLLEGE_Y_DELTA="
            + str(
                round(
                    best[
                        "college_y_delta"
                    ],
                    3
                )
            )
        )

        print(
            "NEAREST_COURSE="
            + str(
                best[
                    "nearest_course"
                ]
            )
        )

        print(
            "COURSE_Y_DELTA="
            + str(
                round(
                    best[
                        "course_y_delta"
                    ],
                    3
                )
            )
        )

        print(
            "X_FILTER_PASS="
            + str(
                best[
                    "x_filter_pass"
                ]
            ).upper()
        )

        print(
            "TOP_FILTER_PASS="
            + str(
                best[
                    "top_filter_pass"
                ]
            ).upper()
        )

        print(
            "BOTTOM_FILTER_PASS="
            + str(
                best[
                    "bottom_filter_pass"
                ]
            ).upper()
        )

        print(
            "V2_EXCLUSION_REASON="
            + "|".join(
                reasons
            )
        )


    print(
        "\n========== ROOT-CAUSE SUMMARY =========="
    )

    print(
        "TARGETS=14"
    )

    print(
        "EXPECTED_COLLEGE_RANK_PAIRS_LOCATED="
        + str(
            resolved
        )
    )

    print(
        "UNRESOLVED_PAIRS="
        + str(
            unresolved
        )
    )

    print(
        "X_FILTER_FAILURES="
        + str(
            x_fail
        )
    )

    print(
        "TOP_FILTER_FAILURES="
        + str(
            top_fail
        )
    )

    print(
        "BOTTOM_FILTER_FAILURES="
        + str(
            bottom_fail
        )
    )

    print(
        "ASSOCIATION_OR_OTHER_FAILURES="
        + str(
            association_fail
        )
    )


    if resolved == 14:

        print(
            "ALL_14_PRESENT_IN_OFFICIAL_PDF=YES"
        )

    else:

        print(
            "ALL_14_PRESENT_IN_OFFICIAL_PDF=NO"
        )


print(
    "SOURCE_CSV_MODIFIED=NO"
)

print(
    "SOURCE_PDF_MODIFIED=NO"
)

print(
    "DATABASE_WRITES=NONE"
)

print(
    "PUBLICATION=NONE"
)