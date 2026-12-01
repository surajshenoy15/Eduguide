import hashlib
import json
import sys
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

target_college = "E051"

missing_ranks = {
    65593,
    78583,
    84531,
    100604,
    96556,
}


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


if not pdf_path.is_file():
    raise RuntimeError(
        "Official COMEDK 2024 Round 1 PDF missing."
    )


pdf_sha = sha256(pdf_path)

if pdf_sha != expected_pdf_sha:
    raise RuntimeError(
        "Official PDF checksum mismatch."
    )


print(
    "\n========== E051 TARGETED DIAGNOSTIC =========="
)

print(
    "PDF_SHA256:",
    pdf_sha
)

print(
    "TARGET_COLLEGE:",
    target_college
)

print(
    "TARGET_RANKS:",
    ",".join(
        str(x)
        for x in sorted(
            missing_ranks
        )
    )
)


hits = []


with pdfplumber.open(pdf_path) as doc:

    for page_no, page in enumerate(
        doc.pages,
        1
    ):

        words = page.extract_words()

        e051_words = [
            w for w in words
            if w["text"].strip()
            == target_college
        ]

        if not e051_words:
            continue


        page_text = (
            page.extract_text()
            or ""
        )


        found_missing = []

        for rank in sorted(
            missing_ranks
        ):

            if str(rank) in page_text.replace(
                ",",
                ""
            ):
                found_missing.append(
                    rank
                )


        print(
            "\n========================================"
        )

        print(
            "PAGE:",
            page_no
        )

        print(
            "E051_OCCURRENCES:",
            len(e051_words)
        )

        print(
            "TARGET_RANKS_PRESENT_ON_PAGE:",
            ",".join(
                str(x)
                for x in found_missing
            )
            if found_missing
            else "NONE"
        )


        print(
            "\n--- TEXT LINES CONTAINING E051 / TARGET RANKS ---"
        )

        for line in page_text.splitlines():

            normalized = line.replace(
                ",",
                ""
            )

            if (
                target_college in line
                or any(
                    str(rank)
                    in normalized
                    for rank
                    in missing_ranks
                )
            ):
                print(line)


        print(
            "\n--- E051 ANCHOR COORDINATES ---"
        )

        for w in e051_words:

            print(
                "E051",
                "x0={:.2f}".format(
                    float(w["x0"])
                ),
                "x1={:.2f}".format(
                    float(w["x1"])
                ),
                "top={:.2f}".format(
                    float(w["top"])
                ),
                "bottom={:.2f}".format(
                    float(w["bottom"])
                ),
                "cy={:.2f}".format(
                    cy(w)
                )
            )


        target_rows = []


        for e051 in e051_words:

            y = cy(e051)

            nearby = [
                w
                for w in words
                if abs(
                    cy(w) - y
                ) <= 12.0
            ]

            nearby = sorted(
                nearby,
                key=lambda w: (
                    cy(w),
                    float(w["x0"])
                )
            )


            row_dump = []

            for w in nearby:

                text = (
                    w["text"]
                    .strip()
                )

                row_dump.append({
                    "text":
                        text,

                    "x0":
                        round(
                            float(w["x0"]),
                            2
                        ),

                    "x1":
                        round(
                            float(w["x1"]),
                            2
                        ),

                    "cy":
                        round(
                            cy(w),
                            2
                        ),
                })


            target_rows.append({
                "e051_y":
                    round(
                        y,
                        2
                    ),

                "words":
                    row_dump,
            })


            print(
                "\n--- WORDS WITHIN +/-12pt OF E051 ROW ---"
            )

            for item in row_dump:

                flag = ""

                cleaned = (
                    item["text"]
                    .replace(",", "")
                )

                if cleaned.isdigit():

                    value = int(
                        cleaned
                    )

                    if value in missing_ranks:
                        flag = "  <<< TARGET RANK"

                if item["text"] in (
                    "GM",
                    "KKR",
                    target_college
                ):
                    flag += "  <<< ROW ANCHOR"

                print(
                    "{:<28} x0={:>7.2f} x1={:>7.2f} cy={:>7.2f}{}".format(
                        repr(
                            item["text"]
                        ),
                        item["x0"],
                        item["x1"],
                        item["cy"],
                        flag,
                    )
                )


        hits.append({
            "page":
                page_no,

            "target_ranks_present":
                found_missing,

            "rows":
                target_rows,
        })


print(
    "\n========== TARGET RANK GLOBAL SEARCH =========="
)


with pdfplumber.open(pdf_path) as doc:

    for rank in sorted(
        missing_ranks
    ):

        locations = []

        for page_no, page in enumerate(
            doc.pages,
            1
        ):

            words = page.extract_words()

            for w in words:

                cleaned = (
                    w["text"]
                    .strip()
                    .replace(",", "")
                )

                if cleaned == str(
                    rank
                ):

                    locations.append({
                        "page":
                            page_no,

                        "text":
                            w["text"],

                        "x0":
                            round(
                                float(
                                    w["x0"]
                                ),
                                2
                            ),

                        "x1":
                            round(
                                float(
                                    w["x1"]
                                ),
                                2
                            ),

                        "cy":
                            round(
                                cy(w),
                                2
                            ),
                    })


        print(
            "RANK={} OCCURRENCES={}".format(
                rank,
                len(locations)
            )
        )

        for item in locations:

            print(
                "  PAGE={} TEXT={} x0={} x1={} cy={}".format(
                    item["page"],
                    repr(
                        item["text"]
                    ),
                    item["x0"],
                    item["x1"],
                    item["cy"],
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
        "comedk-2024-r1-e051-diagnostic-v1-"
        + stamp
        + ".json"
    )
)


report = {
    "dataset":
        "COMEDK 2024 Round 1",

    "target_college":
        target_college,

    "missing_ranks":
        sorted(
            missing_ranks
        ),

    "pdf_sha256":
        pdf_sha,

    "hits":
        hits,

    "database_writes":
        0,

    "source_csv_modified":
        False,

    "publication_authorized":
        False,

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
    "E051_PAGES:",
    ",".join(
        str(
            item["page"]
        )
        for item in hits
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
