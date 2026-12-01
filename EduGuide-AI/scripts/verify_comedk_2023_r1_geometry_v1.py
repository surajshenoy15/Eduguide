import csv
import hashlib
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

root = Path(sys.argv[1])
verification = root / "data/verification"

pdf_path = verification / "official-snapshots/comedk-2023-round1-official-20230718.pdf"
csv_path = root / "data/historical/COMEDK_2023_Round1.csv"
records_path = verification / "comedk-2023-r1-pdf-numeric-records-20261123-183936-334974.csv"
audit_path = verification / "comedk-2023-r1-numeric-audit-20261123-183936-334974.json"

expected_pdf = "efd83e6b15494a76f608c74441b5b922f823fc11010e89729c08f4924321ebb5"
expected_csv = "64c03fd6dd861e2581e9f6dda5f2957ea4f64a6d73aa3468992442e7fbf2250f"

headers = [
    "AD|AE|AG|AI|AL|AM|AS|AU|AVE|BM",
    "BP|BT|CA|CB|CBD|CD|CE|CG|CH|CI",
    "CIT|CM|CNW|COS|CSB|CS|CSD|CSI|CSS|CST|CV",
    "CY|DS|EC|ECS|EE|EIE|EI|ET|IC|IM",
    "INT|IS|IST|MD|ME|MR|MT|PTE|RA|RI|UO",
    "VD|VLS",
]

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def load_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))

if sha(pdf_path) != expected_pdf:
    raise RuntimeError("Official PDF checksum mismatch.")

if sha(csv_path) != expected_csv:
    raise RuntimeError("Historical CSV checksum mismatch.")

audit = json.loads(audit_path.read_text(encoding="utf-8"))

if (
    audit["numeric_reconciliation"] != "PASS"
    or audit["matched_records"] != 1129
    or audit["missing_from_pdf"] != 0
    or audit["extra_pdf_records"] != 0
):
    raise RuntimeError("V2 numeric audit not fully reconciled.")

source = load_csv(csv_path)
extracted = load_csv(records_path)

if len(source) != 1129 or len(extracted) != 1129:
    raise RuntimeError("Unexpected record count.")

def key(row):
    return (
        row["college_code"].strip().upper(),
        row["category"].strip().upper(),
        int(row["closing_rank"])
    )

source_index = {}

for row in source:
    k = key(row)
    if k in source_index:
        raise RuntimeError("Duplicate CSV numeric key.")
    source_index[k] = row

groups = defaultdict(list)
seen = set()
category_count = Counter()

for record in extracted:
    k = key(record)

    if k not in source_index:
        raise RuntimeError("Extracted PDF key absent from CSV.")

    if k in seen:
        raise RuntimeError("Duplicate PDF numeric key.")

    seen.add(k)
    page = int(record["pdf_page"])

    if not 1 <= page <= 78:
        raise RuntimeError("Unexpected PDF page.")

    group = (page - 1) // 13

    if record["course_headers"] != headers[group]:
        raise RuntimeError(
            "Unexpected course headers on page " + str(page)
        )

    source_row = source_index[k]

    groups[group].append({
        "page": page,
        "right_edge": float(record["rank_x1"]),
        "internal_code": source_row["branch_code"].strip(),
        "branch": source_row["branch"].strip(),
        "category": k[1],
    })

    category_count[k[1]] += 1

if len(seen) != 1129 or category_count != Counter({"GM": 819, "KKR": 310}):
    raise RuntimeError("PDF-to-CSV numeric key comparison failed.")

print("\n========== BRANCH GEOMETRY DIAGNOSTIC ==========", flush=True)

diagnostics = []
flags = []

for group in range(6):
    items = sorted(groups[group], key=lambda r: r["right_edge"])
    clusters = []

    for item in items:
        x = item["right_edge"]

        if not clusters or x - clusters[-1][-1]["right_edge"] > 2.0:
            clusters.append([])

        clusters[-1].append(item)

    codes = headers[group].split("|")

    print("\nGROUP:", group + 1)
    print("PDF_PAGES:", group * 13 + 1, "-", (group + 1) * 13)
    print("OFFICIAL_HEADERS:", "|".join(codes))
    print("HEADER_COUNT:", len(codes))
    print("OBSERVED_RANK_CLUSTERS:", len(clusters))

    code_positions = defaultdict(set)

    if len(clusters) != len(codes):
        flags.append({
            "group": group + 1,
            "reason": "CLUSTER_COUNT_DIFFERS_FROM_HEADER_COUNT"
        })

    for n, cluster in enumerate(clusters, 1):
        distribution = Counter(
            row["internal_code"] for row in cluster
        )

        x_min = min(r["right_edge"] for r in cluster)
        x_max = max(r["right_edge"] for r in cluster)

        for internal_code in distribution:
            code_positions[internal_code].add(n)

        mixed = len(distribution) > 1

        if mixed:
            flags.append({
                "group": group + 1,
                "cluster": n,
                "reason": "MULTIPLE_INTERNAL_BRANCH_CODES"
            })

        descriptor = "|".join(
            "{}:{}".format(code, count)
            for code, count in distribution.most_common()
        )

        print(
            "CLUSTER={:02d} RIGHT_EDGE={:.2f}-{:.2f} "
            "RECORDS={} INTERNAL_CODES={}".format(
                n, x_min, x_max, len(cluster), descriptor
            )
        )

        diagnostics.append({
            "layout_group": group + 1,
            "page_start": group * 13 + 1,
            "page_end": (group + 1) * 13,
            "cluster": n,
            "rank_right_edge_min": round(x_min, 2),
            "rank_right_edge_max": round(x_max, 2),
            "record_count": len(cluster),
            "internal_branch_distribution": descriptor,
            "multiple_internal_codes": mixed,
            "official_headers": "|".join(codes),
            "official_code_assignment": "NOT_YET_VERIFIED"
        })

    for code, positions in sorted(code_positions.items()):
        if len(positions) > 1:
            flags.append({
                "group": group + 1,
                "internal_code": code,
                "clusters": sorted(positions),
                "reason": "INTERNAL_CODE_SPANS_MULTIPLE_CLUSTERS"
            })

stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")

report_path = verification / (
    "comedk-2023-r1-column-geometry-" + stamp + ".json"
)

report = {
    "dataset": "COMEDK_2023_Round1.csv",
    "source_pdf_sha256": expected_pdf,
    "historical_csv_sha256": expected_csv,
    "numeric_matches": len(seen),
    "gm_matches": category_count["GM"],
    "kkr_matches": category_count["KKR"],
    "course_header_groups": headers,
    "clusters": diagnostics,
    "flags": flags,
    "column_assignment": "NOT_YET_VERIFIED",
    "database_validation": "NOT_YET_PERFORMED",
    "final_verdict": "NEEDS_REVIEW",
    "publication_authorized": False,
    "created_at_utc": datetime.now(timezone.utc).isoformat()
}

with report_path.open("x", encoding="utf-8") as f:
    json.dump(report, f, indent=2)

print("\n========== SUMMARY ==========")
print("NUMERIC_MATCHES:", len(seen))
print("GM:", category_count["GM"])
print("KKR:", category_count["KKR"])
print("GEOMETRY_FLAGS:", len(flags))

for flag in flags[:30]:
    print("FLAG:", flag)

print("REPORT:", report_path)
print("OFFICIAL_COLUMN_ASSIGNMENT: PENDING")
print("FINAL_VERDICT: NEEDS_REVIEW")
print("DATABASE_WRITES: NONE")
print("HISTORICAL_CSV_CHANGES: NONE")
print("PUBLICATION: NONE")
