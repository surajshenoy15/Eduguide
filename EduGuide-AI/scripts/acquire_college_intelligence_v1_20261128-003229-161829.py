import csv
import re
import json
import hashlib
import unicodedata

from pathlib import Path
from collections import Counter
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urlsplit, urljoin

import httpx
import pdfplumber


ROOT = Path("/fixtures")
OUT = Path("/tmp/college-intelligence")

OUT.mkdir(exist_ok=False)

DIRECTORY_URL = (
    "https://www.comedk.org/be-colleges"
)

FEE_URL = (
    "https://www.comedk.org/uploads/"
    "Engineering-Final-Seat-Availability%20"
    "%26%20Fee-before-start-of-Round-1."
    "%20Notified-on-14.07.2026.pdf"
)

EXPECTED_PAGES = 51

EXPECTED_SEATS = {
    "total": 24576,
    "GM": 20837,
    "KKR": 3739
}

MANIFEST = []


def sha(raw):

    return hashlib.sha256(raw).hexdigest()


def clean(value):

    return " ".join(
        str(value or "").split()
    )


def lexical(value):

    text = unicodedata.normalize(
        "NFKC", clean(value)
    ).casefold()

    text = text.replace("&", " and ")

    return "".join(
        ch for ch in text if ch.isalnum()
    )


def save_json(name, data):

    path = OUT / name

    path.write_text(
        json.dumps(
            data,
            ensure_ascii=False,
            indent=2
        ),
        encoding="utf-8"
    )

    return path


def official_url(url):

    parsed = urlsplit(url)

    return (
        parsed.scheme == "https"
        and parsed.hostname in {
            "www.comedk.org",
            "comedk.org"
        }
        and parsed.username is None
        and parsed.password is None
        and parsed.port in {None,443}
    )


# ======================================
# 1. Bounded official source acquisition
# ======================================

def download(url, filename, max_bytes):

    original_url = url

    with httpx.Client(
        timeout=45,
        follow_redirects=False,
        trust_env=False,
        headers={
            "User-Agent":"EduGuideCollegeResearch/1.0"
        }
    ) as client:

        for attempt in range(5):

            if not official_url(url):

                raise ValueError(
                    "Unapproved download host"
                )

            with client.stream("GET",url) as response:

                if response.is_redirect:

                    url = urljoin(
                        url,
                        response.headers["location"]
                    )

                    continue

                response.raise_for_status()

                buffer = bytearray()

                for chunk in response.iter_bytes():

                    buffer.extend(chunk)

                    if len(buffer) > max_bytes:

                        raise ValueError(
                            "Source size exceeds limit"
                        )

                raw = bytes(buffer)

                break

        else:

            raise RuntimeError(
                "Too many source redirects"
            )

    if filename.endswith(".pdf"):

        assert raw.startswith(b"%PDF-")

    elif filename.endswith(".html"):

        assert b"<html" in raw[:8192].lower()

    path = OUT / filename

    path.write_bytes(raw)

    entry = {
        "source_url": original_url,
        "final_url": url,
        "filename": filename,
        "sha256": sha(raw),
        "bytes": len(raw),
        "retrieved_at": datetime.now(
            timezone.utc
        ).isoformat()
    }

    MANIFEST.append(entry)

    print(
        "OFFICIAL_SOURCE_DOWNLOADED:",
        filename,
        "| BYTES:", len(raw),
        "| SHA256:", entry["sha256"],
        flush=True
    )

    return path, entry


directory_file, directory_source = download(
    DIRECTORY_URL,
    "comedk-college-directory.html",
    5*1024*1024
)

fee_file, fee_source = download(
    FEE_URL,
    "comedk-2026-final-seat-fee.pdf",
    32*1024*1024
)


# ======================================
# 2. Parse official college directory
# ======================================

class DirectoryParser(HTMLParser):

    def __init__(self):

        super().__init__(convert_charrefs=True)

        self.rows = []
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, attrs):

        if tag == "tr":

            self.row = []

        elif (
            tag in {"td","th"}
            and self.row is not None
        ):

            self.cell = {
                "parts":[],
                "links":[]
            }

        elif tag == "a" and self.cell is not None:

            href = dict(attrs).get("href")

            if href:

                self.cell["links"].append(href)

    def handle_data(self, data):

        if self.cell is not None:

            self.cell["parts"].append(data)

    def handle_endtag(self, tag):

        if (
            tag in {"td","th"}
            and self.cell is not None
        ):

            self.row.append({
                "text":clean(
                    " ".join(self.cell["parts"])
                ),
                "links":self.cell["links"]
            })

            self.cell = None

        elif tag == "tr" and self.row is not None:

            self.rows.append(self.row)
            self.row = None


parser = DirectoryParser()

parser.feed(
    directory_file.read_text(
        encoding="utf-8",
        errors="strict"
    )
)

directory = {}

header_found = False

for row in parser.rows:

    cells = [
        item["text"]
        for item in row
    ]

    if len(cells) != 3:
        continue

    if [
        lexical(x) for x in cells
    ] == [
        "collegecode",
        "engineeringcolleges",
        "location"
    ]:

        header_found = True
        continue

    code, name, region = cells

    code = code.upper()

    if not re.fullmatch(r"E\d{3}",code):
        continue

    assert code not in directory, (
        "Duplicate directory code",code
    )

    assert name and region

    links = []

    for url in row[1]["links"]:

        url = urljoin(DIRECTORY_URL,url)

        parsed = urlsplit(url)

        if (
            parsed.scheme in {"https","http"}
            and parsed.hostname
            and not parsed.username
            and not parsed.password
        ):

            links.append(url)

    directory[code] = {
        "exam":"COMEDK",
        "college_code":code,
        "college":name,
        "reported_region":region,
        "reported_website":links[0] if links else None,
        "source_url":DIRECTORY_URL,
        "source_sha256":directory_source["sha256"],
        "retrieved_at":directory_source["retrieved_at"],
        "campus_coordinates_verified":False,
        "municipal_boundary_verified":False
    }

assert header_found

assert len(directory) >= 100

print("OFFICIAL_DIRECTORY_COLLEGES:",len(directory))

print(
    "DIRECTORY_REGION_COUNTS:",
    json.dumps(
        Counter(
            item["reported_region"].upper()
            for item in directory.values()
        ),
        sort_keys=True
    )
)


# ======================================
# 3. Extract 2026 seat and fee matrix
# ======================================

def number(value, allow_dash=False):

    text = clean(value).replace(",","")

    if allow_dash and text in {"-","–","—"}:

        return 0

    if not re.fullmatch(r"\d+",text):

        raise ValueError(
            "Unexpected numeric cell: "+repr(value)
        )

    return int(text)


expected_header = [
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

programmes = {}
published_totals = None
page_counts = []

with pdfplumber.open(fee_file) as pdf:

    assert len(pdf.pages) == EXPECTED_PAGES

    title = lexical(
        pdf.pages[0].extract_text()
    )

    assert (
        "finalseatavailabilityandfeestructure"
        in title
    )

    assert "14072026" in title

    for page_no,page in enumerate(pdf.pages,1):

        matched_tables = []

        for table in page.find_tables():

            matrix = table.extract()

            if not matrix:
                continue

            header = [
                lexical(x)
                for x in matrix[0]
            ]

            if header == expected_header:

                matched_tables.append(matrix)

        assert len(matched_tables) == 1, (
            "Unexpected fee table layout",
            page_no,
            len(matched_tables)
        )

        matrix = matched_tables[0]

        count = 0

        for row_no,raw in enumerate(matrix[1:],2):

            cells = [clean(x) for x in raw]

            assert len(cells) == 9, (
                page_no,row_no,cells
            )

            if not any(cells):
                continue

            if lexical(cells[2]) == "total":

                assert published_totals is None

                published_totals = {
                    "total":number(cells[3]),
                    "GM":number(cells[4]),
                    "KKR":number(cells[5])
                }

                continue

            college_code = cells[0].upper()

            assert re.fullmatch(
                r"E\d{3}",college_code
            ), (page_no,row_no,cells)

            branch_match = re.fullmatch(
                r"([A-Z][A-Z0-9]{1,9})"
                r"\s*[-–]\s*(.+)",
                cells[2]
            )

            assert branch_match, (
                page_no,row_no,cells[2]
            )

            branch_code, branch = branch_match.groups()

            total,gm,kkr = [
                number(value,allow_dash=True)
                for value in cells[3:6]
            ]

            tuition = number(cells[6])

            other = number(
                cells[7],
                allow_dash=True
            )

            annual_fee = number(cells[8])

            assert total == gm+kkr, (
                "Seat arithmetic mismatch",
                page_no,row_no
            )

            assert annual_fee == tuition+other, (
                "Fee arithmetic mismatch",
                page_no,row_no
            )

            key = (college_code,branch_code)

            assert key not in programmes, (
                "Duplicate programme",key
            )

            programmes[key] = {
                "exam":"COMEDK",
                "year":2026,
                "college_code":college_code,
                "college":cells[1],
                "branch_code":branch_code,
                "branch":branch,
                "total_seats":total,
                "GM_seats":gm,
                "KKR_seats":kkr,
                "annual_tuition_inr":tuition,
                "annual_other_fee_inr":other,
                "listed_annual_fee_inr":annual_fee,
                "raw_other_fee":cells[7],
                "source_page":page_no,
                "source_row":row_no,
                "source_url":FEE_URL,
                "source_sha256":fee_source["sha256"],
                "published_on":"2026-07-14",
                "document_stage":
                    "FINAL_PRE_ROUND_1",
                "additional_charges_possible":True,
                "current_vacancies":None,
                "placement_median_salary":None,
                "placement_percentage":None,
                "production_approved":False
            }

            count += 1

        assert count > 0, page_no

        page_counts.append(count)

        print(
            "FEE_PDF_PAGE:",
            page_no,
            "| PROGRAMMES:",count,
            flush=True
        )

actual_totals = {
    "total":sum(
        x["total_seats"] for x in programmes.values()
    ),
    "GM":sum(
        x["GM_seats"] for x in programmes.values()
    ),
    "KKR":sum(
        x["KKR_seats"] for x in programmes.values()
    )
}

assert published_totals == EXPECTED_SEATS, (
    "Published totals changed",
    published_totals
)

assert actual_totals == published_totals, (
    "Seat reconciliation failed",
    actual_totals,
    published_totals
)

anchor = programmes[("E001","CS")]

assert anchor["total_seats"] == 108

assert anchor["listed_annual_fee_inr"] == 322000

assert anchor["annual_tuition_inr"] == 302000

assert anchor["annual_other_fee_inr"] == 20000

print("FEE_PDF_PAGES:",len(page_counts))
print("FEE_PROGRAMMES:",len(programmes))
print("SEAT_AND_FEE_ARITHMETIC: PASS")
print("PUBLISHED_SEAT_TOTAL_RECONCILIATION: PASS")
print("KNOWN_PROGRAMME_ANCHOR: PASS")
print("TOTAL_COMEDK_SEATS:",actual_totals["total"])


# ======================================
# 4. Connect exact 2026 cutoff identities
# ======================================

extraction = ROOT / (
    "admission-2026-extraction-v1-"
    "20261126-192223-753088"
)

matched = []
unmatched = []

for path in sorted(
    extraction.glob("COMEDK-2026-R*.csv")
):

    with path.open(
        encoding="utf-8-sig",
        newline=""
    ) as handle:

        for row in csv.DictReader(handle):

            assert row["exam"] == "COMEDK"
            assert row["year"] == "2026"

            key = (
                row["college_code"],
                row["branch_code"]
            )

            fee = programmes.get(key)

            if fee is None:

                reason = "NO_FEE_PROGRAMME"

            elif (
                lexical(row["college"])
                != lexical(fee["college"])
            ):

                reason = "COLLEGE_NAME_DIFFERENCE"

            elif (
                lexical(row["branch"])
                != lexical(fee["branch"])
            ):

                reason = "BRANCH_NAME_DIFFERENCE"

            else:

                matched.append({
                    "exam":"COMEDK",
                    "year":2026,
                    "round":row["round"],
                    "college_code":key[0],
                    "branch_code":key[1],
                    "category":row["category"],
                    "closing_rank":row["closing_rank"],
                    "cutoff_source_sha256":
                        row["source_sha256"],
                    "fee_source_sha256":
                        fee["source_sha256"],
                    "fee_source_page":
                        fee["source_page"],
                    "listed_annual_fee_inr":
                        fee["listed_annual_fee_inr"],
                    "match_type":
                        "EXACT_SAME_YEAR_IDENTITY",
                    "production_approved":False
                })

                continue

            unmatched.append({
                "exam":"COMEDK",
                "year":2026,
                "round":row["round"],
                "college_code":key[0],
                "branch_code":key[1],
                "college":row["college"],
                "branch":row["branch"],
                "category":row["category"],
                "reason":reason
            })

assert len(matched)+len(unmatched) == 2287

assert matched

print("COMEDK_CUTOFF_ROWS:",2287)
print("EXACT_FEE_MATCHES:",len(matched))
print("UNRESOLVED_FEE_MATCHES:",len(unmatched))

print(
    "UNRESOLVED_MATCH_REASONS:",
    json.dumps(
        Counter(
            x["reason"] for x in unmatched
        ),
        sort_keys=True
    )
)


# ======================================
# 5. Reuse existing KEA seat evidence
# ======================================

kea_root = ROOT / (
    "kcet-seat-crosswalk-v1-"
    "20261126-190854-736783"
)

kea_matrix = json.loads(
    (kea_root/"seat-matrix-records.json")
    .read_text(encoding="utf-8-sig")
)

kea_audit = json.loads(
    (kea_root/"seat-matrix-audit.json")
    .read_text(encoding="utf-8-sig")
)

general = next(
    row for row in kea_audit
    if row["quota"] == "GENERAL"
)

assert general["status"] == "PASS"

assert general["expected_seats"] == 63824

pdf_hash = sha(
    (kea_root/"KEA-2025-GENERAL.pdf")
    .read_bytes()
)

assert pdf_hash == general["sha256"]

kea_seats = []

seen = set()

for row in kea_matrix:

    if row["quota"] != "GENERAL":
        continue

    assert row["source_sha256"] == pdf_hash

    key = (
        row["college_code"],
        row["course_code"]
    )

    assert key not in seen

    seen.add(key)

    kea_seats.append({
        "exam":"KCET",
        "year":2025,
        "quota":"GENERAL",
        "college_code":key[0],
        "college":row["college_name"],
        "source_course_code":key[1],
        "historical_seats":row["seats"],
        "source_page":row["page"],
        "source_url":general["source_url"],
        "source_sha256":pdf_hash,
        "annual_fee_inr":None,
        "placement_median_salary":None,
        "placement_percentage":None,
        "cutoff_identity_approved":False,
        "production_approved":False
    })

assert len(kea_seats) == 1580

assert sum(
    row["historical_seats"]
    for row in kea_seats
) == 63824

print("KEA_HISTORICAL_PROGRAMMES:",len(kea_seats))
print("KEA_GENERAL_HISTORICAL_SEATS:",63824)
print("KEA_GENERAL_MATRIX_REUSE: PASS")
print("KEA_HK_MATRIX: EXCLUDED_PENDING_RECONCILIATION")


# ======================================
# 6. Preserve the evidence catalogue
# ======================================

catalogue = {
    "version":"college-intelligence-v1",
    "created_at":datetime.now(
        timezone.utc
    ).isoformat(),
    "comedk_directory":list(directory.values()),
    "comedk_2026_programmes":
        list(programmes.values()),
    "comedk_2026_cutoff_fee_matches":matched,
    "kcet_2025_general_seat_evidence":kea_seats,
    "placement_data_status":
        "NOT_YET_ACQUIRED",
    "current_vacancy_data_status":
        "NOT_YET_ACQUIRED",
    "production_approved":False
}

catalogue_file = save_json(
    "college-evidence-catalogue.json",
    catalogue
)

save_json(
    "unresolved-cutoff-fee-matches.json",
    unmatched
)

save_json(
    "source-manifest.json",
    MANIFEST
)

summary = {
    "college_intelligence_v1":"PASS",
    "directory_colleges":len(directory),
    "comedk_fee_pdf_pages":len(page_counts),
    "comedk_fee_programmes":len(programmes),
    "comedk_total_seats":actual_totals["total"],
    "comedk_GM_seats":actual_totals["GM"],
    "comedk_KKR_seats":actual_totals["KKR"],
    "comedk_exact_cutoff_fee_matches":len(matched),
    "comedk_unresolved_cutoff_fee_matches":
        len(unmatched),
    "kcet_historical_programmes":len(kea_seats),
    "kcet_general_historical_seats":63824,
    "catalogue_sha256":sha(
        catalogue_file.read_bytes()
    ),
    "campus_boundary_verification":"PENDING",
    "independent_fee_cell_verification":"PENDING",
    "kcet_fee_acquisition":"PENDING",
    "placement_data_acquisition":"PENDING",
    "production_approved":False,
    "database_writes":0,
    "new_dashboards":0
}

save_json("summary.json",summary)

print("CATALOGUE_SHA256:",summary["catalogue_sha256"])

print("PLACEMENT_DATA_NOT_FABRICATED: PASS")
print("CURRENT_VACANCIES_NOT_INFERRED: PASS")
print("DATABASE_WRITES: NONE")
print("NEW_DASHBOARDS: NONE")
print("COLLEGE_INTELLIGENCE_V1: PASS")
