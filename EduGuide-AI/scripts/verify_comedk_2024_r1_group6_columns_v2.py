import csv
import hashlib
import json
import statistics
import sys
from collections import Counter, defaultdict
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


if sha256(pdf_path) != expected_pdf_sha:
    raise RuntimeError(
        "Official PDF checksum mismatch."
    )


numeric_files = sorted(
    verify_dir.glob(
        "comedk-2024-r1-pdf-numeric-records-v2-*.csv"
    ),
    key=lambda p: p.stat().st_mtime,
    reverse=True
)

if not numeric_files:
    raise RuntimeError(
        "Numeric V2 evidence missing."
    )

numeric_path = numeric_files[0]


with numeric_path.open(
    encoding="utf-8-sig",
    newline=""
) as f:

    numeric_rows = list(
        csv.DictReader(f)
    )


group6_rows = [
    row
    for row in numeric_rows
    if 71 <= int(row["page"]) <= 84
]


print(
    "\n========== GROUP 6 COLUMN DIAGNOSTIC V2 =========="
)

print(
    "PDF_SHA256:",
    expected_pdf_sha
)

print(
    "NUMERIC_EVIDENCE:",
    numeric_path
)

print(
    "GROUP6_PAGES: 71-84"
)

print(
    "GROUP6_RECORDS:",
    len(group6_rows)
)


# --------------------------------------------------
# Cluster numeric X centres.
# --------------------------------------------------

points = sorted(
    (
        (
            (
                float(row["rank_x0"])
                +
                float(row["rank_x1"])
            ) / 2.0,
            row
        )
        for row in group6_rows
    ),
    key=lambda item: item[0]
)


clusters = []

TOLERANCE = 8.0


for x, row in points:

    best = None

    for cluster in clusters:

        center = statistics.mean(
            cluster["xs"]
        )

        distance = abs(
            x - center
        )

        if (
            distance <= TOLERANCE
            and
            (
                best is None
                or distance < best[0]
            )
        ):
            best = (
                distance,
                cluster
            )


    if best is None:

        clusters.append({
            "xs": [x],
            "rows": [row],
        })

    else:

        best[1]["xs"].append(
            x
        )

        best[1]["rows"].append(
            row
        )


clusters.sort(
    key=lambda c:
        statistics.mean(
            c["xs"]
        )
)


print(
    "\n========== NUMERIC COLUMN CENTRES =========="
)

for index, cluster in enumerate(
    clusters,
    1
):

    center = statistics.mean(
        cluster["xs"]
    )

    minimum = min(
        cluster["xs"]
    )

    maximum = max(
        cluster["xs"]
    )

    categories = Counter(
        row["category"]
        for row in cluster["rows"]
    )

    print(
        "COLUMN={} CENTER={:.3f} "
        "MIN={:.3f} MAX={:.3f} "
        "RECORDS={} GM={} KKR={}".format(
            index,
            center,
            minimum,
            maximum,
            len(
                cluster["rows"]
            ),
            categories.get(
                "GM",
                0
            ),
            categories.get(
                "KKR",
                0
            ),
        )
    )


if len(clusters) != 6:

    raise RuntimeError(
        "Expected exactly 6 numeric columns in Group 6, found {}."
        .format(
            len(clusters)
        )
    )


centers = [
    statistics.mean(
        cluster["xs"]
    )
    for cluster in clusters
]


# Boundaries halfway between adjacent numeric centres.
boundaries = [
    (centers[i] + centers[i + 1]) / 2.0
    for i in range(
        len(centers) - 1
    )
]


left_edges = [
    centers[0] - 35.0
]

left_edges.extend(
    boundaries
)


right_edges = list(
    boundaries
)

right_edges.append(
    centers[-1] + 35.0
)


official_codes = [
    "EI",
    "ES",
    "ET",
    "IC",
    "IM",
    "INT",
]


print(
    "\n========== COLUMN BAND MAP =========="
)

for index, (
    code,
    center,
    left,
    right
) in enumerate(
    zip(
        official_codes,
        centers,
        left_edges,
        right_edges
    ),
    1
):

    print(
        "COLUMN={} CODE={} "
        "LEFT={:.3f} CENTER={:.3f} RIGHT={:.3f}".format(
            index,
            code,
            left,
            center,
            right
        )
    )


# --------------------------------------------------
# Extract official header text from page 82 using
# the actual numeric column bands.
# --------------------------------------------------

print(
    "\n========== PAGE 82 OFFICIAL HEADER BANDS =========="
)


header_evidence = []


with pdfplumber.open(
    pdf_path
) as doc:

    page = doc.pages[81]

    for index, (
        code,
        center,
        left,
        right
    ) in enumerate(
        zip(
            official_codes,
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
                95,
                min(
                    page.width,
                    right
                ),
                180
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
            "\nCOLUMN={} CODE={} CENTER={:.3f}".format(
                index,
                code,
                center
            )
        )

        print(
            "HEADER_TEXT:",
            normalized
        )


        header_evidence.append({
            "column":
                index,

            "official_code":
                code,

            "numeric_center":
                round(
                    center,
                    3
                ),

            "left_boundary":
                round(
                    left,
                    3
                ),

            "right_boundary":
                round(
                    right,
                    3
                ),

            "header_text":
                normalized,
        })


print(
    "\n========== E165 COLUMN ASSIGNMENT =========="
)


targets = {
    ("E165", "GM", 34351),
    ("E165", "GM", 23087),
    ("E165", "KKR", 65506),
}


target_assignments = []


for row in group6_rows:

    key = (
        row["college_code"],
        row["category"],
        int(
            row["closing_rank"]
        )
    )

    if key not in targets:
        continue


    x = (
        float(
            row["rank_x0"]
        )
        +
        float(
            row["rank_x1"]
        )
    ) / 2.0


    distances = [
        abs(
            x - center
        )
        for center in centers
    ]


    column_index = min(
        range(
            len(distances)
        ),
        key=lambda i:
            distances[i]
    )


    official_code = (
        official_codes[
            column_index
        ]
    )


    print(
        "COLLEGE={} CATEGORY={} RANK={} "
        "X={:.3f} COLUMN={} OFFICIAL_CODE={} "
        "DELTA={:.3f}".format(
            row["college_code"],
            row["category"],
            row["closing_rank"],
            x,
            column_index + 1,
            official_code,
            distances[
                column_index
            ],
        )
    )


    target_assignments.append({
        "college_code":
            row["college_code"],

        "category":
            row["category"],

        "closing_rank":
            int(
                row["closing_rank"]
            ),

        "rank_center":
            round(
                x,
                3
            ),

        "column":
            column_index + 1,

        "official_code":
            official_code,

        "delta":
            round(
                distances[
                    column_index
                ],
                3
            ),
    })


print(
    "\n========== GROUP 6 COLUMN COUNTS =========="
)


column_counts = defaultdict(
    Counter
)


for cluster_index, cluster in enumerate(
    clusters
):

    code = official_codes[
        cluster_index
    ]

    for row in cluster["rows"]:

        column_counts[
            code
        ][
            row["college_code"]
        ] += 1


for code in official_codes:

    total = sum(
        column_counts[
            code
        ].values()
    )

    print(
        "CODE={} RECORDS={}".format(
            code,
            total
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
        "comedk-2024-r1-group6-columns-v2-"
        + stamp
        + ".json"
    )
)


report = {
    "dataset":
        "COMEDK 2024 Round 1",

    "group":
        6,

    "pages":
        "71-84",

    "numeric_evidence":
        str(
            numeric_path
        ),

    "column_centers":
        [
            round(
                x,
                3
            )
            for x in centers
        ],

    "official_codes":
        official_codes,

    "header_evidence":
        header_evidence,

    "e165_assignments":
        target_assignments,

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
    "GROUP6_NUMERIC_COLUMNS:",
    len(
        centers
    )
)

print(
    "OFFICIAL_CODES:",
    "|".join(
        official_codes
    )
)

print(
    "E165_TARGET_RECORDS:",
    len(
        target_assignments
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
    "PUBLICATION: NONE"
)

print(
    "FINAL_VERDICT: NEEDS_REVIEW"
)
