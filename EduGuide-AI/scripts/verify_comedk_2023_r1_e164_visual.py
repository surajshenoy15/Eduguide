import hashlib
import re
import sys
from datetime import datetime
from pathlib import Path

import pdfplumber

root = Path(sys.argv[1])

pdf_path = (
    root / "data/verification/official-snapshots/"
    "comedk-2023-round1-official-20230718.pdf"
)

expected_pdf = (
    "efd83e6b15494a76f608c74441b5b922"
    "f823fc11010e89729c08f4924321ebb5"
)

if not pdf_path.is_file():
    raise RuntimeError("Official Round 1 snapshot is missing.")

actual = hashlib.sha256(pdf_path.read_bytes()).hexdigest()

if actual != expected_pdf:
    raise RuntimeError("Official PDF checksum mismatch.")

stamp = datetime.now().strftime("%Y%m%d-%H%M%S")

out_dir = (
    root / "data/verification" /
    ("comedk-2023-r1-e164-visual-review-" + stamp)
)

if out_dir.exists():
    raise RuntimeError("Output directory already exists.")

out_dir.mkdir(parents=True)

page_no = 11

with pdfplumber.open(pdf_path) as doc:
    page = doc.pages[page_no - 1]
    words = page.extract_words()

    am_words = [
        w for w in words
        if re.match(r"^AM[-–]", w["text"])
    ]

    if len(am_words) != 1:
        raise RuntimeError(
            "Expected exactly one AM header on page 11; found "
            + str(len(am_words))
        )

    am = am_words[0]

    header_crop = (
        max(0, float(am["x0"]) - 55),
        max(0, float(am["top"]) - 12),
        min(float(page.width), float(am["x1"]) + 85),
        min(float(page.height), float(am["bottom"]) + 95),
    )

    header_out = out_dir / "page11_am_official_heading.png"

    page.crop(header_crop).to_image(
        resolution=300
    ).save(
        str(header_out),
        format="PNG"
    )

    e164 = [
        w for w in words
        if w["text"].upper() == "E164"
    ]

    if not e164:
        raise RuntimeError("E164 not found on page 11.")

    min_top = min(float(w["top"]) for w in e164)
    max_bottom = max(float(w["bottom"]) for w in e164)

    row_crop = (
        35,
        max(0, min_top - 18),
        float(page.width) - 20,
        min(float(page.height), max_bottom + 38),
    )

    row_out = out_dir / "page11_e164_cutoff_rows.png"

    page.crop(row_crop).to_image(
        resolution=300
    ).save(
        str(row_out),
        format="PNG"
    )

    text = page.extract_text() or ""

    notice_phrase = (
        "E164-REVA UNIVERSITY-AM-AUTOMATION AND ROBOTICS ENGINEERING "
        "IS NOW CHANGED TO RA-ROBOTICS AND AUTOMATION"
    )

    if notice_phrase not in text:
        raise RuntimeError(
            "Expected REVA AM->RA notice not found on page 11."
        )

    footer_crop = (
        20,
        max(0, float(page.height) - 95),
        float(page.width) - 20,
        float(page.height) - 15,
    )

    notice_out = out_dir / "page11_reva_am_to_ra_notice.png"

    page.crop(footer_crop).to_image(
        resolution=300
    ).save(
        str(notice_out),
        format="PNG"
    )

print("\n========== E164 VISUAL REVIEW ==========")
print("OFFICIAL_PDF_SHA256: PASS")
print("PAGE:", page_no)
print("E164_ANCHORS_FOUND:", len(e164))
print("AM_HEADER_IMAGE:", header_out)
print("E164_ROWS_IMAGE:", row_out)
print("REVA_NOTICE_IMAGE:", notice_out)
print("OUTPUT_FOLDER:", out_dir)
print("DATABASE_WRITES: NONE")
print("SOURCE_CSV_CHANGES: NONE")
print("PUBLICATION: NONE")
print("FINAL_VERDICT: NEEDS_REVIEW")
