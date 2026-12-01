
"""Historical identity checks for newly staged admission PDFs."""

import gzip
import json
import hashlib
import unicodedata
import re

from pathlib import Path
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from collections import defaultdict, Counter

BASE = Path(__file__).resolve().parent
VERSION = "automatic-identity-v602"
VALIDATION_REVISION = "v607-archived-campus-layout-v1"

def norm(value):
    return " ".join(
        unicodedata.normalize(
            "NFC", str(value or "")
        ).upper().split()
    )

@lru_cache(maxsize=1)
def registry():

    raw = (
        BASE / "identity_registry_v602.json.gz"
    ).read_bytes()

    expected = (
        BASE / "identity_registry_v602.sha256"
    ).read_text(encoding="utf-8").strip()

    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("Identity registry checksum mismatch")

    data = json.loads(gzip.decompress(raw))

    if (
        data["version"] != VERSION
        or data["production_approved"] is not False
    ):
        raise ValueError("Invalid identity registry state")

    colleges = defaultdict(list)

    for row in data["programmes"]:

        colleges[
            row["exam"],
            norm(row["college_code"])
        ].append(row)

    return data, colleges, expected

def programme_identity(row):

    return (
        norm(row["college_code"]),
        norm(row["college"]),
        norm(row["branch_code"]),
        norm(row["branch"])
    )

def compare_identity(
    exam, year, identity, colleges,
    known_source_scope=False,
    known_document_sha256=None
):

    code, name, course, branch = identity

    # Never use a future-year identity to resolve an
    # earlier historical upload.

    history = [
        row for row in colleges.get((exam, code), [])
        if row["year"] <= year
    ]

    if not history:
        return "NEW_COLLEGE_CODE", [], []

    latest_year = max(
        row["year"] for row in history
    )

    recent = [
        row for row in history
        if row["year"] == latest_year
    ]

    names = sorted({
        norm(row["college"]) for row in recent
    })

    if len(names) != 1:

        # Restricted to an already archived COMEDK PDF
        # and exact same-year programme identity.
        # This does not merge campuses across years.

        # V607: specific archived COMEDK campus label.
        # Never generalize this exception to other documents.

        archived_name = (
            "KLE TECHNOLOGICAL UNIVERSITY, BELAGAVI CAMPUS. "
            "FORMERLY KNOWN AS KLE DR. M.S. SHESHGIRI "
            "COLLEGE OF ENGINEERING AND TECHNOLOGY-UDYAMBAG,"
        )

        if (
            exam == "COMEDK"
            and year == 2026
            and latest_year == year
            and known_source_scope
            and known_document_sha256 ==
                "6032ed1c3f390806ec73c1f6522251f90b3ed8f5440f289d561150f897aad7b7"
            and code == "E065"
            and set(names) == {
                archived_name,
                archived_name + " BELAGAVI"
            }
            and name == archived_name + " BELAGAVI"
            and course in {
                "BM", "CA", "CH", "CS",
                "EC", "EE", "ME"
            }
        ):

            exact = [
                row for row in recent
                if norm(row["college"]) == name
                and norm(row["branch"]) == branch
                and norm(row.get("source_branch_code")) == course
                and set(row["recovered_course_codes"]) == {course}
            ]

            if len(exact) == 1:
                return "EXACT_IDENTITY_CANDIDATE", exact, names

        # Existing archived hyphen-spacing rule follows.

        layout_names = {
            re.sub(r"\s*-\s*", "-", n)
            for n in names
        }

        if (
            exam == "COMEDK"
            and known_source_scope
            and latest_year == year
            and len(layout_names) == 1
            and name in names
            and course
        ):
            exact = [
                row for row in recent
                if norm(row["college"]) == name
                and norm(row["branch"]) == branch
                and norm(row.get("source_branch_code")) == course
                and len(row["recovered_course_codes"]) <= 1
            ]

            if len(exact) == 1:
                return "EXACT_IDENTITY_CANDIDATE", exact, names

        return "AMBIGUOUS_CAMPUS", [], names

    if name not in names:

        return "CAMPUS_NAME_CHANGE", [], names

    matches = [
        row for row in recent
        if norm(row["branch"]) == branch
    ]

    if not matches:

        return "NEW_OR_CHANGED_BRANCH", [], names

    if course:

        verified_code_matches = [
            row for row in matches
            if course in {
                norm(row.get("source_branch_code")),
                *map(
                    norm,
                    row["recovered_course_codes"]
                )
            }
        ]

        if verified_code_matches:

            matches = verified_code_matches

        elif any(
            row.get("source_branch_code")
            or row["recovered_course_codes"]
            or row["proposed_kea_codes"]
            for row in matches
        ):

            return "COURSE_CODE_REVIEW", [], names

        else:

            return "COURSE_CODE_UNCONFIRMED", [], names

    if len(matches) != 1:

        return "AMBIGUOUS_PROGRAMME", [], names

    selected = matches[0]

    if len(selected["recovered_course_codes"]) > 1:

        return "HISTORICAL_CODE_CONFLICT", [], names

    return "EXACT_IDENTITY_CANDIDATE", matches, names

def validate(rows, summary):

    data, colleges, checksum = registry()

    exam = summary["exam"]
    year = int(summary["year"])
    round_no = int(summary["round_no"])
    quota = summary["quota"]
    digest = summary["pdf_sha256"]

    expected_scope = (
        exam, year, round_no, quota
    )

    known_sources = [
        row for row in data["sources"]
        if digest in row["pdf_hashes"]
    ]

    source_scope_match = any(
        (
            row["exam"],
            row["year"],
            row["round"],
            row["quota"]
        ) == expected_scope
        for row in known_sources
    )

    errors = Counter()
    examples = []
    grouped = defaultdict(list)
    duplicate_keys = set()

    def record_error(reason, row=None):

        errors[reason] += 1

        if len(examples) < 50:

            examples.append({
                "reason": reason,
                "college_code": (
                    row.get("college_code")
                    if row else None
                ),
                "branch": (
                    row.get("branch")
                    if row else None
                ),
                "source_page": (
                    row.get("source_page")
                    if row else None
                )
            })

    if known_sources and not source_scope_match:
        record_error("KNOWN_PDF_SCOPE_MISMATCH")

    if len(rows) != summary["records"]:
        record_error("RECORD_COUNT_MISMATCH")

    if not rows:
        record_error("EMPTY_EXTRACTION")

    for row in rows:

        try:

            scope = (
                row["exam"],
                int(row["year"]),
                int(row["round"]),
                row["quota"]
            )

            if (
                scope != expected_scope
                or row["source_sha256"] != digest
            ):
                record_error("ROW_SCOPE_MISMATCH", row)
                continue

            rank = Decimal(str(row["closing_rank"]))

            if not rank.is_finite() or rank <= 0:
                raise ValueError("Invalid rank")

            if exam == "COMEDK":
                if rank != rank.to_integral_value():
                    raise ValueError("Fractional COMEDK rank")

            elif rank.as_tuple().exponent < -6:
                raise ValueError("KCET rank precision exceeded")

            identity = programme_identity(row)

            if not (
                identity[0]
                and identity[1]
                and identity[3]
                and norm(row["category"])
            ):
                raise ValueError("Incomplete identity")

            key = (
                *identity,
                norm(row["category"])
            )

            if key in duplicate_keys:
                record_error("DUPLICATE_CUTOFF_KEY", row)

            duplicate_keys.add(key)
            grouped[identity].append(row)

        except (
            ValueError, KeyError,
            TypeError, InvalidOperation
        ):

            record_error("INVALID_CUTOFF_ROW", row)

    programme_counts = Counter()
    affected_records = Counter()
    review = []
    same_scope_compared = 0

    for identity, programme_rows in grouped.items():

        status, matches, names = compare_identity(
            exam, year, identity, colleges,
            known_source_scope=source_scope_match,
            known_document_sha256=digest
        )

        programme_counts[status] += 1
        affected_records[status] += len(programme_rows)

        if status != "EXACT_IDENTITY_CANDIDATE":

            if len(review) < 100:

                review.append({
                    "status": status,
                    "college_code": identity[0],
                    "college": identity[1],
                    "course_code": identity[2],
                    "branch": identity[3],
                    "records": len(programme_rows),
                    "historical_campus_names": names[:5]
                })

            continue

        historical = matches[0]

        # Compare ranks only within the identical
        # year, round, quota, category and candidate
        # programme identity.

        if historical["year"] != year:
            continue

        pid = historical["internal_programme_id"]

        previous = defaultdict(set)

        for rnd, q, category, rank, slot in (
            data["ranks"].get(pid, [])
        ):

            if rnd == round_no and q == quota:

                previous[category].add(
                    Decimal(rank)
                )

        for row in programme_rows:

            old = previous.get(row["category"])

            if not old:
                if source_scope_match:
                    record_error("ARCHIVED_SCOPE_RANK_MISSING", row)
                continue

            same_scope_compared += 1

            if len(old) != 1:

                record_error(
                    "HISTORICAL_RANK_CONFLICT",
                    row
                )

            elif Decimal(
                str(row["closing_rank"])
            ) not in old:

                record_error(
                    "SAME_SCOPE_RANK_CHANGE",
                    row
                )

    technical_pass = (
        summary.get("technical_validation") == "PASS"
        and summary.get(
            "independent_cell_verification", {}
        ).get("status") == "PASS"
        and summary.get(
            "numeric_reconciliation", {}
        ).get("status") == "PASS"
    )

    if not technical_pass:
        record_error("TECHNICAL_VALIDATION_NOT_PASSED")

    exceptions = sum(
        count for status, count in programme_counts.items()
        if status != "EXACT_IDENTITY_CANDIDATE"
    )

    return {
        "version": VERSION,
        "validation_revision": VALIDATION_REVISION,
        "registry_sha256": checksum,

        "status": (
            "VALIDATION_REVIEW_REQUIRED" if errors
            else "IDENTITY_REVIEW_REQUIRED" if exceptions
            else "READY_FOR_SOURCE_AUTHORIZATION"
        ),

        "records_examined": len(rows),
        "programme_count": len(grouped),

        "programme_status_counts": dict(
            programme_counts
        ),

        "affected_record_counts": dict(
            affected_records
        ),

        "identity_exception_programmes": exceptions,

        "same_scope_rank_comparisons":
            same_scope_compared,

        "source_status": (
            "KNOWN_ARCHIVED_PDF"
            if source_scope_match
            else "KNOWN_PDF_SCOPE_MISMATCH"
            if known_sources
            else "NEW_SOURCE_AUTHENTICITY_PENDING"
        ),

        "validation_errors": dict(errors),
        "validation_examples": examples,
        "identity_review_examples": review,

        "examples_truncated": (
            exceptions > len(review)
            or sum(errors.values()) > len(examples)
        ),

        "category_fallback": False,
        "round_fallback": False,

        "source_authorized": False,
        "cross_year_equivalence_approved": False,
        "production_approved": False,
        "predictions_updated": False
    }
