import sys
import re
import json
import hashlib
import urllib.request

from pathlib import Path
from urllib.parse import urlparse
from collections import Counter
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed

import pdfplumber

ROOT = Path(sys.argv[1])

STAMP = datetime.now(timezone.utc).strftime(
    "%Y%m%d-%H%M%S-%f"
)

OUT = ROOT / "data/verification" / (
    "admission-2026-acquisition-v1-" + STAMP
)

PDFS = OUT / "sources"

PDFS.mkdir(parents=True)

KEA = (
    "https://cetonline.karnataka.gov.in/"
    "keawebentry456/ugcet2026/"
)

COMEDK = "https://www.comedk.org/uploads/"

SOURCES = {
    "COMEDK-2026-R1": {
        "urls": [
            COMEDK +
            "Engineering_Round-1_Cutoff_Ranks.%20Notified_on_27.07.2026.pdf"
        ],
        "date": "27.07.2026",
        "expected_pages": 160
    },
    "COMEDK-2026-R2": {
        "urls": [
            COMEDK +
            "Engineering_Cut_Off_Ranks_after_Round_2_Allotment__Notified_on_07_08_2026.pdf"
        ],
        "date": "07.08.2026",
        "expected_pages": 90
    },
    "COMEDK-2026-R3": {
        "urls": [
            COMEDK +
            "Engineering-Cut-off-Ranks-after-Round-3-Allotment%20Notified-on-18.08.2026.pdf"
        ],
        "date": "18.08.2026",
        "expected_pages": 117
    },
    "COMEDK-2026-R4": {
        "urls": [
            COMEDK +
            "Engineering-Cut-Off-Ranks-after-Round-4-Allotment-Notified-on%20-01.09.2026.pdf"
        ],
        "date": "01.09.2026",
        "expected_pages": 117
    },
    "KCET-2026-R1-GENERAL": {
        "urls": [
            KEA + "PROF_CODE_E_R_15072026english.pdf",
            KEA + "PROF_CODE_E_R_15072026kannada.pdf"
        ],
        "date": "15-07-2026"
    },
    "KCET-2026-R1-HK": {
        "urls": [
            KEA + "PROF_CODE_E_H_15072026kannada.pdf",
            KEA + "PROF_CODE_E_H_15072026english.pdf"
        ],
        "date": "15-07-2026"
    },
    "KCET-2026-R2-GENERAL": {
        "urls": [KEA + "R_E.pdf"],
        "date": "23-08-2026"
    },
    "KCET-2026-R2-HK": {
        "urls": [KEA + "H_E.pdf"],
        "date": "23-08-2026"
    },
    "KCET-2026-R3-GENERAL": {
        "urls": [
            KEA + "PROF_CODE_E_R_04092026english.pdf"
        ],
        "date": "04-09-2026"
    },
    "KCET-2026-R3-HK": {
        "urls": [
            KEA + "PROF_CODE_E_H_04092026english.pdf"
        ],
        "date": "04-09-2026"
    }
}

ALLOWED_HOSTS = {
    "www.comedk.org",
    "comedk.org",
    "cetonline.karnataka.gov.in"
}

SETTINGS = {
    "vertical_strategy": "lines",
    "horizontal_strategy": "lines",
    "snap_tolerance": 2,
    "join_tolerance": 2,
    "intersection_tolerance": 3
}

def sha(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()

def clean(value):
    return " ".join((value or "").split())

def compact(value):
    return re.sub(r"\s+", "", value.casefold())

def save(name, value):
    (OUT / name).write_text(
        json.dumps(value, indent=2, ensure_ascii=True),
        encoding="utf-8"
    )

def inspect(slot, path, config):

    with pdfplumber.open(path) as pdf:

        pages = len(pdf.pages)

        if pages < 1:
            raise ValueError("Empty PDF")

        page = pdf.pages[0]

        text = page.extract_text() or ""

        flat = clean(text).upper()

        if slot.startswith("COMEDK"):

            round_no = slot.split("-")[2][1:]

            if not re.search(
                rf"ROUND\s*{round_no}\b", flat
            ):
                raise ValueError("COMEDK round mismatch")

            if config["date"] not in text:
                raise ValueError("COMEDK date mismatch")

            if (
                "ENGINEERING" not in flat
                or "CUT" not in flat
                or "2026" not in flat
            ):
                raise ValueError("COMEDK title mismatch")

            if pages != config["expected_pages"]:
                raise ValueError("Unexpected page count")

            if "MOCK" in flat[:300]:
                raise ValueError("Mock allotment document")

            stage = "POST_ROUND_ALLOTMENT"

        else:

            if (
                "UGCET" not in flat
                or "2026" not in flat
                or "ENGINEERING" not in flat
                or "CUT-OFF" not in flat
            ):
                raise ValueError("KEA title mismatch")

            if config["date"] not in text:
                raise ValueError("KEA date mismatch")

            if slot.endswith("-GENERAL"):

                if "REST OF KARNATAKA" not in flat:
                    raise ValueError("KEA quota mismatch")

            else:

                if not (
                    "KALYANA" in flat
                    and "371" in flat
                ):
                    raise ValueError("KEA HK quota mismatch")

            if "MOCK" in flat[:500]:
                raise ValueError("Mock allotment document")

            if "-R2-" in slot:

                if not (
                    "SECOND ROUND" in flat
                    or "2ND ROUND" in flat
                    or "ROUND 2" in flat
                ):
                    raise ValueError("KEA round 2 mismatch")

            if "-R3-" in slot:

                if not (
                    "THIRD ROUND" in flat
                    or "3RD ROUND" in flat
                    or "ROUND 3" in flat
                ):
                    raise ValueError("KEA round 3 mismatch")

            stage = (
                "PROVISIONAL"
                if "PROVISIONAL" in flat[:500]
                else "FINAL" if "FINAL" in flat[:500]
                else "ALLOTMENT_FINALITY_REVIEW"
            )

        tables = page.find_tables(SETTINGS)

        samples = []

        for index, table in enumerate(tables, 1):

            matrix = table.extract(
                x_tolerance=1,
                y_tolerance=2
            )

            if not matrix:
                continue

            samples.append({
                "table": index,
                "bbox": table.bbox,
                "rows": len(matrix),
                "column_counts": dict(Counter(
                    len(row) for row in matrix
                )),
                "header": matrix[0],
                "first_rows": matrix[1:4]
            })

        page.close()

        return {
            "pages": pages,
            "document_stage": stage,
            "first_page_excerpt": text[:700],
            "physical_tables": len(tables),
            "table_samples": samples,
            "publication_approved": False
        }

def acquire(slot, config):

    attempts = []

    for url in config["urls"]:

        try:

            request = urllib.request.Request(
                url,
                headers={
                    "User-Agent": "Mozilla/5.0",
                    "Accept": "application/pdf,*/*"
                }
            )

            with urllib.request.urlopen(
                request, timeout=25
            ) as response:

                final_url = response.geturl()

                host = urlparse(final_url).hostname

                if host not in ALLOWED_HOSTS:
                    raise ValueError("Unapproved redirect host")

                raw = response.read(
                    40 * 1024 * 1024 + 1
                )

            if not raw.startswith(b"%PDF-"):
                raise ValueError("Response is not a PDF")

            if len(raw) > 40 * 1024 * 1024:
                raise ValueError("PDF exceeds size limit")

            digest = hashlib.sha256(raw).hexdigest()

            path = PDFS / (
                slot + "-" + digest[:12] + ".pdf"
            )

            if not path.exists():
                path.write_bytes(raw)

            evidence = inspect(slot, path, config)

            return {
                "slot": slot,
                "status": "SOURCE_CANDIDATE_ACQUIRED",
                "path": str(path),
                "sha256": digest,
                "bytes": len(raw),
                "requested_url": url,
                "final_url": final_url,
                "official_host": host,
                **evidence,
                "previous_attempts": attempts
            }

        except Exception as exc:

            attempts.append({
                "url": url,
                "error": repr(exc)
            })

    return {
        "slot": slot,
        "status": "SOURCE_UNRESOLVED",
        "attempts": attempts,
        "publication_approved": False
    }

print("SOURCE_SLOTS:", len(SOURCES))
print("PARALLEL_WORKERS: 4")
print("OUTPUT:", OUT, flush=True)

results = []

with ThreadPoolExecutor(max_workers=4) as pool:

    jobs = {
        pool.submit(acquire, slot, config): slot
        for slot, config in SOURCES.items()
    }

    for future in as_completed(jobs):

        result = future.result()

        results.append(result)

        print(
            result["slot"],
            "|", result["status"],
            "| PAGES:", result.get("pages", 0),
            "| STAGE:", result.get("document_stage", "-"),
            "| TABLES:", result.get("physical_tables", 0),
            flush=True
        )

        if result["status"] == "SOURCE_UNRESOLVED":

            for attempt in result["attempts"]:
                print("SOURCE_ERROR:", attempt, flush=True)

        save("progress.json", results)

acquired = [
    r for r in results
    if r["status"] == "SOURCE_CANDIDATE_ACQUIRED"
]

duplicates = [
    digest for digest, count in Counter(
        r["sha256"] for r in acquired
    ).items()
    if count > 1
]

if duplicates:

    for row in acquired:

        if row["sha256"] in duplicates:
            row["status"] = "DUPLICATE_SOURCE_REVIEW"

manifest = {
    row["slot"]: row
    for row in results
}

save("source-manifest.json", manifest)

print("\n========== PHYSICAL EXTRACTION PILOT ==========")

for row in sorted(
    acquired, key=lambda item: item["slot"]
):

    print("\nSOURCE:", row["slot"])

    for table in row["table_samples"][:1]:

        print(
            "HEADER:",
            json.dumps(table["header"])
        )

        print(
            "TABLE_DIMENSIONS:",
            table["rows"],
            table["column_counts"]
        )

        print(
            "FIRST_DATA_ROW:",
            json.dumps(
                table["first_rows"][:1]
            )
        )

unchanged = all(
    sha(Path(row["path"])) == row["sha256"]
    for row in acquired
)

assert unchanged

summary = {
    "source_slots": len(SOURCES),
    "sources_acquired": len(acquired),
    "unresolved_sources": [
        r["slot"] for r in results
        if r["status"] == "SOURCE_UNRESOLVED"
    ],
    "comedk_sources": sum(
        r["slot"].startswith("COMEDK")
        for r in acquired
    ),
    "kcet_sources": sum(
        r["slot"].startswith("KCET")
        for r in acquired
    ),
    "document_stages": dict(Counter(
        r["document_stage"] for r in acquired
    )),
    "total_pdf_pages": sum(
        r["pages"] for r in acquired
    ),
    "sources_with_physical_tables": sum(
        r["physical_tables"] > 0 for r in acquired
    ),
    "cross_slot_duplicate_hashes": duplicates,
    "source_integrity": "PASS",
    "full_extraction_performed": False,
    "historical_data_overwritten": False,
    "database_writes": 0,
    "migration_applied": False,
    "publication": "NONE",
    "production_approved": False
}

save("summary.json", summary)

print("\n========== 2026 ACQUISITION SUMMARY ==========")

for key, value in summary.items():
    print(key.upper() + ":", json.dumps(value))

print("REPORT_DIRECTORY:", OUT)

if not acquired or duplicates:
    sys.exit(1)