import sys
import json
import hashlib
import urllib.request

from pathlib import Path
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed

root = Path(sys.argv[1])

stamp = datetime.now(timezone.utc).strftime(
    "%Y%m%d-%H%M%S-%f"
)

output = root / "data/recovered_sources" / ("kcet-" + stamp)
output.mkdir(parents=True)

verify = root / "data/verification"

KEA = "https://cetonline.karnataka.gov.in/keawebentry456"

sources = {
    "2022-R1-GENERAL": [
        "https://static.collegedekho.com/media/uploads/2022/10/28/engg_cutoff_gen-2.pdf"
    ],
    "2022-R2-HK": [
        "https://static.collegedekho.com/media/uploads/2022/11/23/kcet-round-2-engineering-cutoff-2022-hyd-kar.pdf"
    ],
    "2022-R3-GENERAL": [
        "https://static.collegedekho.com/media/uploads/2022/12/27/general-second-extended-round-allotment-cutoff.pdf"
    ],
    "2023-R1-GENERAL": [
        KEA + "/cet2023/ENGG_CUTOFF_2023_GENenglish.pdf",
        "https://education.indianexpress.com/storage/pdf/8f7dadcbe9775c5d4df8.pdf"
    ],
    "2023-R2-HK": [
        "https://education.indianexpress.com/storage/pdf/bfaaad848b391b3deebb.pdf"
    ],
    "2023-R3-HK": [
        "https://media.getmyuni.com/assets/downloadables/cfc72be9-ac91-4f95-8e46-ea568c26b511.pdf"
    ],
    "2024-R1-GENERAL": [
        KEA + "/ugcet2024/ENGG_CUTOFF_2024_GEN_R1kannada.pdf",
        "https://media.getmyuni.com/assets/downloadables/4aca6ee0-18c6-4f01-9956-2d272014a48e.pdf"
    ],
    "2024-R1-HK-FINAL": [
        "https://static.zollege.in/public/image/KCET_Round_1_Hyderabad_Karnataka__d5ec73ae5c0ce1db40f04baf23b5314e.pdf"
    ],
    "2024-R2-HK": [
        KEA + "/ugcet2024/ENGG_CUTOFF_2024_HK_R2_FIN.pdf",
        "https://karnatakahelp.in/wp-content/uploads/2024/09/ENGG_CUTOFF_2024_HK_R2_FIN_KarnatakaHelp.in_.pdf"
    ],
    "2024-R3-GENERAL": [
        KEA + "/ugcet2024/ENGG_CUTOFF_2024_GEN_EXT_RNDenglish.pdf"
    ],
    "2025-R2-HK": [
        KEA + "/ugcet2025/PROF_CODE_E_H_30082025english.pdf",
        KEA + "/ugcet2025/PROF_CODE_E_H_30082025kannada.pdf",
        "https://cdn-images.prepp.in/public/image/kcet-2025-cutoff-hyderabad-karnataka-region-round-2-1772536212.pdf"
    ]
}

def digest(raw):
    return hashlib.sha256(raw).hexdigest()

originals = {
    str(p): digest(p.read_bytes())
    for p in (root / "data/pdfs").rglob("*.pdf")
}

original_hashes = set(originals.values())

def inspect_pdf(raw):
    import io

    try:
        import fitz

        with fitz.open(stream=raw, filetype="pdf") as doc:
            return {
                "pages": len(doc),
                "first_page_text": doc[0].get_text()[:1500]
            }

    except ImportError:
        import pdfplumber

        with pdfplumber.open(io.BytesIO(raw)) as doc:
            return {
                "pages": len(doc.pages),
                "first_page_text": (
                    doc.pages[0].extract_text() or ""
                )[:1500]
            }

def recover(slot, index, url):

    result = {
        "slot": slot,
        "requested_url": url,
        "status": "FAILED"
    }

    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0"}
        )

        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read(20 * 1024 * 1024 + 1)
            result["final_url"] = r.geturl()

        if len(raw) > 20 * 1024 * 1024:
            raise ValueError("PDF exceeds size limit")

        if not raw.startswith(b"%PDF-"):
            raise ValueError("Response is not a PDF")

        checksum = digest(raw)

        result["sha256"] = checksum
        result["bytes"] = len(raw)

        if checksum in original_hashes:
            result["status"] = "DUPLICATE_EXISTING"
            return result

        metadata = inspect_pdf(raw)

        if metadata["pages"] < 1:
            raise ValueError("Empty PDF")

        path = output / (
            slot + "-" + str(index) + ".pdf"
        )

        with path.open("xb") as f:
            f.write(raw)

        result.update(metadata)

        result["path"] = str(path)
        result["status"] = "CANDIDATE_UNVERIFIED"

    except Exception as exc:
        result["error"] = str(exc)[:300]

    return result

jobs = [
    (slot, index, url)
    for slot, urls in sources.items()
    for index, url in enumerate(urls, 1)
]

results = []

print("MISSING_OR_REPLACEMENT_SLOTS:", len(sources))
print("DOWNLOAD_CANDIDATES:", len(jobs))
print("PARALLEL_DOWNLOADS: 5", flush=True)

with ThreadPoolExecutor(max_workers=5) as pool:

    futures = [
        pool.submit(recover, *job)
        for job in jobs
    ]

    for future in as_completed(futures):
        result = future.result()
        results.append(result)

        print(
            result["slot"],
            "|", result["status"],
            "| PAGES:", result.get("pages", "-"),
            "|", result.get("error", ""),
            flush=True
        )

recovered = {
    r["slot"] for r in results
    if r["status"] == "CANDIDATE_UNVERIFIED"
}

duplicates = {}

for r in results:
    if r.get("sha256"):
        duplicates.setdefault(
            r["sha256"], []
        ).append(r["slot"])

duplicates = {
    k: sorted(set(v))
    for k, v in duplicates.items()
    if len(set(v)) > 1
}

unchanged = all(
    Path(p).exists() and
    digest(Path(p).read_bytes()) == h
    for p, h in originals.items()
)

summary = {
    "requested_slots": sorted(sources),
    "candidate_slots": sorted(recovered),
    "unrecovered_slots": sorted(set(sources) - recovered),
    "cross_slot_duplicate_hashes": duplicates,
    "results": results,
    "original_sources_unchanged": unchanged,
    "publication": "NONE"
}

report = verify / (
    "kcet-source-recovery-batch-" + stamp + ".json"
)

report.write_text(
    json.dumps(summary, indent=2),
    encoding="utf-8"
)

print("\n========== RECOVERY SUMMARY ==========")
print("REQUESTED_SLOTS:", len(sources))
print("CANDIDATE_SLOTS:", len(recovered))
print("UNRECOVERED_SLOTS:", summary["unrecovered_slots"])
print("CROSS_SLOT_DUPLICATES:", len(duplicates))
print("ORIGINAL_SOURCES_UNCHANGED:", unchanged)
print("DATABASE_WRITES: NONE")
print("PUBLICATION: NONE")
print("REPORT:", report)

assert unchanged