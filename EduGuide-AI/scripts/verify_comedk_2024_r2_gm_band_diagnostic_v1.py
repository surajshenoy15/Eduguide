import csv
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pdfplumber


root = Path(sys.argv[1])

csv_path = (
    root /
    "data/historical/COMEDK_2024_Round2.csv"
)

pdf_path = (
    root /
    "data/verification/official-snapshots/"
    "comedk-2024-round2-phase2-official-20240807.pdf"
)

verify_dir = (
    root /
    "data/verification"
)

EXPECTED_CSV_SHA = (
    "a716d5b6784c7c7cc0e5dca057ac2dd"
    "911f2351787437a988b144672746f58e7"
)

EXPECTED_PDF_SHA = (
    "dd806d4b39608981f45e895259cda4b8"
    "56fe8c9ba9a0b475ca97fca43f871b30"
)


def sha256(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


if sha256(csv_path) != EXPECTED_CSV_SHA:
    raise RuntimeError(
        "CSV checksum mismatch."
    )

if sha256(pdf_path) != EXPECTED_PDF_SHA:
    raise RuntimeError(
        "Official PDF checksum mismatch."
    )


with csv_path.open(
    encoding="utf-8-sig",
    newline=""
) as f:

    csv_rows = list(
        csv.DictReader(f)
    )


if len(csv_rows) != 543:
    raise RuntimeError(
        "Expected 543 CSV records."
    )


def csv_key(row):
    return (
        row["college_code"].strip(),
        row["category"].strip().upper(),
        int(
            float(
                row["closing_rank"]
            )
        ),
    )


csv_counter = Counter(
    csv_key(row)
    for row in csv_rows
)


all_anchors = []

unresolved = []


with pdfplumber.open(
    pdf_path
) as doc:

    if len(doc.pages) != 72:
        raise RuntimeError(
            "Expected 72-page PDF."
        )


    for page_no, page in enumerate(
        doc.pages,
        1
    ):

        words = page.extract_words()


        # Deliberately no lower-Y restriction here.
        gm_words = [
            word
            for word in words
            if (
                word["text"].strip().upper()
                == "GM"

                and
                float(word["x0"]) >= 300.0

                and
                float(word["x0"]) <= 360.0

                and
                float(word["top"]) <= 565.0
            )
        ]


        for gm_word in gm_words:

            gm_top = float(
                gm_word["top"]
            )


            college_candidates = []


            for word in words:

                token = (
                    word["text"]
                    .strip()
                )

                if not re.fullmatch(
                    r"E\d{3}",
                    token
                ):
                    continue


                delta = abs(
                    float(word["top"])
                    -
                    gm_top
                )


                if delta > 3.0:
                    continue


                if float(word["x0"]) >= float(
                    gm_word["x0"]
                ):
                    continue


                college_candidates.append(
                    (
                        delta,
                        float(word["x0"]),
                        token,
                    )
                )


            if not college_candidates:

                unresolved.append({
                    "page":
                        page_no,

                    "gm_top":
                        gm_top,

                    "gm_x0":
                        float(
                            gm_word["x0"]
                        ),
                })

                continue


            college_candidates.sort(
                key=lambda item: (
                    item[0],
                    item[1]
                )
            )


            college_code = (
                college_candidates[0][2]
            )


            ranks = []


            for word in words:

                raw = (
                    word["text"]
                    .replace(",", "")
                    .strip()
                )


                if not re.fullmatch(
                    r"\d{1,6}",
                    raw
                ):
                    continue


                if float(word["x0"]) < 350.0:
                    continue


                if abs(
                    float(word["top"])
                    -
                    gm_top
                ) > 3.0:
                    continue


                value = int(
                    raw
                )


                if value <= 0:
                    continue


                ranks.append({
                    "rank":
                        value,

                    "x0":
                        float(
                            word["x0"]
                        ),
                })


            ranks.sort(
                key=lambda item:
                    item["x0"]
            )


            all_anchors.append({
                "page":
                    page_no,

                "college_code":
                    college_code,

                "gm_top":
                    gm_top,

                "gm_x0":
                    float(
                        gm_word["x0"]
                    ),

                "ranks":
                    ranks,
            })


print(
    "\n========== COMEDK 2024 R2 GM-BAND DIAGNOSTIC =========="
)

print(
    "CSV_RECORDS:",
    len(
        csv_rows
    )
)

print(
    "TOTAL_REAL_REGION_GM_ANCHORS:",
    len(
        all_anchors
    )
)

print(
    "UNRESOLVED_GM_ANCHORS:",
    len(
        unresolved
    )
)


tops = sorted(
    anchor["gm_top"]
    for anchor in all_anchors
)


if tops:

    print(
        "MIN_GM_TOP:",
        round(
            tops[0],
            3
        )
    )

    print(
        "MAX_GM_TOP:",
        round(
            tops[-1],
            3
        )
    )


print(
    "\n========== GM TOP DISTRIBUTION =========="
)


for start in range(
    100,
    561,
    20
):

    end = start + 20

    count = sum(
        1
        for anchor in all_anchors
        if (
            anchor["gm_top"] >= start
            and
            anchor["gm_top"] < end
        )
    )

    if count:

        print(
            "TOP_RANGE={}-{} GM_ANCHORS={}".format(
                start,
                end - 1,
                count
            )
        )


print(
    "\n========== LOWER-Y THRESHOLD TEST =========="
)


thresholds = [
    100,
    120,
    140,
    160,
    180,
    200,
    220,
    240,
    260,
    280,
    300,
]


threshold_results = []


for threshold in thresholds:

    records = []


    for anchor in all_anchors:

        if anchor["gm_top"] < threshold:
            continue


        for rank in anchor["ranks"]:

            records.append(
                (
                    anchor[
                        "college_code"
                    ],
                    "GM",
                    rank[
                        "rank"
                    ],
                )
            )


    counter = Counter(
        records
    )


    missing = (
        csv_counter
        -
        counter
    )

    extra = (
        counter
        -
        csv_counter
    )


    missing_count = sum(
        missing.values()
    )

    extra_count = sum(
        extra.values()
    )


    matched = (
        len(
            csv_rows
        )
        -
        missing_count
    )


    result = {
        "lower_y":
            threshold,

        "pdf_records":
            len(
                records
            ),

        "matched":
            matched,

        "missing":
            missing_count,

        "extra":
            extra_count,
    }


    threshold_results.append(
        result
    )


    print(
        "LOWER_Y={} PDF_RECORDS={} "
        "MATCHED={} MISSING={} EXTRA={}".format(
            threshold,
            len(
                records
            ),
            matched,
            missing_count,
            extra_count
        )
    )


print(
    "\n========== CURRENT V1 LOSS ANALYSIS =========="
)


below_300 = [
    anchor
    for anchor in all_anchors
    if anchor[
        "gm_top"
    ] < 300.0
]


below_300_records = sum(
    len(
        anchor[
            "ranks"
        ]
    )
    for anchor in below_300
)


print(
    "GM_ANCHORS_BELOW_300:",
    len(
        below_300
    )
)

print(
    "CUTOFF_RECORDS_BELOW_300:",
    below_300_records
)


print(
    "\n========== LOW-TOP EXAMPLES =========="
)


for anchor in sorted(
    below_300,
    key=lambda item: (
        item["page"],
        item["gm_top"],
        item["college_code"]
    )
)[:30]:

    print(
        "PAGE={} COLLEGE={} GM_TOP={:.3f} "
        "RANKS={}".format(
            anchor[
                "page"
            ],
            anchor[
                "college_code"
            ],
            anchor[
                "gm_top"
            ],
            "|".join(
                str(
                    rank[
                        "rank"
                    ]
                )
                for rank in anchor[
                    "ranks"
                ]
            )
        )
    )


perfect = [
    result
    for result in threshold_results
    if (
        result["pdf_records"] == 543
        and
        result["missing"] == 0
        and
        result["extra"] == 0
    )
]


print(
    "\n========== DIAGNOSTIC VERDICT =========="
)


if perfect:

    safest = max(
        perfect,
        key=lambda item:
            item[
                "lower_y"
            ]
    )

    print(
        "PERFECT_THRESHOLD_FOUND: YES"
    )

    print(
        "HIGHEST_SAFE_LOWER_Y:",
        safest[
            "lower_y"
        ]
    )

    print(
        "EXPECTED_NUMERIC_V2_RECORDS: 543"
    )

else:

    print(
        "PERFECT_THRESHOLD_FOUND: NO"
    )

    print(
        "NUMERIC_V2_REQUIRES_ADDITIONAL_PARSER_DIAGNOSTIC"
    )


stamp = datetime.now(
    timezone.utc
).strftime(
    "%Y%m%d-%H%M%S-%f"
)


report_path = (
    verify_dir /
    (
        "comedk-2024-r2-gm-band-diagnostic-v1-"
        + stamp
        + ".json"
    )
)


report = {
    "dataset":
        "COMEDK 2024 Round 2 Phase 2",

    "csv_sha256":
        EXPECTED_CSV_SHA,

    "official_pdf_sha256":
        EXPECTED_PDF_SHA,

    "csv_records":
        543,

    "total_real_region_gm_anchors":
        len(
            all_anchors
        ),

    "unresolved_gm_anchors":
        unresolved,

    "min_gm_top":
        (
            min(tops)
            if tops
            else None
        ),

    "max_gm_top":
        (
            max(tops)
            if tops
            else None
        ),

    "gm_anchors_below_300":
        len(
            below_300
        ),

    "cutoff_records_below_300":
        below_300_records,

    "threshold_results":
        threshold_results,

    "perfect_thresholds":
        perfect,

    "database_writes":
        0,

    "source_csv_modified":
        False,

    "source_pdf_modified":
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
    "SOURCE_PDF_CHANGES: NONE"
)

print(
    "PUBLICATION: NONE"
)

print(
    "FINAL_VERDICT: NEEDS_REVIEW"
)
