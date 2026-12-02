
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
    "ramnagar": "Ramanagara",
    "gadag": "Gadag",
    "haveri": "Haveri",
    "hospet": "Hosapete",
    "hosapete": "Hosapete",
    "chitradurga": "Chitradurga",
    "chikkaballapur": "Chikkaballapur",
    "chikkaballapura": "Chikkaballapur",
    "chickballapur": "Chikkaballapur",
    "karwar": "Karwar",
    "koppal": "Koppal",
    "madikeri": "Madikeri",
    "chamarajanagar": "Chamarajanagar",
    "yadgir": "Yadgir",
    "bhatkal": "Bhatkal",
    "sirsi": "Sirsi",
    "gokak": "Gokak"
}

# Cities offered in the student form (most colleges first).
PREFERRED_CITY_OPTIONS = (
    "Bengaluru", "Mysuru", "Mangaluru", "Belagavi", "Hubballi", "Dharwad",
    "Tumakuru", "Davangere", "Shivamogga", "Hassan", "Mandya", "Udupi",
    "Kalaburagi", "Vijayapura", "Ballari", "Bidar", "Raichur", "Chikkamagaluru",
    "Bagalkot", "Kolar", "Gadag", "Hosapete", "Chitradurga", "Ramanagara"
)


def normalize(value):

    value = unicodedata.normalize(
        "NFKC", str(value or "")
    ).casefold()

    return " ".join(value.split())


def requested_cities(value):
    """Parse 'Any' or a comma-separated list of up to 5 cities."""
    parts = [
        part for part in re.split(r"[,;|]", str(value or ""))
        if normalize(part)
    ]
    cities = []
    for part in parts:
        city = requested_city(part)
        if city is None:
            return None
        if city not in cities:
            cities.append(city)
    if len(cities) > 5:
        raise ValueError("Choose at most 5 preferred locations")
    return cities or None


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

        # KCET labels read "Name, City(...) ADDRESS": fall back to the
        # earliest explicit city alias anywhere in the label.
        best = None
        for alias, canonical in CITY_ALIASES.items():
            found = re.search(
                r"(?<![a-z])" + re.escape(alias) + r"(?![a-z])",
                text
            )
            if found and (best is None or found.start() < best[0]):
                best = (found.start(), canonical)
        if best is None:
            return unknown("CITY_NOT_EXPLICIT")
        city = best[1]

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

    cities = requested_cities(location)
    selected = set(cities) if cities else None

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

            if evidence["city"] not in selected:

                excluded_other += 1
                continue

        results.append({
            **row,
            **evidence
        })

    return results, {
        "preferred_location": ", ".join(cities) if cities else "Any",
        "strict_location_filter": selected is not None,
        "location_evidence_type": "CUTOFF_SOURCE_LABEL",
        "independently_verified_campus_addresses": False,
        "excluded_other_location": excluded_other,
        "excluded_unknown_location": excluded_unknown
    }
