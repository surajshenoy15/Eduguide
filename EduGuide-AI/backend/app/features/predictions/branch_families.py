
"""Student-facing branch discovery groups.

Groups never establish programme equivalence,
merge cutoff histories, or authorize data.
"""

import re
import unicodedata
from collections import defaultdict

VERSION = "branch-families-v619"

CS = "COMPUTER SCIENCE (CS GROUP)"
AI = "ARTIFICIAL INTELLIGENCE AND MACHINE LEARNING (AI GROUP)"
ECE = "ELECTRONICS AND COMMUNICATION (GROUP)"
EEE = "ELECTRICAL AND ELECTRONICS (GROUP)"
ME = "MECHANICAL ENGINEERING (GROUP)"
CV = "CIVIL ENGINEERING (GROUP)"
ROBOTICS = "ROBOTICS AND MECHATRONICS (GROUP)"
AUTO = "AUTOMOBILE ENGINEERING (GROUP)"
CHEM = "CHEMICAL ENGINEERING (GROUP)"
BIO = "BIOTECHNOLOGY AND BIOMEDICAL (GROUP)"
AERO = "AERONAUTICAL AND AEROSPACE (GROUP)"
IND = "INDUSTRIAL AND PRODUCTION (GROUP)"
OTHER = "OTHER ENGINEERING (GROUP)"

LABELS = {
    CS: "Computer Science (CS)",
    AI: "Artificial Intelligence & Machine Learning (AI & ML)",
    ECE: "Electronics & Communication (ECE)",
    EEE: "Electrical & Electronics (EEE)",
    ME: "Mechanical Engineering",
    CV: "Civil Engineering",
    ROBOTICS: "Robotics & Mechatronics",
    AUTO: "Automobile Engineering",
    CHEM: "Chemical Engineering",
    BIO: "Biotechnology & Biomedical Engineering",
    AERO: "Aeronautical & Aerospace Engineering",
    IND: "Industrial & Production Engineering",
    OTHER: "Other Engineering"
}


def clean(value):

    value = unicodedata.normalize(
        "NFKC", str(value or "")
    ).upper().replace("&", " AND ")

    return " ".join(
        re.sub(r"[^A-Z0-9]+", " ", value).split()
    )


def is_family(value):
    return value in LABELS


def family_label(value):
    return LABELS.get(value)


def family_for(branch):

    name = clean(branch)

    # AI takes priority over CS.
    # A CSE programme specializing in AI or data science
    # belongs to AI discovery, not both groups.

    if re.search(
        r"\b(ARTIFICIAL INTELLIGENCE|MACHINE LEARNING|"
        r"DATA SCIENCE|DATA ANALYTICS|DEEP LEARNING|"
        r"AIML|AI|ML|AI DS|AIDS)\b",
        name
    ):
        return AI

    # Preserve recognizable core engineering disciplines.

    if re.search(
        r"\b(AERONAUTICAL|AEROSPACE|AVIATION)\b",
        name
    ):
        return AERO

    if re.search(
        r"\b(BIOTECHNOLOGY|BIOMEDICAL|BIOENGINEERING|"
        r"BIO ENGINEERING|MEDICAL ELECTRONICS)\b",
        name
    ):
        return BIO

    if re.search(
        r"\b(ROBOTICS|MECHATRONICS|AUTOMATION ENGINEERING)\b",
        name
    ):
        return ROBOTICS

    if re.search(
        r"\b(AUTOMOBILE|AUTOMOTIVE|VEHICLE ENGINEERING)\b",
        name
    ):
        return AUTO

    if re.search(
        r"\b(CIVIL|CONSTRUCTION|TOWN PLANNING|"
        r"STRUCTURAL ENGINEERING)\b",
        name
    ):
        return CV

    if re.search(
        r"\b(CHEMICAL ENGINEERING|CHEMICAL TECHNOLOGY|"
        r"PETROCHEMICAL)\b",
        name
    ):
        return CHEM

    if re.search(
        r"\b(INDUSTRIAL ENGINEERING|PRODUCTION ENGINEERING|"
        r"INDUSTRIAL AND PRODUCTION|"
        r"INDUSTRIAL AND MANAGEMENT|"
        r"MANUFACTURING ENGINEERING)\b",
        name
    ):
        return IND

    if re.search(
        r"\b(MECHANICAL|THERMAL ENGINEERING)\b",
        name
    ):
        return ME

    if re.search(
        r"\b(ELECTRICAL|EEE|POWER ENGINEERING)\b",
        name
    ):
        return EEE

    if re.search(
        r"\b(ELECTRONICS|ECE|TELECOMMUNICATION|"
        r"VLSI|EMBEDDED SYSTEMS|SEMICONDUCTOR|"
        r"INSTRUMENTATION)\b",
        name
    ):
        return ECE

    if re.search(
        r"\b(COMPUTER|COMPUTING|INFORMATION SCIENCE|"
        r"INFORMATION TECHNOLOGY|INFORMATION SECURITY|"
        r"SOFTWARE ENGINEERING|SOFTWARE PRODUCT|"
        r"CYBER SECURITY|CYBERSECURITY|"
        r"BLOCKCHAIN|CLOUD COMPUTING|"
        r"CSE|CS|ISE|IT)\b",
        name
    ):
        return CS

    # Retain every remaining eligible programme.
    # Unclassified programmes are recorded for review.

    return OTHER


def group_catalogue(exact_options):

    grouped = {}
    members = defaultdict(list)

    for exact_branch, scope in exact_options.items():

        if is_family(exact_branch):
            raise RuntimeError(
                "Exact branch conflicts with family key"
            )

        family = family_for(exact_branch)

        if family not in grouped:

            grouped[family] = {
                **scope,
                "branch": family,
                "branch_group": family,
                "branch_group_label": LABELS[family],
                "programme_count": 0,
                "branch_selection_mode": "GROUP",
                "branch_family_version": VERSION
            }

        else:

            for field in (
                "reference_year",
                "latest_candidate_year",
                "forecast_target_year",
                "round_no",
                "quota",
                "historical_only"
            ):

                if grouped[family][field] != scope[field]:
                    raise RuntimeError(
                        "Inconsistent admission group scope"
                    )

        grouped[family]["programme_count"] += (
            scope["programme_count"]
        )

        members[family].append(exact_branch)

    for family, value in grouped.items():

        value["member_branches"] = sorted(
            members[family]
        )

        value["member_branch_count"] = len(
            members[family]
        )

    assert sum(
        row["programme_count"]
        for row in grouped.values()
    ) == sum(
        row["programme_count"]
        for row in exact_options.values()
    )

    return {
        key: grouped[key]
        for key in LABELS
        if key in grouped
    }
