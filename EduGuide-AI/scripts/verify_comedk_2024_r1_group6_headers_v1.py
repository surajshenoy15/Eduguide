import hashlib
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pdfplumber


root = Path(sys.argv[1])

pdf_path = (
    root /
    "data/verification/official-snapshots/"
    "comedk-2024-round1-official-20240712.pdf"
)

verify_dir = (
    root /
    "data/verification"
)

expected_pdf_sha = (
    "51eee72a21c08e44d80aa8ab8865fd4e"
    "7fe4acd6d2abed23f50918a4401a86db"
)


def sha256(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


if not pdf_path.is_file():
    raise RuntimeError(
        "Official PDF missing."
    )

if sha256(pdf_path) != expected_pdf_sha:
    raise RuntimeError(
        "Official PDF checksum mismatch."
    )


centers = [
    382.669,
    433.055,
    483.470,
    533.855,
    585.705,
    637.535,
    689.106,
    740.608,
]


boundaries = [
    (
        centers[i]
        +
        centers[i + 1]
    ) / 2.0
    for i in range(
        len(centers) - 1
    )
]


left_edges = [
    centers[0] - 30.0
] + boundaries

right_edges = (
    boundaries
    +
    [centers[-1] + 30.0]
)


print(
    "\n========== GROUP 6 HEADER DIAGNOSTIC =========="
)

print(
    "PDF_SHA256:",
    expected_pdf_sha
)

print(
    "PAGE_UNDER_INSPECTION: 82"
)


with pdfplumber.open(
    pdf_path
) as doc:

    page = doc.pages[81]

    print(
        "\n========== PAGE 82 HEADER TEXT =========="
    )

    header_crop = page.crop(
        (
            340,
            90,
            page.width,
            200
        )
    )

    header_text = (
        header_crop.extract_text(
            x_tolerance=2,
            y_tolerance=2
        )
        or ""
    )

    print(
        header_text
    )


    print(
        "\n========== RELAXED CODE DETECTION =========="
    )

    page_text = (
        page.extract_text()
        or ""
    )

    matches = re.findall(
        r"\b([A-Z]{2,4})\s*[-–]",
        page_text
    )

    seen = []

    for code in matches:

        if code not in seen:
            seen.append(
                code
            )

    print(
        "PAGE82_CODES:",
        "|".join(
            seen
        )
    )


    print(
        "\n========== SEARCH FOR IAR / IDA =========="
    )

    upper = page_text.upper()

    for token in [
        "IAR",
        "IDA",
        "IC",
        "IM",
        "INT"
    ]:

        print(
            "CONTAINS_{}: {}".format(
                token,
                token in upper
            )
        )


    for line in page_text.splitlines():

        upper_line = line.upper()

        if (
            "IAR" in upper_line
            or
            "IDA" in upper_line
            or
            "IC-" in upper_line
            or
            "IM-" in upper_line
            or
            "INT-" in upper_line
        ):

            print(
                "HEADER_LINE:",
                line
            )


    print(
        "\n========== RAW HEADER WORD COORDINATES =========="
    )

    words = page.extract_words()

    header_words = [
        w
        for w in words
        if (
            float(
                w["top"]
            ) >= 90
            and
            float(
                w["top"]
            ) <= 200
            and
            float(
                w["x0"]
            ) >= 340
        )
    ]

    header_words.sort(
        key=lambda w: (
            float(
                w["top"]
            ),
            float(
                w["x0"]
            )
        )
    )


    for w in header_words:

        print(
            "{:<42} "
            "x0={:>8.3f} "
            "x1={:>8.3f} "
            "top={:>8.3f}".format(
                repr(
                    w["text"]
                ),
                float(
                    w["x0"]
                ),
                float(
                    w["x1"]
                ),
                float(
                    w["top"]
                ),
            )
        )


    print(
        "\n========== EIGHT NUMERIC COLUMN BANDS =========="
    )

    band_results = []

    for index, (
        center,
        left,
        right
    ) in enumerate(
        zip(
            centers,
            left_edges,
            right_edges
        ),
        1
    ):

        crop = page.crop(
            (
                max(
                    0,
                    left
                ),
                90,
                min(
                    page.width,
                    right
                ),
                205
            )
        )

        text = (
            crop.extract_text(
                x_tolerance=2,
                y_tolerance=2
            )
            or ""
        )

        normalized = " ".join(
            text.split()
        )

        print(
            "\nCOLUMN={} "
            "LEFT={:.3f} "
            "CENTER={:.3f} "
            "RIGHT={:.3f}".format(
                index,
                left,
                center,
                right
            )
        )

        print(
            "TEXT:",
            normalized
        )

        band_results.append({
            "column":
                index,

            "center":
                center,

            "left":
                left,

            "right":
                right,

            "text":
                normalized,
        })


print(
    "\n========== GROUP 6 ALL-PAGE CODE SEARCH =========="
)


code_counter = Counter()

page_code_map = {}


with pdfplumber.open(
    pdf_path
) as doc:

    for page_no in range(
        71,
        85
    ):

        page = doc.pages[
            page_no - 1
        ]

        text = (
            page.extract_text()
            or ""
        )

        codes = re.findall(
            r"\b([A-Z]{2,4})\s*[-–]",
            text
        )

        ordered = []

        for code in codes:

            if code not in ordered:
                ordered.append(
                    code
                )

        page_code_map[
            page_no
        ] = ordered

        code_counter.update(
            ordered
        )

        print(
            "PAGE={} CODES={}".format(
                page_no,
                "|".join(
                    ordered
                )
            )
        )


print(
    "\n========== GROUP 6 CODE FREQUENCY =========="
)

for code, count in sorted(
    code_counter.items(),
    key=lambda item: (
        -item[1],
        item[0]
    )
):

    print(
        "CODE={} PAGES={}".format(
            code,
            count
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
        "comedk-2024-r1-group6-headers-v1-"
        + stamp
        + ".json"
    )
)


report = {
    "dataset":
        "COMEDK 2024 Round 1",

    "pages":
        "71-84",

    "numeric_centers":
        centers,

    "page82_relaxed_codes":
        seen,

    "page_code_map":
        page_code_map,

    "code_frequency":
        dict(
            code_counter
        ),

    "column_bands":
        band_results,

    "database_writes":
        0,

    "source_csv_modified":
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
    "NUMERIC_COLUMNS: 8"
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
    "PUBLICATION: NONE"
)

print(
    "FINAL_VERDICT: NEEDS_REVIEW"
)
