import csv
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pdfplumber

root = Path(sys.argv[1])
verify = root / "data/verification"

pdf_path = verify / "official-snapshots/comedk-2023-round1-official-20230718.pdf"
csv_path = root / "data/historical/COMEDK_2023_Round1.csv"
crosswalk_path = verify / "comedk-2023-r1-course-crosswalk-v2-20261124-155914-767131.csv"
geometry_path = verify / "comedk-2023-r1-column-summary-v2-20261124-155914-767131.json"

expected_pdf = "efd83e6b15494a76f608c74441b5b922f823fc11010e89729c08f4924321ebb5"
expected_csv = "64c03fd6dd861e2581e9f6dda5f2957ea4f64a6d73aa3468992442e7fbf2250f"

layouts = [
    (1, 1, "AD|AE|AG|AI|AL|AM|AS|AU|AVE|BM"),
    (2, 14, "BP|BT|CA|CB|CBD|CD|CE|CG|CH|CI"),
    (3, 27, "CIT|CM|CNW|COS|CSB|CS|CSD|CSI|CSS|CST|CV"),
    (4, 40, "CY|DS|EC|ECS|EE|EIE|EI|ET|IC|IM"),
    (5, 53, "INT|IS|IST|MD|ME|MR|MT|PTE|RA|RI|UO"),
    (6, 66, "VD|VLS"),
]

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))

def write_csv(path, fields, rows):
    with path.open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

for p in (pdf_path, csv_path, crosswalk_path, geometry_path):
    if not p.is_file():
        raise RuntimeError("Required evidence missing: " + str(p))

if sha(pdf_path) != expected_pdf:
    raise RuntimeError("Official PDF checksum mismatch.")

if sha(csv_path) != expected_csv:
    raise RuntimeError("Historical CSV checksum mismatch.")

geometry = json.loads(geometry_path.read_text(encoding="utf-8"))

if (
    geometry.get("geometry_reconciliation") != "PASS"
    or geometry.get("numeric_matches") != 1129
    or geometry.get("crosswalk_entries") != 54
    or geometry.get("geometry_evidence_records") != 1129
):
    raise RuntimeError("Geometry V2 is not in the expected PASS state.")

crosswalk = read_csv(crosswalk_path)

if len(crosswalk) != 54:
    raise RuntimeError("Expected 54 course crosswalk entries.")

crosswalk_by_code = {}

for row in crosswalk:
    code = row["official_course_code"].strip()
    if code in crosswalk_by_code:
        raise RuntimeError("Duplicate official course code in crosswalk: " + code)
    crosswalk_by_code[code] = row

expected_codes = [
    code
    for _, _, layout in layouts
    for code in layout.split("|")
]

if set(expected_codes) != set(crosswalk_by_code):
    raise RuntimeError("Crosswalk official-code set differs from PDF layout.")

stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
output_dir = verify / ("comedk-2023-r1-semantic-review-" + stamp)
output_dir.mkdir(parents=False, exist_ok=False)

heading_pattern = re.compile(r"^([A-Z]{2,4})[-–]")
college_pattern = re.compile(r"E\d{3}")

evidence = []
group_images = []

print("\n========== OFFICIAL COURSE HEADING EXTRACTION ==========", flush=True)

with pdfplumber.open(pdf_path) as doc:
    if len(doc.pages) != 78:
        raise RuntimeError("Expected 78-page official PDF.")

    for group_no, page_no, layout in layouts:
        page = doc.pages[page_no - 1]
        words = page.extract_words()

        college_anchors = [
            w for w in words
            if college_pattern.fullmatch(w["text"])
        ]

        if not college_anchors:
            raise RuntimeError("No college anchors on page " + str(page_no))

        first_row_y = min(float(w["top"]) for w in college_anchors)

        heading_words = []
        for w in words:
            if float(w["top"]) >= first_row_y:
                continue
            m = heading_pattern.match(w["text"])
            if m:
                heading_words.append({
                    "code": m.group(1),
                    "x0": float(w["x0"]),
                    "x1": float(w["x1"]),
                    "top": float(w["top"]),
                    "text": w["text"],
                })

        heading_words.sort(key=lambda x: x["x0"])
        observed_codes = [h["code"] for h in heading_words]
        expected_group_codes = layout.split("|")

        if observed_codes != expected_group_codes:
            raise RuntimeError(
                "Heading order mismatch on page {}: {} != {}".format(
                    page_no, observed_codes, expected_group_codes
                )
            )

        header_top = min(h["top"] for h in heading_words)
        crop_top = max(70, header_top - 6)
        crop_bottom = max(crop_top + 20, first_row_y - 3)

        image_path = output_dir / (
            "group{}_page{}_official_headings.png".format(group_no, page_no)
        )

        page.crop(
            (0, crop_top, float(page.width), crop_bottom)
        ).to_image(
            resolution=260
        ).save(
            str(image_path),
            format="PNG"
        )

        group_images.append(str(image_path))

        centers = [
            (h["x0"] + h["x1"]) / 2.0
            for h in heading_words
        ]

        boundaries = [0.0]
        for i in range(len(centers) - 1):
            boundaries.append((centers[i] + centers[i + 1]) / 2.0)
        boundaries.append(float(page.width))

        print("\nGROUP {} | PAGE {}".format(group_no, page_no))

        for idx, h in enumerate(heading_words):
            code = h["code"]
            left = boundaries[idx]
            right = boundaries[idx + 1]

            column_words = []
            for w in words:
                top = float(w["top"])
                if top < header_top - 3 or top >= first_row_y - 2:
                    continue

                center_x = (float(w["x0"]) + float(w["x1"])) / 2.0
                if left <= center_x < right:
                    column_words.append(w)

            column_words.sort(
                key=lambda w: (
                    round(float(w["top"]), 1),
                    float(w["x0"])
                )
            )

            raw = " ".join(w["text"] for w in column_words).strip()
            raw = re.sub(r"\s+", " ", raw)

            if not raw.startswith(code):
                raise RuntimeError(
                    "Extracted heading does not start with code {} on page {}: {}".format(
                        code, page_no, raw[:100]
                    )
                )

            csv_row = crosswalk_by_code[code]

            item = {
                "group": group_no,
                "pdf_page": page_no,
                "official_course_code": code,
                "official_heading_extracted": raw,
                "internal_branch_code": csv_row["internal_branch_code"],
                "csv_branch_name": csv_row["csv_branch_name"],
                "rank_count": int(csv_row["rank_count"]),
                "visual_evidence_file": str(image_path),
                "semantic_status": "PENDING_HUMAN_REVIEW"
            }

            evidence.append(item)

            print(
                "{} | PDF: {} | CSV: {}".format(
                    code,
                    raw,
                    csv_row["csv_branch_name"]
                )
            )

# Capture the explicit AM->RA notice from the official PDF.
notice_hits = []
with pdfplumber.open(pdf_path) as doc:
    for page_no, page in enumerate(doc.pages, 1):
        text = page.extract_text() or ""
        if (
            "AM-AUTOMATION AND ROBOTICS ENGINEERING" in text
            and "RA-ROBOTICS AND AUTOMATION" in text
        ):
            notice_hits.append(page_no)

if not notice_hits:
    raise RuntimeError("Expected AM->RA notice was not found in official PDF text.")

evidence_csv = output_dir / "official-course-heading-evidence.csv"
report_json = output_dir / "semantic-review-summary.json"

write_csv(
    evidence_csv,
    [
        "group", "pdf_page", "official_course_code",
        "official_heading_extracted", "internal_branch_code",
        "csv_branch_name", "rank_count",
        "visual_evidence_file", "semantic_status"
    ],
    evidence
)

report = {
    "dataset": "COMEDK_2023_Round1.csv",
    "official_pdf_sha256": expected_pdf,
    "historical_csv_sha256": expected_csv,
    "numeric_reconciliation": "PASS_1129_OF_1129",
    "geometry_reconciliation": "PASS_1129_OF_1129",
    "official_course_columns": 54,
    "heading_evidence_records": len(evidence),
    "representative_pages": [x[1] for x in layouts],
    "visual_evidence_files": group_images,
    "am_to_ra_notice_pages": notice_hits,
    "official_course_name_validation": "PENDING_HUMAN_REVIEW",
    "database_validation": "NOT_YET_PERFORMED",
    "final_verdict": "NEEDS_REVIEW",
    "publication_authorized": False,
    "created_at_utc": datetime.now(timezone.utc).isoformat()
}

report_json.write_text(
    json.dumps(report, indent=2),
    encoding="utf-8"
)

print("\n========== SEMANTIC EVIDENCE SAVED ==========")
print("HEADING_RECORDS:", len(evidence))
print("AM_TO_RA_NOTICE_PAGES:", ",".join(map(str, notice_hits)))
print("EVIDENCE_CSV:", evidence_csv)
print("SUMMARY_JSON:", report_json)
print("IMAGE_FOLDER:", output_dir)
print("OFFICIAL_NAME_VERIFICATION: PENDING_HUMAN_REVIEW")
print("DATABASE_VALIDATION: PENDING")
print("FINAL_VERDICT: NEEDS_REVIEW")
print("DATABASE_WRITES: NONE")
print("SOURCE_CSV_CHANGES: NONE")
print("PUBLICATION: NONE")
