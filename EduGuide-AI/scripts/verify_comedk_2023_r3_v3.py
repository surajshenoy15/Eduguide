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
csv_path = root / "data/historical/COMEDK_2023_Round3.csv"
pdf_path = root / "data/pdfs/comedk/COMEDK ROUND 3 2023 OFFICIAL.pdf"
out_dir = root / "data/verification"

expected_sha = "c4f04a6b6dc9b7f5fe54fdcd5bdde35a43d1777d3d9387b787ce73636f421bdd"

def norm(value):
    value = unicodedata.normalize("NFKC", str(value))
    value = value.casefold().replace("&", "and")
    return re.sub(r"[^a-z0-9]", "", value)

# Explicit, reviewable source-name equivalence.
aliases = {
    norm("Computer Science (AI & Machine Learning)"):
    norm("Computer Science & Engineering (Artificial Intelligence & Machine Learning)")
}

def branch_key(value):
    key = norm(value)
    return aliases.get(key, key)

def save(path, records, fields):
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(records)

print("\n========== SOURCE INTEGRITY ==========")

if not csv_path.is_file() or not pdf_path.is_file():
    raise RuntimeError("Required source file missing.")

sha = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
print("PDF_SHA256:", sha)

if sha != expected_sha:
    raise RuntimeError("Official PDF checksum mismatch.")

with csv_path.open(encoding="utf-8-sig", newline="") as f:
    reader = csv.DictReader(f)
    required = {
        "exam", "year", "round", "college_code",
        "branch", "category", "closing_rank"
    }
    if not required.issubset(set(reader.fieldnames or [])):
        raise RuntimeError("Unexpected CSV schema.")
    csv_rows = list(reader)

if any(
    r["exam"] != "COMEDK" or
    r["year"] != "2023" or
    r["round"] != "Round 3"
    for r in csv_rows
):
    raise RuntimeError("Unexpected exam/year/round.")

print("CSV_ROWS:", len(csv_rows))
print("CSV_CATEGORIES:", dict(Counter(
    r["category"].strip().upper() for r in csv_rows
)))

# Normal one-line PDF record.
normal_re = re.compile(
    r"^(E\d{3})\s+(.+?)\s+"
    r"([A-Z]{2,4})\s*[-–]\s*(.+?)\s+"
    r"(\d{1,7})\s*$"
)

# Known wrapped course descriptions.
prefix_re = re.compile(
    r"^(CI|IC|EIE)\s*[-–]\s*(.+)$"
)

wrapped_re = re.compile(
    r"^(E\d{3})\s+(.+?)\s+"
    r"(Machine Learning\)|Including Block Chain Technology\)|Technology\))"
    r"\s+(\d{1,7})\s*$",
    re.IGNORECASE
)

expected_suffix = {
    "CI": "Machine Learning)",
    "IC": "Including Block Chain Technology)",
    "EIE": "Technology)"
}

pdf_rows = []
parse_errors = []
orphan_prefixes = []
anchored = 0
wrapped_count = 0

def add_record(page, line_no, code, college, course_code,
               branch, rank, extraction):
    pdf_rows.append({
        "id": len(pdf_rows),
        "page": page,
        "line": line_no,
        "college_code": code,
        "college": college,
        "course_code": course_code,
        "branch": branch,
        "rank": int(rank),
        "extraction": extraction
    })

print("\n========== PARSING COMPLETE OFFICIAL PDF ==========")

with pdfplumber.open(pdf_path) as pdf:
    print("PDF_PAGES:", len(pdf.pages))

    title = pdf.pages[0].extract_text() or ""

    if not (
        re.search(r"Round\s*3", title, re.I)
        and "2023" in title
    ):
        raise RuntimeError("PDF round/year header mismatch.")

    for page_no, page in enumerate(pdf.pages, 1):
        lines = (page.extract_text() or "").splitlines()
        pending = None

        for line_no, original in enumerate(lines, 1):
            line = original.strip()

            if not line:
                continue

            if pending is not None:
                match = wrapped_re.match(line)

                valid = (
                    match is not None
                    and match.group(3).casefold()
                    == expected_suffix[pending["code"]].casefold()
                )

                if valid:
                    anchored += 1
                    wrapped_count += 1

                    add_record(
                        page_no,
                        line_no,
                        match.group(1),
                        match.group(2),
                        pending["code"],
                        pending["branch"] + " " + match.group(3),
                        match.group(4),
                        "WRAPPED"
                    )

                    pending = None
                    continue

                orphan_prefixes.append(pending)
                pending = None

            prefix = prefix_re.match(line)

            if prefix:
                pending = {
                    "page": page_no,
                    "line": line_no,
                    "code": prefix.group(1),
                    "branch": prefix.group(2),
                    "text": line
                }
                continue

            if not re.match(r"^E\d{3}\s", line):
                continue

            anchored += 1
            match = normal_re.match(line)

            if not match:
                parse_errors.append({
                    "page": page_no,
                    "line": line_no,
                    "text": line
                })
                continue

            code, college, course_code, branch, rank = match.groups()

            add_record(
                page_no, line_no, code, college,
                course_code, branch, rank, "NORMAL"
            )

        if pending is not None:
            orphan_prefixes.append(pending)

print("PDF_ANCHORED_RECORDS:", anchored)
print("PDF_PARSED_RECORDS:", len(pdf_rows))
print("WRAPPED_RECORDS_RECOVERED:", wrapped_count)
print("PDF_PARSE_ERRORS:", len(parse_errors))
print("ORPHAN_PREFIXES:", len(orphan_prefixes))

print("\n========== BIDIRECTIONAL COMPARISON ==========")

pdf_index = defaultdict(list)

for r in pdf_rows:
    key = (r["college_code"].upper(), branch_key(r["branch"]))
    pdf_index[key].append(r)

csv_key_counts = Counter(
    (r["college_code"].strip().upper(), branch_key(r["branch"]))
    for r in csv_rows
)

pdf_key_counts = Counter(
    (r["college_code"].upper(), branch_key(r["branch"]))
    for r in pdf_rows
)

csv_duplicates = sum(
    n - 1 for n in csv_key_counts.values() if n > 1
)
pdf_duplicates = sum(
    n - 1 for n in pdf_key_counts.values() if n > 1
)

results = []
matched_pdf_ids = set()

for csv_line, row in enumerate(csv_rows, 2):
    code = row["college_code"].strip().upper()
    key = (code, branch_key(row["branch"]))
    candidates = pdf_index.get(key, [])

    try:
        rank = int(row["closing_rank"].strip())
    except (ValueError, TypeError):
        rank = None

    matched = None

    if csv_key_counts[key] > 1:
        status = "DUPLICATE_CSV_KEY"
    elif rank is None:
        status = "INVALID_CSV_RANK"
    elif len(candidates) == 0:
        status = "PDF_BRANCH_NOT_FOUND"
    elif len(candidates) > 1:
        status = "AMBIGUOUS_PDF_KEY"
    elif candidates[0]["rank"] != rank:
        status = "RANK_MISMATCH"
    else:
        matched = candidates[0]

        if norm(row["branch"]) == norm(matched["branch"]):
            status = "EXACT_BRANCH_AND_RANK_MATCH"
        else:
            status = "CURATED_ALIAS_AND_RANK_MATCH"

        matched_pdf_ids.add(matched["id"])

    results.append({
        "csv_line": csv_line,
        "college_code": code,
        "csv_branch": row["branch"],
        "category": row["category"],
        "csv_rank": row["closing_rank"],
        "pdf_branch": (
            candidates[0]["branch"] if len(candidates) == 1 else ""
        ),
        "pdf_ranks": "|".join(
            str(r["rank"]) for r in candidates
        ),
        "pdf_pages": "|".join(
            str(r["page"]) for r in candidates
        ),
        "status": status,
        "category_scope": "NOT_INDEPENDENTLY_CONFIRMED",
        "pdf_sha256": sha
    })

source_unmatched = [
    r for r in pdf_rows if r["id"] not in matched_pdf_ids
]

counts = Counter(r["status"] for r in results)

for status, count in sorted(counts.items()):
    print(status + ":", count)

print("CSV_DUPLICATE_KEYS:", csv_duplicates)
print("PDF_DUPLICATE_KEYS:", pdf_duplicates)
print("UNMATCHED_PDF_RECORDS:", len(source_unmatched))

print("\n========== UNRESOLVED CSV RECORDS ==========")

matched_statuses = {
    "EXACT_BRANCH_AND_RANK_MATCH",
    "CURATED_ALIAS_AND_RANK_MATCH"
}

unresolved = [
    r for r in results
    if r["status"] not in matched_statuses
]

for r in unresolved[:20]:
    print(
        r["status"],
        "LINE=", r["csv_line"],
        "CODE=", r["college_code"],
        "BRANCH=", r["csv_branch"],
        "CSV=", r["csv_rank"],
        "PDF=", r["pdf_ranks"]
    )

for r in (parse_errors + orphan_prefixes)[:10]:
    print("PARSER_ISSUE:", r)

print("\n========== SAVING REPORTS ==========")

out_dir.mkdir(parents=True, exist_ok=True)
stamp = datetime.now().strftime("%Y%m%d-%H%M%S")

audit = out_dir / f"comedk-2023-r3-v2-{stamp}.csv"
parser_report = out_dir / f"comedk-2023-r3-parser-v2-{stamp}.csv"
source_report = out_dir / f"comedk-2023-r3-source-unmatched-{stamp}.csv"

save(audit, results, [
    "csv_line", "college_code", "csv_branch", "category",
    "csv_rank", "pdf_branch", "pdf_ranks", "pdf_pages",
    "status", "category_scope", "pdf_sha256"
])

issues = parse_errors + orphan_prefixes
save(parser_report, issues, ["page", "line", "text"])

save(source_report, source_unmatched, [
    "id", "page", "line", "college_code", "college",
    "course_code", "branch", "rank", "extraction"
])

print("AUDIT:", audit)
print("PARSER_REPORT:", parser_report)
print("SOURCE_UNMATCHED_REPORT:", source_report)

complete = (
    len(pdf_rows) == len(csv_rows)
    and anchored == len(pdf_rows)
    and not issues
    and csv_duplicates == 0
    and pdf_duplicates == 0
    and not unresolved
    and not source_unmatched
)

print("\n========== FINAL ASSESSMENT ==========")

if complete:
    print("NUMERIC_AND_BRANCH_RECONCILIATION: COMPLETE")
    print("CATEGORY_PROVENANCE: STILL_REQUIRES_CONFIRMATION")
else:
    print("NUMERIC_AND_BRANCH_RECONCILIATION: INCOMPLETE")
    print("FINAL_VERDICT: NEEDS_REVIEW")

print("DATABASE_WRITES: NONE")
print("PUBLISHED_ROWS_ADDED: 0")
