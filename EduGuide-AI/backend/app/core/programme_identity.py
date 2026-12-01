
"""Year-specific programme identities.

Internal identifiers are not official course codes.
They do not establish cross-year programme equivalence.
"""

import hashlib
import json
import unicodedata


def clean_label(value):
    return " ".join(
        unicodedata.normalize(
            "NFC", str(value or "")
        ).split()
    )


def internal_programme_identity(
    exam, year, college_code, college, branch, source_code=None
):
    exam = str(exam).strip().upper()
    college_code = str(college_code).strip().upper()

    college = clean_label(college)
    branch = clean_label(branch)

    source_code = (
        str(source_code or "").strip().upper() or None
    )

    if exam not in {"KCET", "COMEDK"}:
        raise ValueError("Unsupported examination")

    if not college_code or not college or not branch:
        raise ValueError("Incomplete programme identity")

    if not 2020 <= int(year) <= 2100:
        raise ValueError("Invalid admission year")

    key = [
        exam,
        int(year),
        college_code,
        college,
        branch,
        source_code
    ]

    digest = hashlib.sha256(
        json.dumps(
            key,
            ensure_ascii=False,
            separators=(",", ":")
        ).encode("utf-8")
    ).hexdigest()

    return {
        "internal_programme_id": digest,
        "exam": exam,
        "year": int(year),
        "college_code": college_code,
        "college": college,
        "branch": branch,
        "source_branch_code": source_code,
        "official_course_code": None,
        "official_identity_approved": False,
        "cross_year_equivalence_approved": False
    }
