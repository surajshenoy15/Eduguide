import json
import re
import hashlib

from pathlib import Path

import pdfplumber
import pypdfium2 as pdfium

from app.features.admissions.pdf_extractor import pdfium_box

root = Path("/evidence")

path = root / "comedk-2026-final-seat-fee.pdf"

assert hashlib.sha256(path.read_bytes()).hexdigest() == (
    "872dfc90bf54018a9473dfa037d56b533ed245710100e8e8487e5e0600d3b956"
)

catalogue = json.loads(
    (root / "college-evidence-catalogue.json")
    .read_text(encoding="utf-8")
)

records = catalogue["comedk_2026_programmes"]

index = {
    (x["source_page"], x["source_row"]): x
    for x in records
}

assert len(index) == len(records) == 1064

header = [
    "collegecode",
    "collegename",
    "coursecodeandcoursename",
    "totalseats",
    "gmseats",
    "kkrseats",
    "tuitionfee",
    "otherfee",
    "totalfee"
]

fields = [
    "total_seats",
    "GM_seats",
    "KKR_seats",
    "annual_tuition_inr",
    "annual_other_fee_inr",
    "listed_annual_fee_inr"
]


def lexical(value):

    return "".join(
        c for c in str(value or "").casefold().replace("&", " and ")
        if c.isalnum()
    )


def numeric(value, allow_dash=False):

    value = re.sub(
        r"[\s,]+", "", str(value or "")
    )

    if allow_dash and value in {"-", "–", "—"}:
        return 0

    if not re.fullmatch(r"\d+", value):
        raise ValueError(
            "Unexpected fee or seat cell: " + repr(value)
        )

    return int(value)


doc = pdfium.PdfDocument(str(path))

seen = set()
checked = 0
totals_checked = 0

try:

    with pdfplumber.open(path) as pdf:

        assert len(pdf.pages) == len(doc) == 51

        for page_no, page in enumerate(pdf.pages, 1):

            matches = []

            for table in page.find_tables():

                matrix = table.extract()

                if matrix and [
                    lexical(x) for x in matrix[0]
                ] == header:

                    matches.append((table, matrix))

            if len(matches) != 1:
                print("TABLE_HEADERS:", page_no, [
                    t.extract()[0] for t in page.find_tables()
                    if t.extract()
                ], flush=True)
            assert len(matches) == 1, page_no

            table, matrix = matches[0]

            independent_page = doc[page_no-1]

            textpage = independent_page.get_textpage()

            try:

                width, height = independent_page.get_size()

                assert abs(width-page.width) < 0.1
                assert abs(height-page.height) < 0.1

                assert (
                    independent_page.get_rotation()
                    == page.rotation
                )

                bbox = independent_page.get_bbox()

                assert abs(bbox[0]) < 0.1
                assert abs(bbox[1]) < 0.1

                for ri, cells in enumerate(matrix[1:], 1):

                    if not any(cells):
                        continue

                    row_no = ri+1

                    if lexical(cells[2]) == "total":

                        expected_values = [
                            24576, 20837, 3739
                        ]

                        for ci, expected in enumerate(
                            expected_values, 3
                        ):

                            box = table.rows[ri].cells[ci]

                            assert box is not None

                            observed = textpage.get_text_bounded(
                                *pdfium_box(
                                    box,
                                    page.rotation,
                                    page.width,
                                    page.height
                                )
                            )

                            assert numeric(observed) == expected
                            assert numeric(cells[ci]) == expected

                            totals_checked += 1

                        continue

                    record = index[(page_no, row_no)]

                    assert lexical(cells[0]) == lexical(
                        record["college_code"]
                    )

                    assert lexical(cells[1]) == lexical(
                        record["college"]
                    )

                    assert lexical(cells[2]) == lexical(
                        record["branch_code"] + record["branch"]
                    )

                    for ci, field in enumerate(fields, 3):

                        box = table.rows[ri].cells[ci]

                        assert box is not None

                        observed = textpage.get_text_bounded(
                            *pdfium_box(
                                box,
                                page.rotation,
                                page.width,
                                page.height
                            )
                        )

                        allow_dash = ci in {3,4,5,7}

                        expected = record[field]

                        assert numeric(
                            cells[ci], allow_dash
                        ) == expected

                        assert numeric(
                            observed, allow_dash
                        ) == expected, (
                            page_no, row_no, field,
                            observed, expected
                        )

                        checked += 1

                    seen.add((page_no,row_no))

            finally:

                textpage.close()
                independent_page.close()

            print(
                "VERIFIED_FEE_PAGE:",page_no,
                "| CHECKED_CELLS:",checked,
                flush=True
            )

finally:

    doc.close()

assert seen == set(index)
assert checked == 1064*6
assert totals_checked == 3

print("PROGRAMMES_VERIFIED:",len(seen))
print("PROGRAMME_NUMERIC_CELLS:",checked)
print("PUBLISHED_TOTAL_CELLS:",totals_checked)
print("INDEPENDENT_FEE_CELL_VERIFICATION: PASS")
