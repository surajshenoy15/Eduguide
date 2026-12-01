import sys
import json
import shutil
import hashlib
from pathlib import Path

root = Path(sys.argv[1])
out = Path(sys.argv[2])

changes = {}
originals = {}

def read(name):

    raw = (root / name).read_bytes()

    originals[name] = raw

    return raw.decode("utf-8-sig").replace("\r\n", "\n")


def replace(source, old, new):

    assert source.count(old) == 1, (
        "Source anchor mismatch", old
    )

    return source.replace(old, new)


# ==========================================
# 1. Conservative college location resolver
# ==========================================

name = "backend/app/features/predictions/college_location.py"

assert not (root / name).exists()

changes[name] = r'''
"""Source-label based location filtering.

Experimental development evidence only.
Not independently verified campus geolocation.
"""

import re
import unicodedata

CITY_ALIASES = {
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "mysuru": "Mysuru",
    "mysore": "Mysuru",
    "mangaluru": "Mangaluru",
    "mangalore": "Mangaluru",
    "hubballi": "Hubballi",
    "hubli": "Hubballi",
    "belagavi": "Belagavi",
    "belgaum": "Belagavi",
    "dharwad": "Dharwad",
    "tumakuru": "Tumakuru",
    "tumkur": "Tumakuru",
    "ballari": "Ballari",
    "bellary": "Ballari",
    "davangere": "Davangere",
    "davanagere": "Davangere",
    "shivamogga": "Shivamogga",
    "shimoga": "Shivamogga",
    "kalaburagi": "Kalaburagi",
    "gulbarga": "Kalaburagi",
    "vijayapura": "Vijayapura",
    "bijapur": "Vijayapura",
    "hassan": "Hassan",
    "mandya": "Mandya",
    "udupi": "Udupi",
    "bidar": "Bidar",
    "raichur": "Raichur",
    "kolar": "Kolar",
    "chikkamagaluru": "Chikkamagaluru",
    "chikmagalur": "Chikkamagaluru",
    "bagalkot": "Bagalkot",
    "bagalkote": "Bagalkot",
    "ramanagara": "Ramanagara",
    "ramanagar": "Ramanagara",
    "ramnagar": "Ramanagara"
}


def normalize(value):

    value = unicodedata.normalize(
        "NFKC", str(value or "")
    ).casefold()

    return " ".join(value.split())


def requested_city(value):

    key = normalize(value)

    if key in {
        "", "any", "anywhere in karnataka"
    }:

        return None

    if key not in CITY_ALIASES:

        raise ValueError(
            "Unsupported preferred location"
        )

    return CITY_ALIASES[key]


def unknown(reason):

    return {
        "city": None,
        "location_status": reason,
        "campus_address_verified": False,
        "location_evidence_type": "CUTOFF_SOURCE_LABEL"
    }


def resolve_college_location(label):

    text = normalize(label)

    if not text:

        return unknown("MISSING_LOCATION")

    # Explicit city-vs-district ambiguity.
    # Never treat Bengaluru Rural as Bengaluru city.

    if re.search(
        r"\b(?:bangalore|bengaluru)\s+"
        r"(?:rural|urban|district)\b",
        text
    ):

        return unknown("DISTRICT_NOT_CITY")

    # A city in the institution name is insufficient.
    # Identify a terminal city/address label.

    text = re.sub(
        r"\((?:autonomous|public univ\.?|"
        r"public university|deemed university)\)",
        " ",
        text
    )

    text = re.sub(
        r"[\s,.-]+$", "", text
    )

    text = re.sub(
        r"\b(?:karnataka|india)\b"
        r"[\s,.-]*\d{0,6}$",
        "",
        text
    ).rstrip(" ,.-")

    text = re.sub(
        r"[\s,-]+\d{6}$", "", text
    ).rstrip(" ,.-")

    city = None

    for alias, canonical in CITY_ALIASES.items():

        if re.search(
            r"(?<![a-z])"
            + re.escape(alias)
            + r"$",
            text
        ):

            city = canonical
            break

    if city is None:

        return unknown("CITY_NOT_EXPLICIT")

    # Conservative exclusion of known distinct towns
    # appearing inside a broader metropolitan label.

    if city == "Bengaluru" and re.search(
        r"\b(?:bidadi|ramanagara|ramanagar|"
        r"ramnagar|devanahalli|doddaballapur|"
        r"doddaballapura|anekal|hoskote|"
        r"nelamangala)\b",
        text
    ):

        return unknown(
            "METROPOLITAN_BOUNDARY_UNRESOLVED"
        )

    if city == "Mangaluru" and re.search(
        r"\b(?:moodbidri|moodabidri|moodabidre|"
        r"puttur|bantwal)\b",
        text
    ):

        return unknown(
            "METROPOLITAN_BOUNDARY_UNRESOLVED"
        )

    return {
        "city": city,
        "location_status": "EXPLICIT_SOURCE_CITY_LABEL",
        "campus_address_verified": False,
        "location_evidence_type": "CUTOFF_SOURCE_LABEL"
    }


def filter_programmes(rows, location):

    selected = requested_city(location)

    results = []

    excluded_other = 0
    excluded_unknown = 0

    for row in rows:

        evidence = resolve_college_location(
            row.get("college")
        )

        if selected is not None:

            if evidence["city"] is None:

                excluded_unknown += 1
                continue

            if evidence["city"] != selected:

                excluded_other += 1
                continue

        results.append({
            **row,
            **evidence
        })

    return results, {
        "preferred_location": selected or "Any",
        "strict_location_filter": selected is not None,
        "location_evidence_type": "CUTOFF_SOURCE_LABEL",
        "independently_verified_campus_addresses": False,
        "excluded_other_location": excluded_other,
        "excluded_unknown_location": excluded_unknown
    }
'''

# ==========================================
# 2. Existing historical recommendation engine
# ==========================================

name = "backend/app/features/predictions/scoped_engine.py"

source = read(name)

source = (
    "from app.features.predictions.college_location "
    "import filter_programmes\n"
    + source
)

# Apply after identity validation and before
# result sorting, limiting or payment preflight.

source = replace(
    source,
    '''    if rows and not valid:
        status = "AMBIGUOUS_PROGRAMME_IDENTITY"

    return {''',
    '''    if rows and not valid:
        status = "AMBIGUOUS_PROGRAMME_IDENTITY"

    before_location = len(valid)

    try:

        valid, location_info = filter_programmes(
            valid,
            getattr(prediction, "location", "Any")
        )

    except ValueError:

        valid = []
        location_info = {
            "location_status": "INVALID_LOCATION"
        }
        status = "INVALID_LOCATION"

    if before_location and not valid and (
        status != "INVALID_LOCATION"
    ):

        status = "LOCATION_NO_MATCH"

    return {
        "location_filter": location_info,'''
)

source = replace(
    source,
    '''    if rows and not matches:
        status = "AMBIGUOUS_PROGRAMME_IDENTITY"

    priorities = {''',
    '''    if rows and not matches:
        status = "AMBIGUOUS_PROGRAMME_IDENTITY"

    identity_excluded = len(rows) - len(matches)
    before_location = len(matches)

    try:

        matches, location_info = filter_programmes(
            matches,
            getattr(prediction, "location", "Any")
        )

    except ValueError:

        matches = []
        location_info = {
            "location_status": "INVALID_LOCATION"
        }
        status = "INVALID_LOCATION"

    if before_location and not matches and (
        status != "INVALID_LOCATION"
    ):

        status = "LOCATION_NO_MATCH"

    priorities = {'''
)

source = replace(
    source,
    '''        "ambiguous_rows_excluded": len(rows) - len(matches),''',
    '''        "ambiguous_rows_excluded": identity_excluded,
        "location_filter": location_info,'''
)

source = replace(
    source,
    '"Location and fee preferences are not verified filters."',
    '"Location is filtered by explicit cutoff source labels; "'
    '\n            "campus addresses and fees are not independently verified."'
)

changes[name] = source

# ==========================================
# 3. Existing dynamic forecasting service
# ==========================================

name = "backend/app/features/predictions/dynamic_forecast.py"

source = read(name)

source = replace(
    source,
    "from app.features.career.branch_discovery import classify_branch",
    """from app.features.career.branch_discovery import (
    classify_branch, assess_branch
)

from app.features.predictions.college_location import (
    filter_programmes
)"""
)

source = replace(
    source,
    '''    as_of_round, quota, category, limit=100
):''',
    '''    as_of_round, quota, category, limit=100,
    location="Any", rank=None, interests=None
):'''
)

source = replace(
    source,
    '''    items.sort(key=lambda item: (
        item["experimental_estimate"] is None,
        -item["historical_year_count"],''',
    '''    total_before_location = len(items)

    items, location_info = filter_programmes(
        items, location
    )

    student_rank = (
        validate_student_rank(rank, exam)
        if rank is not None else None
    )

    for item in items:

        item.update(
            assess_branch(
                item["branch"], interests or []
            )
        )

        estimate = item["experimental_estimate"]

        item["forecast_fit"] = None
        item["forecast_rank_margin"] = None

        if student_rank is not None and estimate is not None:

            cutoff = Decimal(estimate)

            item["forecast_fit"] = (
                "WITHIN_EXPERIMENTAL_ESTIMATE"
                if student_rank <= cutoff
                else "ABOVE_EXPERIMENTAL_ESTIMATE"
            )

            item["forecast_rank_margin"] = rank_text(
                cutoff - student_rank
            )

    def fit_order(item):

        return {
            "WITHIN_EXPERIMENTAL_ESTIMATE": 0,
            "ABOVE_EXPERIMENTAL_ESTIMATE": 1,
            None: 2
        }[item["forecast_fit"]]

    items.sort(key=lambda item: (
        fit_order(item),
        item["experimental_estimate"] is None,
        -item["interest_score"],
        -item["historical_year_count"],'''
)

source = replace(
    source,
    '''        "programmes_examined": len(items),''',
    '''        "programmes_examined": len(items),
        "programmes_before_location_filter": total_before_location,
        "location_filter": location_info,
        "student_rank": (
            rank_text(student_rank)
            if student_rank is not None else None
        ),
        "interests": list(interests or []),
        "budget_filter_applied": False,'''
)

changes[name] = source

# ==========================================
# 4. Extend the existing admin API only
# ==========================================

name = "backend/app/features/admissions/pdf_routes.py"

source = read(name)

source = replace(
    source,
    '''    limit: int = 100,
    db: Session = Depends(get_db),''',
    '''    limit: int = 100,
    location: str = "Any",
    rank: str | None = None,
    interests: str = "",
    db: Session = Depends(get_db),'''
)

source = replace(
    source,
    '''        return dynamic_forecast_preview(
            db, exam, year, round_no,
            as_of_round, quota, category, limit
        )''',
    '''        selected_interests = [
            item.strip()
            for item in interests.split(",")
            if item.strip()
        ]

        if len(selected_interests) > 5:
            raise ValueError("Maximum five interests")

        if any(
            len(item) > 100
            for item in selected_interests
        ):
            raise ValueError("Invalid interest")

        return dynamic_forecast_preview(
            db, exam, year, round_no,
            as_of_round, quota, category, limit,
            location=location,
            rank=rank,
            interests=selected_interests
        )'''
)

changes[name] = source

# ==========================================
# 5. Existing student interface
# ==========================================

name = "frontend/src/pages/Predict.jsx"

source = read(name)

source = replace(
    source,
    "Location and budget are saved as preferences. "
    "They are not yet hard filters until verified "
    "programme-level data is available.",
    "In development previews, your selected location "
    "filters explicit cutoff source city labels. "
    "Uncertain locations are excluded. Campus addresses "
    "and college fees require independent verification."
)

changes[name] = source

# ==========================================
# 6. Backup, syntax validation and installation
# ==========================================

for name, content in changes.items():

    if name.endswith(".py"):

        compile(content, name, "exec")

    if name in originals:

        assert (root / name).read_bytes() == originals[name]

        backup = out / "backups" / name

        backup.parent.mkdir(
            parents=True, exist_ok=True
        )

        shutil.copy2(root / name, backup)

written = []

try:

    for name, content in changes.items():

        path = root / name

        if name in originals:

            assert path.read_bytes() == originals[name]

        else:

            assert not path.exists()

        written.append(name)

        path.write_text(
            content, encoding="utf-8"
        )

except Exception:

    for name in written:

        path = root / name

        if name in originals:

            path.write_bytes(originals[name])

        else:

            path.unlink(missing_ok=True)

    raise

(out / "source-change-manifest.json").write_text(
    json.dumps({
        name:{
            "before": (
                hashlib.sha256(
                    originals[name]
                ).hexdigest()
                if name in originals else None
            ),
            "after": hashlib.sha256(
                (root / name).read_bytes()
            ).hexdigest()
        }
        for name in changes
    }, indent=2),
    encoding="utf-8"
)

for name in changes:

    print("PATCHED:", name)

print("COLLEGE_LOCATION_INTEGRATION: PASS")
print("EXISTING_STUDENT_INTERFACE_REUSED: YES")
print("NEW_DASHBOARDS: NONE")
print("DATABASE_MIGRATION_REQUIRED: NO")
