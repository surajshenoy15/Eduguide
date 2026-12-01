
"""Academic pathways, not verified course-code equivalence."""

import re
import unicodedata

PATHWAYS = {
    "COMPUTING": {
        "label": "Computing and software",
        "interests": [
            "Software Development", "Artificial Intelligence",
            "Cybersecurity"
        ],
        "examples": [
            "Computer Science and Engineering",
            "Information Science and Engineering"
        ]
    },
    "AI_DATA": {
        "label": "Artificial intelligence and data",
        "interests": [
            "Artificial Intelligence", "Software Development"
        ],
        "examples": [
            "Artificial Intelligence and Machine Learning",
            "Artificial Intelligence and Data Science"
        ]
    },
    "SECURITY": {
        "label": "Cybersecurity and networks",
        "interests": [
            "Cybersecurity", "Software Development"
        ],
        "examples": [
            "Computer Science with Cybersecurity"
        ]
    },
    "ELECTRONICS": {
        "label": "Electronics and embedded systems",
        "interests": [
            "Semiconductors", "Robotics",
            "Electric Vehicles", "Artificial Intelligence"
        ],
        "examples": [
            "Electronics and Communication Engineering",
            "VLSI Design and Technology"
        ]
    },
    "ELECTRICAL": {
        "label": "Electrical and energy systems",
        "interests": [
            "Electric Vehicles", "Robotics",
            "Sustainability", "Semiconductors"
        ],
        "examples": [
            "Electrical and Electronics Engineering"
        ]
    },
    "MECHANICAL": {
        "label": "Mechanical and manufacturing",
        "interests": [
            "Robotics", "Electric Vehicles", "Sustainability"
        ],
        "examples": [
            "Mechanical Engineering",
            "Mechatronics"
        ]
    },
    "AUTOMATION": {
        "label": "Robotics and automation",
        "interests": [
            "Robotics", "Artificial Intelligence",
            "Electric Vehicles"
        ],
        "examples": [
            "Robotics and Automation",
            "Robotics and Artificial Intelligence"
        ]
    },
    "INFRASTRUCTURE": {
        "label": "Civil and infrastructure",
        "interests": ["Sustainability"],
        "examples": ["Civil Engineering"]
    }
}

def normalize_label(value):
    value = unicodedata.normalize(
        "NFKC", str(value or "")
    ).upper()

    value = value.replace("&", " AND ")

    value = re.sub(r"[^A-Z0-9]+", " ", value)

    value = " ".join(value.split())

    value = re.sub(
        r"^(?:B TECH|BTECH|B E|BE)(?: IN)? ",
        "", value
    )

    # Limited spelling repairs for known OCR label patterns.
    # These are not official programme aliases.

    repairs = {
        "COMMUNICATIO N": "COMMUNICATION",
        "COMMUNICAT ION": "COMMUNICATION",
        "ARTIFICIA L": "ARTIFICIAL",
        "ARTIFICAL": "ARTIFICIAL",
        "AR TIFICIAL": "ARTIFICIAL",
        "AR TIFICAL": "ARTIFICIAL",
        "DA TA": "DATA",
        "D ATA": "DATA",
        "DAT A": "DATA",
        "CY BER": "CYBER",
        "C YBER": "CYBER",
        "VL SI": "VLSI",
        "V LSI": "VLSI"
    }

    for old, new in repairs.items():
        value = value.replace(old, new)

    return value


def classify_branch(label):

    name = normalize_label(label)

    academic_aliases = {
        "COMPUTERS": "COMPUTING",
        "CIVIL": "INFRASTRUCTURE",
        "INFO SCIENCE": "COMPUTING",
        "COMP SC ENGG DATA SC": "AI_DATA",
        "ARTIFICIAL INTEL DATA SC": "AI_DATA",
        "COMPUTER SC AND DESIGN": "COMPUTING",
        "COMP SC AND BUS SYS": "COMPUTING",
        "CS": "COMPUTING"
    }

    if name in academic_aliases:
        return academic_aliases[name]

    if not name:
        return None

    # Prefer specializations over broad computing families.

    if name.startswith("ROBOTICS"):
        return "AUTOMATION"

    if name.startswith("MECHATRONICS"):
        return "AUTOMATION"

    if (
        "CYBER SECURITY" in name
        or "CYBERSECURITY" in name
    ):
        return "SECURITY"

    if (
        "ARTIFICIAL INTELLIGENCE" in name
        or "MACHINE LEARNING" in name
        or "DATA SCIENCE" in name
    ):
        return "AI_DATA"

    if name.startswith((
        "COMPUTER SCIENCE",
        "COMPUTER ENGINEERING",
        "INFORMATION SCIENCE",
        "INFORMATION TECHNOLOGY"
    )):
        return "COMPUTING"

    if name.startswith("ELECTRICAL"):
        return "ELECTRICAL"

    if name.startswith(("ELECTRONICS", "VLSI")):
        return "ELECTRONICS"

    if name.startswith((
        "MECHANICAL", "INDUSTRIAL ENGINEERING",
        "INDUSTRIAL AND PRODUCTION",
        "AUTOMOBILE"
    )):
        return "MECHANICAL"

    if name.startswith("CIVIL ENGINEERING"):
        return "INFRASTRUCTURE"

    return None


def assess_branch(label, interests):

    family = classify_branch(label)

    selected = set(interests or [])

    mapping = PATHWAYS.get(family)

    if not mapping:
        return {
            "career_family": None,
            "matched_interests": [],
            "interest_score": 0,
            "interest_note": (
                "Programme pathway not classified. "
                "Review its actual curriculum."
            ),
            "career_mapping_status": "UNCLASSIFIED"
        }

    hits = sorted(
        selected.intersection(mapping["interests"])
    )

    return {
        "career_family": family,
        "career_family_label": mapping["label"],
        "matched_interests": hits,
        "interest_score": min(len(hits), 3) * 25,
        "interest_note": (
            "Academic pathway aligns with " + ", ".join(hits)
            if hits else
            "Explore the curriculum before selecting this pathway."
        ),
        "career_mapping_status": "CURATED_LABEL_MAPPING"
    }


def discover(interests):

    selected = set(interests or [])

    results = []

    for key, mapping in PATHWAYS.items():

        hits = sorted(
            selected.intersection(mapping["interests"])
        )

        if selected and not hits:
            continue

        results.append({
            "id": key,
            "label": mapping["label"],
            "matched_interests": hits,
            "example_programmes": mapping["examples"],
            "interest_score": min(len(hits), 3) * 25
        })

    results.sort(key=lambda item: (
        -item["interest_score"], item["label"]
    ))

    return {
        "mode": "INTEREST_MATCH" if selected else "EXPLORATION",
        "pathways": results,
        "basis": "CURATED_ACADEMIC_MAPPING",
        "live_market_ranking": False,
        "career_growth_forecast": None,
        "notice": (
            "Academic exploration, not a labour-market ranking. "
            "Check individual programme curricula and eligibility."
        )
    }
