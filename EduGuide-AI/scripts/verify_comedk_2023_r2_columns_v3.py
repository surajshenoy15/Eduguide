import csv
import hashlib
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import pdfplumber

root = Path(sys.argv[1])
csv_path = root / "data/historical/COMEDK_2023_Round2.csv"
out_dir = root / "data/verification"

pdf_name = (
    "Round2 Phase2 Cut-Off Ranks After Engineering "
    "Allotment Notified on 09.08.2023.pdf"
)
expected_sha = (
    "ec419027b97926a7d37b21b68189b6bb1c9a2abf46b720107df2a8a3a99e2126"
)

pdfs = [
    p for p in (root / "data/pdfs").rglob("*.pdf")
    if p.name.casefold() == pdf_name.casefold()
]

if len(pdfs) != 1:
    raise RuntimeError("Expected one official Phase 2 PDF.")

pdf = pdfs[0]
sha = hashlib.sha256(pdf.read_bytes()).hexdigest()

if sha != expected_sha:
    raise RuntimeError("Official PDF SHA256 mismatch.")

with csv_path.open(encoding="utf-8-sig", newline="") as f:
    csv_rows = list(csv.DictReader(f))

if len(csv_rows) != 583:
    raise RuntimeError("Unexpected CSV record count.")

def normalize(s):
    s = unicodedata.normalize("NFKC", str(s))
    return re.sub(r"[^a-z0-9]", "", s.casefold())

def save_csv(path, fields, records):
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(records)

header_re = re.compile(r"^([A-Z]{2,4})[-–]")
college_re = re.compile(r"E\d{3}")
rank_re = re.compile(r"\d{2,7}")

groups = {}
observations = []

print("\n========== OFFICIAL PDF EXTRACTION ==========", flush=True)
print("PDF_SHA256:", sha)

with pdfplumber.open(pdf) as doc:
    if len(doc.pages) != 42:
        raise RuntimeError("Unexpected PDF page count.")

    for page_no, page in enumerate(doc.pages, 1):
        words = page.extract_words()
        anchors = [
            w for w in words
            if college_re.fullmatch(w["text"])
        ]

        if not anchors:
            raise RuntimeError(
                "No college anchors on page " + str(page_no)
            )

        first_y = min(w["top"] for w in anchors)
        headers = []

        for w in words:
            if w["top"] >= first_y:
                continue

            m = header_re.match(w["text"])

            if m:
                headers.append((m.group(1), float(w["x0"])))

        headers.sort(key=lambda x: x[1])
        codes = tuple(h[0] for h in headers)

        if not codes or len(set(codes)) != len(codes):
            raise RuntimeError(
                "Invalid headings on page " + str(page_no)
            )

        if codes not in groups:
            groups[codes] = {
                "pages": [],
                "header_x": defaultdict(list),
                "observations": []
            }

        group = groups[codes]
        group["pages"].append(page_no)

        for code, x in headers:
            group["header_x"][code].append(x)

        min_x = min(x for _, x in headers) - 8

        for anchor in anchors:
            y = float(anchor["top"])

            same_line = [
                w for w in words
                if abs(float(w["top"]) - y) <= 4
            ]

            gm_present = any(
                w["text"].upper() == "GM"
                and 185 <= (
                    float(w["x0"]) - float(anchor["x0"])
                ) <= 220
                for w in same_line
            )

            if not gm_present:
                raise RuntimeError(
                    "GM label missing for {} on page {}".format(
                        anchor["text"], page_no
                    )
                )

            for w in same_line:
                if not rank_re.fullmatch(w["text"]):
                    continue
                if float(w["x0"]) < min_x:
                    continue

                record = {
                    "page": page_no,
                    "college": anchor["text"].upper(),
                    "category": "GM",
                    "rank": int(w["text"]),
                    "left": float(w["x0"]),
                    "right": float(w["x1"]),
                    "group": codes,
                    "pdf_course_code": "",
                    "geometry_status": "UNRESOLVED"
                }

                observations.append(record)
                group["observations"].append(record)

print("PDF_RANK_RECORDS:", len(observations))
print("HEADER_LAYOUT_GROUPS:", len(groups))

def cluster_edges(records, tolerance=2.5):
    clusters = []

    for record in sorted(records, key=lambda r: r["right"]):
        edge = record["right"]

        if (
            clusters
            and abs(edge - clusters[-1]["center"]) <= tolerance
        ):
            cluster = clusters[-1]
            cluster["records"].append(record)
            cluster["center"] = sum(
                r["right"] for r in cluster["records"]
            ) / len(cluster["records"])
        else:
            clusters.append({
                "center": edge,
                "records": [record]
            })

    return clusters

print("\n========== RIGHT-EDGE COLUMN CLUSTERS ==========")

columns_report = []

for codes, group in sorted(
    groups.items(),
    key=lambda item: min(item[1]["pages"])
):
    clusters = cluster_edges(group["observations"])
    first_page = min(group["pages"])

    print("\nPAGES:", group["pages"])
    print("HEADERS:", list(codes))
    print("HEADER_COUNT:", len(codes))
    print("NUMERIC_EDGE_CLUSTERS:", len(clusters))

    count_matches = len(clusters) == len(codes)

    header_stable = all(
        max(group["header_x"][code])
        - min(group["header_x"][code]) <= 3
        for code in codes
    )

    geometry_plausible = count_matches and header_stable

    if geometry_plausible:
        for index, cluster in enumerate(clusters):
            code = codes[index]
            header_x = sum(group["header_x"][code]) / len(
                group["header_x"][code]
            )
            delta = cluster["center"] - header_x

            if not 0 < delta < 115:
                geometry_plausible = False
                break

    print(
        "LAYOUT:",
        "ORDERED_COLUMNS_SUPPORTED"
        if geometry_plausible
        else "REQUIRES_MANUAL_REVIEW"
    )

    for index, cluster in enumerate(clusters):
        assigned = (
            codes[index]
            if geometry_plausible else ""
        )

        for record in cluster["records"]:
            if assigned:
                record["pdf_course_code"] = assigned
                record["geometry_status"] = "EDGE_COLUMN_ASSIGNED"

        print(
            " EDGE_X1={:.2f} COUNT={} COURSE={}".format(
                cluster["center"],
                len(cluster["records"]),
                assigned or "UNRESOLVED"
            )
        )

        columns_report.append({
            "first_page": first_page,
            "pages": ",".join(map(str, group["pages"])),
            "rank_edge_x1": round(cluster["center"], 3),
            "rank_count": len(cluster["records"]),
            "pdf_course_code": assigned,
            "status": (
                "EDGE_COLUMN_ASSIGNED"
                if geometry_plausible
                else "REQUIRES_MANUAL_REVIEW"
            )
        })

print("\n========== COMPARE ALL 583 CSV RECORDS ==========")

pdf_index = defaultdict(list)

for record in observations:
    key = (
        record["college"],
        record["category"],
        record["rank"]
    )
    pdf_index[key].append(record)

audit = []
code_to_branches = defaultdict(set)
branch_to_codes = defaultdict(set)
code_samples = defaultdict(list)

for line_no, row in enumerate(csv_rows, 2):
    if (
        row["exam"] != "COMEDK"
        or row["year"] != "2023"
        or row["round"] != "Round 2"
        or row["category"].strip().upper() != "GM"
    ):
        raise RuntimeError("Unexpected CSV metadata.")

    key = (
        row["college_code"].strip().upper(),
        "GM",
        int(row["closing_rank"])
    )

    matches = pdf_index.get(key, [])

    if not matches:
        status = "RANK_NOT_FOUND"
        match = None
    elif len(matches) > 1:
        status = "DUPLICATE_PDF_RANK"
        match = matches[0]
    else:
        match = matches[0]
        status = match["geometry_status"]

    code = match["pdf_course_code"] if match else ""

    audit.append({
        "csv_line": line_no,
        "college_code": key[0],
        "rank": key[2],
        "csv_branch": row["branch"],
        "pdf_page": match["page"] if match else "",
        "rank_x0": round(match["left"], 2) if match else "",
        "rank_x1": round(match["right"], 2) if match else "",
        "pdf_course_code": code,
        "status": status
    })

    if code:
        branch = normalize(row["branch"])
        code_to_branches[code].add(branch)
        branch_to_codes[branch].add(code)
        code_samples[code].append(row["branch"])

counts = Counter(r["status"] for r in audit)

for status, count in sorted(counts.items()):
    print(status + ":", count)

print("\n========== CROSSWALK CONFLICTS ==========")

code_conflicts = {
    code: names for code, names in code_to_branches.items()
    if len(names) > 1
}

branch_conflicts = {
    branch: codes for branch, codes in branch_to_codes.items()
    if len(codes) > 1
}

print("COURSE_CODE_CONFLICTS:", len(code_conflicts))
print("BRANCH_TO_CODE_CONFLICTS:", len(branch_conflicts))

for code in sorted(code_conflicts):
    print(
        "CONFLICT:", code,
        sorted(set(code_samples[code]))
    )

print("\n========== PRIOR PROBLEM RECORDS ==========")

examples = {
    ("E068", 72992),
    ("E173", 64020),
    ("E077", 4235),
    ("E125", 23541),
    ("E019", 5980),
    ("E077", 22633),
}

for row in audit:
    if (row["college_code"], row["rank"]) in examples:
        print(
            row["college_code"],
            row["rank"],
            "PDF_CODE=", row["pdf_course_code"],
            "CSV_BRANCH=", row["csv_branch"],
            "STATUS=", row["status"]
        )

print("\n========== WRITE NEW DIAGNOSTIC REPORTS ==========")

out_dir.mkdir(parents=True, exist_ok=True)
stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")

audit_path = out_dir / (
    "comedk-2023-r2-right-edge-audit-" + stamp + ".csv"
)
columns_path = out_dir / (
    "comedk-2023-r2-right-edge-columns-" + stamp + ".csv"
)

save_csv(
    audit_path,
    [
        "csv_line", "college_code", "rank", "csv_branch",
        "pdf_page", "rank_x0", "rank_x1",
        "pdf_course_code", "status"
    ],
    audit
)

save_csv(
    columns_path,
    [
        "first_page", "pages", "rank_edge_x1",
        "rank_count", "pdf_course_code", "status"
    ],
    columns_report
)

print("AUDIT_REPORT:", audit_path)
print("COLUMN_REPORT:", columns_path)

print("\n========== FINAL ASSESSMENT ==========")
print("NUMERIC_RECORDS:", len(observations))
print("CSV_RECORDS:", len(csv_rows))
print("BRANCH_NAME_VERIFICATION: PENDING_OFFICIAL_HEADING_REVIEW")
print("FINAL_VERDICT: NEEDS_REVIEW")
print("DATABASE_WRITES: NONE")
print("SOURCE_CSV_MODIFICATIONS: NONE")
