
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
