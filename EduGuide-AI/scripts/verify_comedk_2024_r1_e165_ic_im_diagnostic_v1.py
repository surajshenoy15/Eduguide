import csv
import hashlib
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import pdfplumber


root = Path(sys.argv[1])

csv_path = (
    root /
    "data/historical/COMEDK_2024_Round1.csv"
)

pdf_path = (
    root /
    "data/verification/official-snapshots/"
    "comedk-2024-round1-official-20240712.pdf"
)

verify_dir = (
    root /
    "data/verification"
)

expected_csv_sha = (
    "76e7c8d2f9a938d87b1886648e6bad9c"
    "51098df13122580767d0ee3210fa2436"
)

expected_pdf_sha = (
    "51eee72a21c08e44d80aa8ab8865fd4e"
    "7fe4acd6d2abed23f50918a4401a86db"
)

target_college = "E165"

target_keys = {
    ("E165", "GM", 23087),
    ("E165", "GM", 34351),
    ("E165", "KKR", 65506),
}

conflict_internal_codes = {
    "BA2CB8C1FF9B4",
    "BDFE17973B21A",
    "B9987FFC10EA2",
    "BB2CAC63B844D",
}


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


def cy(word):
    return (
        float(word["top"])
        +
        float(word["bottom"])
    ) / 2.0


if sha256(csv_path) != expected_csv_sha:
    raise RuntimeError(
        "CSV checksum mismatch."
    )

if sha256(pdf_path) != expected_pdf_sha:
    raise RuntimeError(
        "PDF checksum mismatch."
    )


geometry_files = sorted(
    verify_dir.glob(
        "comedk-2024-r1-column-evidence-v2-*.csv"
    ),
    key=lambda p: p.stat().st_mtime,
    reverse=True
)

if not geometry_files:
    raise RuntimeError(
        "Geometry V2 evidence missing."
    )

geometry_path = geometry_files[0]


with csv_path.open(
    encoding="utf-8-sig",
    newline=""
) as f:

    csv_rows = list(
        csv.DictReader(f)
    )


with geometry_path.open(
    encoding="utf-8-sig",
    newline=""
) as f:

    geometry_rows = list(
        csv.DictReader(f)
    )


print(
    "\n========== E165 IC / IM TARGETED DIAGNOSTIC =========="
)

print(
    "CSV_SHA256:",
    expected_csv_sha
)

print(
    "PDF_SHA256:",
    expected_pdf_sha
)

print(
    "GEOMETRY_EVIDENCE:",
    geometry_path
)


print(
    "\n========== TARGET CSV RECORDS =========="
)


for row in csv_rows:

    key = (
        row["college_code"].strip(),
        row["category"].strip(),
        int(row["closing_rank"])
    )

    if key in target_keys:

        print(
            "KEY={} CATEGORY={} RANK={} "
            "BRANCH_CODE={} BRANCH={}".format(
                row["college_code"],
                row["category"],
                row["closing_rank"],
                row["branch_code"],
                row["branch"],
            )
        )


print(
    "\n========== TARGET GEOMETRY RECORDS =========="
)


for row in geometry_rows:

    key = (
        row["college_code"].strip(),
        row["category"].strip(),
        int(row["closing_rank"])
    )

    if key in target_keys:

        print(
            "KEY={} CATEGORY={} RANK={} "
            "OFFICIAL={} "
            "RANK_X={} HEADER_X={} "
            "NEAREST_DELTA={} "
            "SECOND_DELTA={} "
            "MARGIN={} "
            "INTERNAL_CODE={} "
            "INTERNAL_NAME={}".format(
                row["college_code"],
                row["category"],
                row["closing_rank"],
                row["official_course_code"],
                row["rank_center_x"],
                row["official_header_x"],
                row["nearest_delta"],
                row["second_nearest_delta"],
                row["nearest_margin"],
                row["internal_branch_code"],
                row["internal_branch_name"],
            )
        )


print(
    "\n========== PAGE 82 OFFICIAL HEADER GEOMETRY =========="
)


with pdfplumber.open(
    pdf_path
) as doc:

    page = doc.pages[81]

    words = page.extract_words()

    for code in [
        "EI",
        "ES",
        "ET",
        "IC",
        "IM",
        "INT"
    ]:

        candidates = [
            w
            for w in words
            if w["text"].strip().startswith(
                code + "-"
            )
        ]

        for w in candidates:

            print(
                "{} TEXT={} x0={:.3f} x1={:.3f} "
                "CENTER={:.3f} top={:.3f}".format(
                    code,
                    repr(
                        w["text"]
                    ),
                    float(
                        w["x0"]
                    ),
                    float(
                        w["x1"]
                    ),
                    cx(w),
                    float(
                        w["top"]
                    ),
                )
            )


    print(
        "\n========== PAGE 82 E165 TEXT =========="
    )

    page_text = (
        page.extract_text()
        or ""
    )

    for line in page_text.splitlines():

        if (
            "E165" in line
            or "23087" in line
            or "34351" in line
            or "65506" in line
        ):
            print(line)


    print(
        "\n========== PAGE 82 E165 WORD COORDINATES =========="
    )

    e165_words = [
        w for w in words
        if w["text"].strip()
        == "E165"
    ]

    for anchor in e165_words:

        y = cy(
            anchor
        )

        nearby = sorted(
            [
                w
                for w in words
                if abs(
                    cy(w) - y
                ) <= 2.0
            ],
            key=lambda w:
                float(
                    w["x0"]
                )
        )

        print(
            "\nROW_Y={:.3f}".format(
                y
            )
        )

        for w in nearby:

            text = (
                w["text"]
                .strip()
            )

            marker = ""

            cleaned = text.replace(
                ",",
                ""
            )

            if cleaned in {
                "23087",
                "34351",
                "65506",
            }:
                marker = " <<< TARGET"

            if text in {
                "GM",
                "KKR",
                "E165"
            }:
                marker += " <<< ANCHOR"

            print(
                "{:<38} "
                "x0={:>8.3f} "
                "x1={:>8.3f} "
                "cx={:>8.3f} "
                "cy={:>8.3f}{}".format(
                    repr(text),
                    float(
                        w["x0"]
                    ),
                    float(
                        w["x1"]
                    ),
                    cx(w),
                    cy(w),
                    marker,
                )
            )


print(
    "\n========== IC / IM CROSSWALK BREAKDOWN =========="
)


breakdown = defaultdict(
    Counter
)

examples = defaultdict(
    list
)


for row in geometry_rows:

    official = (
        row[
            "official_course_code"
        ].strip()
    )

    internal = (
        row[
            "internal_branch_code"
        ].strip()
    )

    if official not in {
        "IC",
        "IM"
    }:
        continue

    breakdown[
        official
    ][internal] += 1

    examples[
        (
            official,
            internal
        )
    ].append({
        "college_code":
            row["college_code"],

        "category":
            row["category"],

        "closing_rank":
            row["closing_rank"],

        "internal_name":
            row[
                "internal_branch_name"
            ],

        "margin":
            row[
                "nearest_margin"
            ],

        "page":
            row["page"],
    })


for official in [
    "IC",
    "IM"
]:

    print(
        "\nOFFICIAL_CODE:",
        official
    )

    for internal, count in sorted(
        breakdown[
            official
        ].items()
    ):

        print(
            "  INTERNAL_CODE={} COUNT={}".format(
                internal,
                count
            )
        )

        for item in examples[
            (
                official,
                internal
            )
        ][:20]:

            print(
                "    COLLEGE={} CATEGORY={} "
                "RANK={} PAGE={} MARGIN={} "
                "NAME={}".format(
                    item[
                        "college_code"
                    ],
                    item[
                        "category"
                    ],
                    item[
                        "closing_rank"
                    ],
                    item[
                        "page"
                    ],
                    item[
                        "margin"
                    ],
                    item[
                        "internal_name"
                    ],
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
        "comedk-2024-r1-e165-ic-im-diagnostic-v1-"
        + stamp
        + ".json"
    )
)


report = {
    "dataset":
        "COMEDK 2024 Round 1",

    "target_college":
        target_college,

    "target_records":
        [
            list(x)
            for x in sorted(
                target_keys
            )
        ],

    "geometry_evidence":
        str(
            geometry_path
        ),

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
    "TARGET_RECORDS: 3"
)

print(
    "TARGET_COLLEGE: E165"
)

print(
    "CONFLICT_CODES: IC|IM"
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
