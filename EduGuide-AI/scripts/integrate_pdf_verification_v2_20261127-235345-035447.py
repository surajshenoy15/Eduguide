import sys
import json
import hashlib
import shutil
from pathlib import Path

root = Path(sys.argv[1])
out = Path(sys.argv[2])
previous = Path(sys.argv[3])
old_test = Path(sys.argv[4])
new_test = Path(sys.argv[5])

manifest = json.loads(
    (previous / "source-change-manifest.json").read_text(
        encoding="utf-8-sig"
    )
)

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

changes = {}
originals = {}

def read(name):

    raw = (root / name).read_bytes()

    assert sha(raw) == manifest[name]["after"], (
        "Unexpected source modification", name
    )

    originals[name] = raw

    return raw.decode("utf-8-sig").replace("\r\n", "\n")

def replace(source, old, new):

    assert source.count(old) == 1, old

    return source.replace(old, new)

# ==========================================
# 1. Preserve physical table-cell coordinates
# ==========================================

name = "backend/app/features/admissions/pdf_extractor.py"

source = read(name)

source = replace(
    source,
    '''                    "bbox": table.bbox,
                    "college_headers": headings,''',
    '''                    "bbox": table.bbox,
                    "page_width": page.width,
                    "page_height": page.height,
                    "page_rotation": page.rotation,
                    "cell_boxes": [
                        list(row.cells) for row in table.rows
                    ],
                    "college_headers": headings,'''
)

# ==========================================
# 2. Independent PDFium text engine
# ==========================================

verifier = r'''

def pdfium_box(cell, rotation, width, height):

    x0, y0, x1, y1 = cell

    if rotation == 0:
        return (x0, height-y1, x1, height-y0)

    if rotation == 90:
        return (y0, x0, y1, x1)

    if rotation == 180:
        return (width-x1, y0, width-x0, y1)

    if rotation == 270:
        return (
            height-y1, width-x1,
            height-y0, width-x0
        )

    raise ValueError("Unsupported page rotation")


def cell_text(value):

    return re.sub(r"\s+", "", value or "")


def independent_cell_check(path, raw_path, exam):

    import pypdfium2 as pdfium

    checked = 0
    numeric_cells = 0
    empty_cells = 0
    mismatch_count = 0

    examples = []

    pages = set()
    current_number = None
    page = None
    textpage = None

    document = pdfium.PdfDocument(str(path))

    def flag(item, row, column, expected, observed, reason):

        nonlocal mismatch_count

        mismatch_count += 1

        if len(examples) < 30:

            examples.append({
                "page": item["page"],
                "table": item["table"],
                "row": row,
                "column": column,
                "primary_text": expected,
                "independent_text": observed,
                "reason": reason
            })

    try:

        with raw_path.open(
            encoding="utf-8"
        ) as handle:

            for line in handle:

                item = json.loads(line)

                matrix = item["matrix"]

                if not matrix:
                    continue

                header = [clean(x) for x in matrix[0]]

                if exam == "KCET":

                    if compact(header[0]) != "coursename":
                        continue

                    first_rank_column = 1

                else:

                    if [
                        compact(x) for x in header[:3]
                    ] != [
                        "collegecode",
                        "collegename",
                        "seatcategory"
                    ]:
                        continue

                    first_rank_column = 3

                number = item["page"]

                if number != current_number:

                    if textpage is not None:
                        textpage.close()

                    if page is not None:
                        page.close()

                    page = document[number-1]
                    textpage = page.get_textpage()
                    current_number = number

                pages.add(number)

                width = item["page_width"]
                height = item["page_height"]
                rotation = item["page_rotation"]

                actual_width, actual_height = page.get_size()

                bbox = page.get_bbox()

                if (
                    abs(actual_width-width) > 0.1
                    or abs(actual_height-height) > 0.1
                    or page.get_rotation() != rotation
                    or abs(bbox[0]) > 0.1
                    or abs(bbox[1]) > 0.1
                ):

                    flag(
                        item, None, None, None, None,
                        "PAGE_GEOMETRY_MISMATCH"
                    )

                    continue

                boxes = item["cell_boxes"]

                if len(boxes) != len(matrix):

                    flag(
                        item, None, None, None, None,
                        "TABLE_GEOMETRY_MISMATCH"
                    )

                    continue

                for ri, cells in enumerate(matrix[1:], 1):

                    if len(boxes[ri]) != len(cells):

                        flag(
                            item, ri+1, None, None, None,
                            "ROW_GEOMETRY_MISMATCH"
                        )

                        continue

                    for ci in range(
                        first_rank_column, len(cells)
                    ):

                        expected = cell_text(cells[ci])

                        cell = boxes[ri][ci]

                        if cell is None:

                            flag(
                                item, ri+1, ci,
                                expected, None,
                                "MISSING_PHYSICAL_CELL"
                            )

                            continue

                        coords = pdfium_box(
                            cell, rotation, width, height
                        )

                        observed = cell_text(
                            textpage.get_text_bounded(*coords)
                        )

                        checked += 1

                        if expected != observed:

                            flag(
                                item, ri+1, ci,
                                expected, observed,
                                "INDEPENDENT_TEXT_MISMATCH"
                            )

                            continue

                        try:

                            # Use the unmodified primary text
                            # for strict rank syntax validation.

                            value = parse_rank(
                                cells[ci], exam
                            )

                        except ValueError:

                            flag(
                                item, ri+1, ci,
                                expected, observed,
                                "INVALID_RANK_SYNTAX"
                            )

                            continue

                        if value is None:
                            empty_cells += 1

                        else:
                            numeric_cells += 1

    finally:

        if textpage is not None:
            textpage.close()

        if page is not None:
            page.close()

        document.close()

    return {
        "engine": "PDFium",
        "checked_rank_cells": checked,
        "matched_numeric_cells": numeric_cells,
        "matched_empty_cells": empty_cells,
        "pages_checked": len(pages),
        "mismatch_count": mismatch_count,
        "mismatch_examples": examples,
        "independent_text_engine": True,
        "independent_table_detection": False,
        "status": (
            "PASS"
            if checked and numeric_cells
            and not mismatch_count
            else "FAIL"
        )
    }

'''

source = replace(
    source,
    "\ndef process_pdf(",
    verifier + "\ndef process_pdf("
)

# ==========================================
# 3. Integrate verification into uploads
# ==========================================

source = replace(
    source,
    '''    issues = list(source["metadata_issues"])''',
    '''    independent = independent_cell_check(
        path,
        output / (slot + "-raw-tables.jsonl"),
        exam
    )

    issues = list(source["metadata_issues"])

    if (
        independent["status"] != "PASS"
        or independent["matched_numeric_cells"] != len(rows)
    ):
        issues.append("INDEPENDENT_RANK_VERIFICATION_FAILED")'''
)

source = replace(
    source,
    '''        and reconciliation["status"] == "PASS"
    )''',
    '''        and reconciliation["status"] == "PASS"
        and independent["status"] == "PASS"
        and independent["matched_numeric_cells"] == len(rows)
    )'''
)

source = replace(
    source,
    '''        "numeric_reconciliation": reconciliation,''',
    '''        "numeric_reconciliation": reconciliation,
        "independent_cell_verification": independent,'''
)

changes[name] = source

# ==========================================
# 4. Existing main admin upload interface
# ==========================================

name = "frontend/src/pages/AdminDataIntegrity.jsx"

source = read(name)

source = replace(
    source,
    '''     <p>Document stage: {result.document_stage}</p>''',
    '''     <p>Independent rank verification:
       {' '}{result.independent_cell_verification?.status || 'Not run'}
     </p>

     <p>Physical rank cells checked:
       {' '}{Number(result.independent_cell_verification?.checked_rank_cells || 0).toLocaleString('en-IN')}
     </p>

     <p>Document stage: {result.document_stage}</p>'''
)

source = replace(
    source,
    '''         {item.issues?.map((x,i)=><p key={i}>{x}</p>)}''',
    '''         <p>Independent rank verification:
           {' '}{item.independent_cell_verification?.status || 'Not run'}
         </p>

         {item.issues?.map((x,i)=><p key={i}>{x}</p>)}'''
)

changes[name] = source

# ==========================================
# 5. Extend actual PDF regression fixtures
# ==========================================

test = old_test.read_text(
    encoding="utf-8-sig"
).replace("\r\n", "\n")

test = replace(
    test,
    '''    ("COMEDK-2026-R2", "COMEDK", "GENERAL", 181),
    ("KCET-2026-R2-HK", "KCET", "HK", 3706)''',
    '''    ("COMEDK-2026-R1", "COMEDK", "GENERAL", 1191),
    ("COMEDK-2026-R2", "COMEDK", "GENERAL", 181),
    ("COMEDK-2026-R3", "COMEDK", "GENERAL", 547),
    ("COMEDK-2026-R4", "COMEDK", "GENERAL", 368),
    ("KCET-2026-R1-GENERAL", "KCET", "GENERAL", 20978),
    ("KCET-2026-R1-HK", "KCET", "HK", 5129),
    ("KCET-2026-R2-GENERAL", "KCET", "GENERAL", 16025),
    ("KCET-2026-R2-HK", "KCET", "HK", 3706)'''
)

test = replace(
    test,
    '''    body = {
        "exam": exam,
        "year": "2026",
        "round_no": "2",''',
    '''    body = {
        "exam": exam,
        "year": "2026",
        "round_no": slot.split("-")[2][1:],'''
)

test = replace(
    test,
    '''    assert result["numeric_reconciliation"]["status"] == "PASS"''',
    '''    assert result["numeric_reconciliation"]["status"] == "PASS"

    independent = result["independent_cell_verification"]

    assert independent["status"] == "PASS", independent

    assert independent["matched_numeric_cells"] == count

    assert independent["mismatch_count"] == 0

    assert independent["checked_rank_cells"] == (
        independent["matched_numeric_cells"]
        + independent["matched_empty_cells"]
    )

    print(
        "INDEPENDENT_RANK_CELLS_CHECKED:",
        independent["checked_rank_cells"]
    )

    print("INDEPENDENT_PDFIUM_TEXT_CHECK: PASS")'''
)

test = replace(
    test,
    "assert len(inventory.json()) == 2",
    "assert len(inventory.json()) == 8"
)

test = replace(
    test,
    '''        select(func.count()).select_from(DataImport)
    ) == 2''',
    '''        select(func.count()).select_from(DataImport)
    ) == 8'''
)

test = replace(
    test,
    'print("REAL_PDF_DOCUMENTS_TESTED: 2")',
    'print("REAL_PDF_DOCUMENTS_TESTED: 8")'
)

test = replace(
    test,
    'print("EXACT_RECORDS_VERIFIED: 3887")',
    'print("EXACT_RECORDS_VERIFIED: 48125")'
)

# ==========================================
# 6. Verify intentional extraction corruption
# ==========================================

negative_test = r'''

# Deliberately alter one extracted cell in an
# isolated temporary file, never the historical data.

import tempfile
import json

from app.features.admissions.pdf_extractor import (
    process_pdf,
    independent_cell_check
)

with tempfile.TemporaryDirectory() as folder:

    work = Path(folder)

    document = next(
        acquisition.glob("COMEDK-2026-R2-*.pdf")
    )

    process_pdf(
        document, work, "COMEDK", 2026, 2, "GENERAL"
    )

    raw = work / "COMEDK-2026-R2-raw-tables.jsonl"

    tables = [
        json.loads(line)
        for line in raw.read_text(
            encoding="utf-8"
        ).splitlines()
    ]

    altered = False

    for table in tables:

        for row in table["matrix"][1:]:

            for ci in range(3, len(row)):

                value = str(row[ci] or "").strip()

                if value.isdigit():

                    row[ci] = str(int(value)+1)

                    altered = True
                    break

            if altered:
                break

        if altered:
            break

    assert altered

    corrupted = work / "corrupted-test.jsonl"

    corrupted.write_text(
        "\n".join(
            json.dumps(table)
            for table in tables
        ),
        encoding="utf-8"
    )

    result = independent_cell_check(
        document, corrupted, "COMEDK"
    )

    assert result["status"] == "FAIL"

    assert result["mismatch_count"] >= 1

    print("INTENTIONAL_RANK_CORRUPTION_REJECTION: PASS")

'''

test = replace(
    test,
    'print("AUTOMATIC_PDF_INGESTION: PASS")',
    negative_test +
    '\nprint("AUTOMATIC_PDF_VERIFICATION_V2: PASS")'
)

compile(test, str(new_test), "exec")

# ==========================================
# 7. Backup and apply
# ==========================================

for name, content in changes.items():

    if name.endswith(".py"):
        compile(content, name, "exec")

    assert (root / name).read_bytes() == originals[name]

    backup = out / "backups" / name
    backup.parent.mkdir(parents=True, exist_ok=True)

    shutil.copy2(root / name, backup)

written = []

try:

    for name, content in changes.items():

        path = root / name

        assert path.read_bytes() == originals[name]

        written.append(name)

        path.write_text(content, encoding="utf-8")

    new_test.write_text(test, encoding="utf-8")

except Exception:

    for name in written:

        (root / name).write_bytes(originals[name])

    raise

(out / "source-change-manifest.json").write_text(
    json.dumps({
        name:{
            "before":sha(originals[name]),
            "after":sha((root / name).read_bytes())
        }
        for name in changes
    }, indent=2),
    encoding="utf-8"
)

print("INDEPENDENT_VERIFIER_INTEGRATION: PASS")
print("MAIN_ADMIN_INTERFACE_UPDATED: YES")
print("NEW_DASHBOARD_CREATED: NO")
print("DATABASE_MIGRATION_REQUIRED: NO")
