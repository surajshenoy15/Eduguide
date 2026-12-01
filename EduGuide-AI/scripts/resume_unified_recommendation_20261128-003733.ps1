& {
    $ErrorActionPreference = "Stop"

    $root = "D:\suraj\engineering\Personal Projects\EduGuide-AI\EduGuide-AI"
    Set-Location -LiteralPath $root

    $stamp = Get-Date -Format "yyyyMMdd-HHmmss-ffffff"
    $verify = Join-Path $root "data\verification"

    $previous = Join-Path $verify `
        "college-intelligence-v1-20261128-003229-161829"

    $out = Join-Path $verify `
        "unified-recommendation-v1-$stamp"

    New-Item -ItemType Directory -Path $out | Out-Null

    $catalogue = Join-Path $previous `
        "college-evidence-catalogue.json"

    $feePdf = Join-Path $previous `
        "comedk-2026-final-seat-fee.pdf"

    $careerFixture = Join-Path $verify `
        "career-research-expansion-v4-20261128-002934-221751\expanded-career-run.json"

    $oldTest = Join-Path $root `
        "scripts\test_dynamic_forecast_v1_20261128-000327-330424.py"

    $baseImage = "eduguide-ai-career-notifications:20261128-001957-762685"

    foreach ($file in @(
        $catalogue, $feePdf, $careerFixture, $oldTest
    )) {

        if (-not (Test-Path -LiteralPath $file)) {
            throw "Required verified evidence missing: $file"
        }
    }

    $summary = Get-Content -LiteralPath (
        Join-Path $previous "summary.json"
    ) -Raw | ConvertFrom-Json

    if ($summary.college_intelligence_v1 -ne "PASS") {
        throw "Previous college intelligence milestone not confirmed."
    }

    $expectedHash = "742f5d7e7f98e5b6d41dbf80778499470da2e653853134398ee908f0cf02c5f5"

    $actualHash = (
        Get-FileHash -LiteralPath $catalogue -Algorithm SHA256
    ).Hash.ToLowerInvariant()

    if ($actualHash -ne $expectedHash) {
        throw "Evidence catalogue checksum mismatch."
    }

    function Invoke-VerifiedTest {

        param(
            [string[]]$Arguments,
            [string]$Log,
            [string]$Marker
        )

        $old = $ErrorActionPreference

        try {

            $ErrorActionPreference = "Continue"

            & docker @Arguments 2>&1 |
                ForEach-Object { $_.ToString() } |
                Tee-Object -FilePath $Log |
                Out-Host

            $exit = $LASTEXITCODE

        } finally {

            $ErrorActionPreference = $old
        }

        if ($exit -ne 0) {
            throw "Runtime test failed: $Log"
        }

        if (
            (Get-Content -LiteralPath $Log -Raw) -notmatch (
                "(?m)^" + [regex]::Escape($Marker) + "\s*$"
            )
        ) {
            throw "Required verification marker missing."
        }
    }

    # ==========================================
    # 1. Independently verify official fee cells
    # ==========================================

    $feeTest = Join-Path $root `
        "scripts\verify_college_fee_cells_$stamp.py"

    @'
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
'@ | Set-Content -LiteralPath $feeTest -Encoding UTF8

    Write-Host "`n========== INDEPENDENT FEE VERIFICATION ==========" -ForegroundColor Cyan

    $feeArgs = @(
        "run", "--rm",
        "--network", "none",
        "--mount", "type=bind,source=$previous,target=/evidence,readonly",
        "--mount", "type=bind,source=$feeTest,target=/tmp/verify_fee.py,readonly",
        "-e", "PYTHONPATH=/app",
        "-e", "ENVIRONMENT=demo",
        "-e", "DATABASE_URL=sqlite:///:memory:",
        "--entrypoint", "python",
        $baseImage,
        "/tmp/verify_fee.py"
    )

    Invoke-VerifiedTest `
        -Arguments $feeArgs `
        -Log (Join-Path $out "fee-verification.txt") `
        -Marker "INDEPENDENT_FEE_CELL_VERIFICATION: PASS"

    # ==========================================
    # 2. Integrate intelligence components
    # ==========================================

    $patch = Join-Path $root `
        "scripts\integrate_unified_recommendation_v1_$stamp.py"

    @'
import sys
import json
import hashlib
import shutil

from pathlib import Path

root = Path(sys.argv[1])
out = Path(sys.argv[2])
catalogue = Path(sys.argv[3])

changes = {}
originals = {}

expected_hash = (
    "742f5d7e7f98e5b6d41dbf80778499470da2e653853134398ee908f0cf02c5f5"
)

raw = catalogue.read_bytes()

assert hashlib.sha256(raw).hexdigest() == expected_hash


def read(name):

    originals[name] = (root/name).read_bytes()

    return originals[name].decode(
        "utf-8-sig"
    ).replace("\r\n","\n")


def replace(source, old, new):

    assert source.count(old) == 1, (
        "Source anchor mismatch",old
    )

    return source.replace(old,new)


base = "backend/app/features/predictions/"

module = base + "college_intelligence.py"

data_file = base + "college_evidence_v1.json"

assert not (root/module).exists()
assert not (root/data_file).exists()

changes[data_file] = raw

changes[module] = r'''
"""Experimental evidence enrichment for admission forecasts."""

import json
import hashlib
import unicodedata

from pathlib import Path
from functools import lru_cache
from datetime import datetime, timezone

from app.core.config import get_settings

from app.features.career.branch_discovery import PATHWAYS

from app.features.career.notifications import prepare_updates

CATALOGUE_HASH = (
    "742f5d7e7f98e5b6d41dbf80778499470da2e653853134398ee908f0cf02c5f5"
)


def lexical(value):

    value = unicodedata.normalize(
        "NFKC",str(value or "")
    ).casefold()

    value = value.replace("&"," and ")

    return "".join(
        x for x in value if x.isalnum()
    )


@lru_cache(maxsize=1)
def catalogue_indexes():

    path = Path(__file__).with_name(
        "college_evidence_v1.json"
    )

    raw = path.read_bytes()

    if hashlib.sha256(raw).hexdigest() != CATALOGUE_HASH:
        raise RuntimeError("College evidence checksum mismatch")

    data = json.loads(raw)

    assert data["production_approved"] is False

    fees = {}

    for row in data["comedk_2026_programmes"]:

        assert row["year"] == 2026
        assert row["exam"] == "COMEDK"

        key = (
            row["college_code"].upper(),
            row["branch_code"].upper()
        )

        assert key not in fees

        fees[key] = row

    assert len(fees) == 1064

    directory = {
        row["college_code"].upper(): row
        for row in data["comedk_directory"]
    }

    assert len(directory) == 157

    return fees,directory


def college_evidence(item, exam, year):

    result = {
        "fee_evidence":None,
        "seat_evidence":None,
        "college_directory_evidence":None,
        "placement_median_salary":None,
        "placement_percentage":None,
        "current_vacancies":None,
        "fee_status":"NO_COMPARABLE_FEE_EVIDENCE"
    }

    observations = (
        item.get("historical_observations", [])
        + item.get("current_year_observations", [])
    )

    # Never attach a newer fee document to an
    # earlier historical evaluation.

    if (
        exam != "COMEDK"
        or year < 2026
        or not any(
            x["year"] == 2026 for x in observations
        )
    ):
        return result

    fees,directory = catalogue_indexes()

    code = str(
        item.get("college_code") or ""
    ).upper()

    branch = str(
        item.get("source_branch_code") or ""
    ).upper()

    college = directory.get(code)

    if (
        college
        and lexical(college["college"])
            == lexical(item["college"])
    ):

        result["college_directory_evidence"] = {
            "reported_region":college["reported_region"],
            "source_url":college["source_url"],
            "retrieved_at":college["retrieved_at"],
            "campus_boundary_verified":False
        }

    fee = fees.get((code,branch))

    if not fee:
        return result

    # Same-year exact identity only. No fuzzy
    # names or cross-examination matching.

    if (
        lexical(item["college"]) != lexical(fee["college"])
        or lexical(item["branch"]) != lexical(fee["branch"])
    ):
        return result

    result["fee_status"] = "PUBLISHED_2026_REFERENCE"

    result["fee_evidence"] = {
        "year":2026,
        "listed_annual_fee_inr":
            fee["listed_annual_fee_inr"],
        "annual_tuition_inr":
            fee["annual_tuition_inr"],
        "annual_other_fee_inr":
            fee["annual_other_fee_inr"],
        "published_on":fee["published_on"],
        "source_url":fee["source_url"],
        "source_sha256":fee["source_sha256"],
        "source_page":fee["source_page"],
        "independent_numeric_cell_verification":True,
        "additional_charges_possible":True,
        "future_fee_guaranteed":False
    }

    result["seat_evidence"] = {
        "year":2026,
        "total_seats":fee["total_seats"],
        "GM_seats":fee["GM_seats"],
        "KKR_seats":fee["KKR_seats"],
        "document_stage":fee["document_stage"],
        "source_url":fee["source_url"],
        "source_page":fee["source_page"],
        "current_vacancies":None
    }

    return result


def career_domains(item, selected):

    family = item.get("career_family")

    pathway = PATHWAYS.get(family,{})

    domains = set(
        pathway.get("interests",[])
    )

    # Explicit academic mapping, not a
    # statistical labour-market inference.

    domains.discard("Sustainability")

    if family in {"ELECTRICAL","MECHANICAL"}:
        domains.add("Renewable Energy")

    if family == "INFRASTRUCTURE":
        domains.add("Infrastructure")

    if selected:

        selected = set(selected)

        if "Sustainability" in selected:

            selected.update({
                "Renewable Energy",
                "Infrastructure"
            })

        domains.intersection_update(selected)

    return domains


def make_enricher(
    snapshot=None,
    annual_budget=None,
    clock=None
):

    if not get_settings().demo:
        raise ValueError("Experimental intelligence is disabled")

    if annual_budget is not None:

        if (
            type(annual_budget) is not int
            or not 1 <= annual_budget <= 10000000
        ):
            raise ValueError("Invalid annual budget in INR")

    clock = clock or datetime.now(timezone.utc)

    updates = []
    career_status = "NO_SNAPSHOT"

    if snapshot is not None:

        try:

            updates = prepare_updates(snapshot,clock)

            career_status = (
                "EVIDENCE_AVAILABLE"
                if updates else "NO_ELIGIBLE_EVIDENCE"
            )

        except (ValueError,KeyError,TypeError):

            career_status = "INVALID_OR_STALE_SNAPSHOT"

    def enrich(items, exam, year, interests):

        results = []

        unknown = 0
        exceeds = 0
        with_fees = 0

        for original in items:

            item = {
                **original,
                **college_evidence(original,exam,year)
            }

            fee = item["fee_evidence"]

            if fee is not None:
                with_fees += 1

            if annual_budget is not None:

                if fee is None:

                    unknown += 1
                    continue

                if (
                    fee["listed_annual_fee_inr"]
                    > annual_budget
                ):

                    exceeds += 1
                    continue

                item["budget_status"] = (
                    "WITHIN_HISTORICAL_LISTED_FEE"
                )

            else:

                item["budget_status"] = "NOT_FILTERED"

            domains = career_domains(
                item,interests
            )

            item["career_evidence"] = [
                {
                    "title":row["title"],
                    "provider":row["provider"],
                    "source_url":row["source_url"],
                    "source_date":row["source_date"],
                    "kind":row["kind"],
                    "domains":sorted(
                        domains.intersection(row["domains"])
                    ),
                    "verification":"SOURCE_METADATA_ONLY"
                }
                for row in updates
                if domains.intersection(row["domains"])
            ][:3]

            item["career_growth_forecast"] = None

            results.append(item)

        return results,{
            "college_intelligence_enabled":True,
            "catalogue_sha256":CATALOGUE_HASH,
            "programmes_with_fee_evidence":with_fees,
            "budget_filter_applied":annual_budget is not None,
            "annual_budget_inr":annual_budget,
            "budget_basis":"PUBLISHED_2026_LISTED_FEES_ONLY",
            "excluded_unknown_fee":unknown,
            "excluded_above_budget":exceeds,
            "career_evidence_status":career_status,
            "eligible_career_evidence":len(updates),
            "placement_data_available":False,
            "production_approved":False
        }

    return enrich


def current_enricher(annual_budget=None):

    from redis.exceptions import RedisError

    from app.features.career.pipeline import (
        redis_client,
        latest_snapshot
    )

    snapshot = None

    client = None

    try:

        client = redis_client()

        cached = latest_snapshot(client)

        if cached:
            snapshot = cached["snapshot"]

    except RedisError:

        pass

    finally:

        if client is not None:
            client.close()

    return make_enricher(
        snapshot=snapshot,
        annual_budget=annual_budget
    )
'''.encode("utf-8")


# ==========================================
# 3. Enrich existing engine before limiting
# ==========================================

name = base + "dynamic_forecast.py"

source = read(name)

source = replace(
    source,
    '    location="Any", rank=None, interests=None\n):',
    '    location="Any", rank=None, interests=None,\n'
    '    intelligence_enricher=None\n):'
)

source = replace(
    source,
    '    def fit_order(item):',
    '''    intelligence_info = {
        "college_intelligence_enabled": False,
        "budget_filter_applied": False
    }

    if intelligence_enricher is not None:

        items, intelligence_info = intelligence_enricher(
            items, exam, year, interests or []
        )

    def fit_order(item):'''
)

source = replace(
    source,
    '        "budget_filter_applied": False,',
    '        **intelligence_info,'
)

changes[name] = source.encode("utf-8")


# ==========================================
# 4. Extend existing admin forecast endpoint
# ==========================================

name = "backend/app/features/admissions/pdf_routes.py"

source = read(name)

source = replace(
    source,
    '    interests: str = "",\n'
    '    db: Session = Depends(get_db),',
    '    interests: str = "",\n'
    '    include_intelligence: bool = False,\n'
    '    annual_budget: int | None = None,\n'
    '    db: Session = Depends(get_db),'
)

source = replace(
    source,
    '        return dynamic_forecast_preview(\n'
    '            db, exam, year, round_no,',
    '''        enricher = None

        if annual_budget is not None and not include_intelligence:

            raise ValueError(
                "Enable college intelligence to filter by historical fees"
            )

        if include_intelligence:

            from app.features.predictions.college_intelligence import (
                current_enricher
            )

            enricher = current_enricher(annual_budget)

        return dynamic_forecast_preview(
            db, exam, year, round_no,'''
)

source = replace(
    source,
    '            interests=selected_interests\n        )',
    '            interests=selected_interests,\n'
    '            intelligence_enricher=enricher\n        )'
)

changes[name] = source.encode("utf-8")


# ==========================================
# 5. Backups and source validation
# ==========================================

for name, content in changes.items():

    if name.endswith(".py"):
        compile(content,name,"exec")

    if name in originals:

        assert (root/name).read_bytes() == originals[name]

        backup = out/"backups"/name

        backup.parent.mkdir(
            parents=True,exist_ok=True
        )

        shutil.copy2(root/name,backup)

written = []

try:

    for name,content in changes.items():

        target = root/name

        if name in originals:
            assert target.read_bytes() == originals[name]
        else:
            assert not target.exists()

        written.append(name)

        target.write_bytes(content)

except Exception:

    for name in written:

        if name in originals:
            (root/name).write_bytes(originals[name])
        else:
            (root/name).unlink(missing_ok=True)

    raise

manifest = {
    name:{
        "before":(
            hashlib.sha256(originals[name]).hexdigest()
            if name in originals else None
        ),
        "after":hashlib.sha256(
            (root/name).read_bytes()
        ).hexdigest()
    }
    for name in changes
}

(out/"source-change-manifest.json").write_text(
    json.dumps(manifest,indent=2),
    encoding="utf-8"
)

for name in changes:
    print("PATCHED:",name)

print("UNIFIED_RECOMMENDATION_SOURCE: PASS")
print("EXISTING_ADMIN_API_REUSED: YES")
print("NEW_DASHBOARDS: NONE")
'@ | Set-Content -LiteralPath $patch -Encoding UTF8

    Write-Host "`n========== UNIFIED INTELLIGENCE INTEGRATION ==========" -ForegroundColor Cyan

    if (Get-Command py -ErrorAction SilentlyContinue) {

        & py -3 $patch $root $out $catalogue

    } else {

        & python $patch $root $out $catalogue
    }

    if ($LASTEXITCODE -ne 0) {
        throw "Source integration stopped safely."
    }

    # ==========================================
    # 6. Test unified recommendations
    # ==========================================

    $test = Join-Path $root `
        "scripts\test_unified_recommendation_v1_$stamp.py"

    @'
import json
import gzip
import hashlib

from pathlib import Path
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from time import perf_counter

from sqlalchemy import create_engine, insert

from sqlalchemy.orm import sessionmaker

from app.core.database import Base

from app.core.config import get_settings

from app.core.models import (
    CandidateAdmissionSource,
    CandidateAdmissionRecord
)

from app.features.predictions.college_intelligence import (
    catalogue_indexes,
    college_evidence,
    make_enricher
)

from app.features.predictions.dynamic_forecast import preview

assert get_settings().demo

fees,directory = catalogue_indexes()

assert len(fees) == 1064
assert len(directory) == 157

fee = fees[("E001","CS")]

item = {
    "college_code":"E001",
    "college":fee["college"],
    "branch":fee["branch"],
    "source_branch_code":"CS",
    "career_family":"COMPUTING",
    "historical_observations":[
        {"year":2026}
    ],
    "current_year_observations":[]
}

evidence = college_evidence(
    item,"COMEDK",2027
)

assert evidence["fee_evidence"][
    "listed_annual_fee_inr"
] == 322000

assert evidence["seat_evidence"][
    "total_seats"
] == 108

assert evidence["current_vacancies"] is None
assert evidence["placement_percentage"] is None

# No future fee leakage.

assert college_evidence(
    item,"COMEDK",2025
)["fee_evidence"] is None

# No cross-examination fee matching.

assert college_evidence(
    item,"KCET",2027
)["fee_evidence"] is None

# No programme-name mismatch.

wrong = {
    **item,
    "branch":"Aerospace Engineering"
}

assert college_evidence(
    wrong,"COMEDK",2027
)["fee_evidence"] is None

print("EXACT_PROGRAMME_FEE_MATCHING: PASS")
print("FUTURE_FEE_LEAKAGE_PROTECTION: PASS")
print("CROSS_EXAMINATION_ISOLATION: PASS")

# Replay the actual V4 evidence at its
# original collection timestamp.

report = json.loads(
    Path("/tmp/career.json").read_text(
        encoding="utf-8"
    )
)

snapshot = report["snapshot"]

assert snapshot["unique_evidence"] == 348

clock = datetime.fromisoformat(
    snapshot["observed_at"]
)

enrich = make_enricher(
    snapshot=snapshot,
    annual_budget=350000,
    clock=clock
)

rows,info = enrich(
    [item,wrong],
    "COMEDK",
    2027,
    ["Artificial Intelligence"]
)

assert len(rows) == 1

assert info["excluded_unknown_fee"] == 1

assert rows[0]["career_evidence"]

assert all(
    x["domains"] == ["Artificial Intelligence"]
    for x in rows[0]["career_evidence"]
)

assert info["eligible_career_evidence"] == 127

assert rows[0]["fee_evidence"][
    "future_fee_guaranteed"
] is False

print("REAL_CAREER_EVIDENCE_MATCHING: PASS")
print("HISTORICAL_ANNUAL_BUDGET_FILTER: PASS")
print("UNKNOWN_FEE_EXCLUSION: PASS")

lower_budget = make_enricher(
    snapshot=snapshot,
    annual_budget=300000,
    clock=clock
)

rows,info = lower_budget(
    [item],"COMEDK",2027,[]
)

assert not rows
assert info["excluded_above_budget"] == 1

stale = make_enricher(
    snapshot=snapshot,
    clock=clock+timedelta(days=3)
)

rows,info = stale(
    [item],"COMEDK",2027,[]
)

assert rows
assert not rows[0]["career_evidence"]

assert info["career_evidence_status"] == (
    "INVALID_OR_STALE_SNAPSHOT"
)

print("STALE_CAREER_EVIDENCE_REJECTION: PASS")

# ==========================================
# Load actual historical admission registry
# ==========================================

old = Path("/tmp/previous_test.py").read_text(
    encoding="utf-8-sig"
).replace("\r\n","\n")

start = old.index('root = Path("/fixtures")')

end = old.index("\ncases = [",start)

exec(
    compile(
        old[start:end],
        "existing_verified_fixture_loader",
        "exec"
    ),
    globals()
)

assert real_count == 44169

enrich = make_enricher(
    snapshot=snapshot,
    clock=clock
)

with RealSession() as db:

    for exam,quota,category in [
        ("COMEDK","GENERAL","GM"),
        ("KCET","GENERAL","GM")
    ]:

        started = perf_counter()

        result = preview(
            db,
            exam,
            2027,
            1,
            0,
            quota,
            category,
            100,
            location="Bengaluru",
            rank="15000",
            interests=["Artificial Intelligence"],
            intelligence_enricher=enrich
        )

        elapsed = round(
            perf_counter()-started,3
        )

        assert result["college_intelligence_enabled"]

        assert result["production_approved"] is False
        assert result["payment_allowed"] is False

        assert result["programmes_examined"] > 0

        assert all(
            x["city"] == "Bengaluru"
            for x in result["results"]
        )

        assert all(
            x["admission_probability"] is None
            and x["placement_percentage"] is None
            and x["current_vacancies"] is None
            for x in result["results"]
        )

        if exam == "KCET":

            assert result[
                "programmes_with_fee_evidence"
            ] == 0

        print(
            "UNIFIED_RECOMMENDATION:",
            exam,
            "| PROGRAMMES:",
            result["programmes_examined"],
            "| ESTIMATES:",
            result["programmes_with_estimates"],
            "| FEE_EVIDENCE:",
            result["programmes_with_fee_evidence"],
            "| SECONDS:",
            elapsed
        )

        print(
            "RETURNED_CAREER_LINKED_PROGRAMMES:",
            sum(
                bool(x["career_evidence"])
                for x in result["results"]
            )
        )

        if exam == "COMEDK":

            limited = preview(
                db,
                exam,
                2027,
                1,
                0,
                quota,
                category,
                100,
                location="Bengaluru",
                rank="15000",
                interests=["Artificial Intelligence"],
                intelligence_enricher=make_enricher(
                    snapshot=snapshot,
                    clock=clock,
                    annual_budget=350000
                )
            )

            assert limited["budget_filter_applied"]

            assert all(
                x["fee_evidence"][
                    "listed_annual_fee_inr"
                ] <= 350000
                for x in limited["results"]
            )

            print(
                "BUDGET_FILTERED_COMEDK_PROGRAMMES:",
                limited["programmes_examined"]
            )

real_engine.dispose()

# Ensure route registration survived.

from app.main import app

assert any(
    route.path == "/api/v1/admin/data/forecast-preview"
    for route in app.routes
)

print("EXISTING_FORECAST_ENDPOINT: PASS")
print("REAL_HISTORICAL_RECORDS_TESTED:",real_count)
print("PLACEMENT_STATISTICS_NOT_FABRICATED: PASS")
print("PRODUCTION_APPROVED: NO")
print("DATABASE_WRITES_OUTSIDE_TEST: NONE")
print("UNIFIED_RECOMMENDATION_V1: PASS")
'@ | Set-Content -LiteralPath $test -Encoding UTF8

    # ==========================================
    # 7. Build current integrated backend
    # ==========================================

    $image = "eduguide-ai-unified-recommendation:$stamp"

    docker build -t $image (Join-Path $root "backend")

    if ($LASTEXITCODE -ne 0) {
        throw "Backend build failed."
    }

    $image | Set-Content -LiteralPath (
        Join-Path $out "test-image.txt"
    )

    Write-Host "`n========== UNIFIED RECOMMENDATION TESTS ==========" -ForegroundColor Cyan

    $runtime = Join-Path $out "runtime.txt"

    $argsList = @(
        "run", "--rm",
        "--network", "none",
        "--workdir", "/app",
        "--mount", "type=bind,source=$verify,target=/fixtures,readonly",
        "--mount", "type=bind,source=$oldTest,target=/tmp/previous_test.py,readonly",
        "--mount", "type=bind,source=$careerFixture,target=/tmp/career.json,readonly",
        "--mount", "type=bind,source=$test,target=/tmp/test_unified.py,readonly",
        "-e", "ENVIRONMENT=demo",
        "-e", "DATABASE_URL=sqlite:///:memory:",
        "-e", "PYTHONPATH=/app",
        "-e", "PYTHONUNBUFFERED=1",
        "--entrypoint", "python",
        $image,
        "/tmp/test_unified.py"
    )

    Invoke-VerifiedTest `
        -Arguments $argsList `
        -Log $runtime `
        -Marker "UNIFIED_RECOMMENDATION_V1: PASS"

    Write-Host "`n========== PRODUCTION SAFEGUARDS ==========" -ForegroundColor Cyan

    $guardArgs = @(
        "run", "--rm",
        "--network", "none",
        "-e", "ENVIRONMENT=production",
        "-e", "DATABASE_URL=sqlite:///:memory:",
        "-e", "PYTHONPATH=/app",
        "--entrypoint", "python",
        $image,
        "/app/tests/test_production_release_runtime.py"
    )

    Invoke-VerifiedTest `
        -Arguments $guardArgs `
        -Log (Join-Path $out "production-guard.txt") `
        -Marker "PRODUCTION_RELEASE_GUARDS: PASS"

    $result = [ordered]@{
        unified_recommendation_v1 = "PASS"
        independent_fee_cell_verification = "PASS"
        independently_checked_programme_numeric_cells = 6384
        independently_checked_total_cells = 3
        college_directory_records = 157
        fee_programmes = 1064
        annual_historical_budget_filter = "PASS"
        real_career_evidence_matching = "PASS_REPLAY"
        stale_evidence_rejection = "PASS"
        historical_records_tested = 44169
        existing_forecast_api_reused = $true
        production_release_regression = "PASS"
        kcet_fee_evidence = "PENDING"
        kcet_seat_identity_integration = "PENDING"
        placement_evidence = "PENDING"
        student_paid_report_integration = "PENDING"
        production_enabled = $false
        live_database_writes = $false
        new_dashboard_created = $false
        database_migration = $false
        running_backend_redeployed = $false
        test_image = $image
        next_phase = "PERSISTENT_INTEGRATION_AND_STUDENT_REPORT"
    }

    $result |
        ConvertTo-Json -Depth 10 |
        Set-Content -LiteralPath (
            Join-Path $out "summary.json"
        ) -Encoding UTF8

    Write-Host "`n========================================" -ForegroundColor Green
    Write-Host " UNIFIED RECOMMENDATION SUMMARY"
    Write-Host "========================================" -ForegroundColor Green

    $result.GetEnumerator() | ForEach-Object {

        Write-Output (
            $_.Key.ToUpperInvariant() +
            ": " + $_.Value
        )
    }

    Write-Output "`nEVIDENCE_DIRECTORY: $out"
}
