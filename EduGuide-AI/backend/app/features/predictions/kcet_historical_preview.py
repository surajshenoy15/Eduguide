
from decimal import Decimal, InvalidOperation

VERSION = "kcet-historical-preview-v1"

GENERAL_CATEGORIES = frozenset(
    '''
    1G 1K 1R 2AG 2AK 2AR 2BG 2BK 2BR
    3AG 3AK 3AR 3BG 3BK 3BR GM GMK GMR
    SCG SCK SCR STG STK STR
    '''.split()
)

def parse_rank(value):

    if isinstance(value, bool):
        raise ValueError("Invalid rank")

    try:
        rank = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("Invalid rank")

    if not rank.is_finite():
        raise ValueError("Invalid rank")

    if not Decimal(1) <= rank <= Decimal(5000000):
        raise ValueError("Rank outside supported range")

    if -rank.normalize().as_tuple().exponent > 6:
        raise ValueError("Unsupported decimal precision")

    return rank


def build_index(records):

    index = {}
    seen = set()

    for row in records:

        if row["exam"] != "KCET":
            raise ValueError("Incorrect examination")

        if row["observed_year"] != 2025:
            raise ValueError("Incorrect historical year")

        if row["quota"] != "GENERAL":
            raise ValueError("Unsupported quota")

        if row["category"] not in GENERAL_CATEGORIES:
            raise ValueError("Unsupported category")

        if type(row["round"]) is not int:
            raise ValueError("Invalid round")

        if row["round"] not in (1, 2, 3):
            raise ValueError("Invalid round")

        if row["production_approved"]:
            raise ValueError("Expected preview data")

        key = (
            row["programme_id"],
            row["category"],
            row["round"]
        )

        if key in seen:
            raise ValueError("Duplicate programme record")

        seen.add(key)

        rank = parse_rank(row["closing_rank"])

        group = (row["category"], row["round"])

        index.setdefault(group, []).append(
            (rank, dict(row))
        )

    return index


def recommend(
    index,
    *,
    rank,
    category,
    round_no,
    branch_search=None,
    limit=40
):

    student_rank = parse_rank(rank)

    category = str(category).strip().upper()

    if category not in GENERAL_CATEGORIES:
        raise ValueError("Unsupported category")

    if type(round_no) is not int or round_no not in (1, 2, 3):
        raise ValueError("Unsupported round")

    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Invalid result limit")

    query = (branch_search or "").strip().casefold()

    matches = []

    for closing_rank, row in index.get(
        (category, round_no), []
    ):

        if query and query not in row["branch"].casefold():
            continue

        within = student_rank <= closing_rank

        distance = abs(
            student_rank - closing_rank
        )

        result = dict(row)

        result.update({
            "student_rank": format(student_rank, "f"),
            "historical_fit": (
                "WITHIN_OBSERVED_CUTOFF"
                if within
                else "ABOVE_OBSERVED_CUTOFF"
            ),
            "rank_difference": format(
                closing_rank - student_rank, "f"
            ),
            "admission_probability": None,
            "eligibility_confirmed": False,
            "seat_availability_confirmed": False,
            "production_approved": False
        })

        matches.append((
            not within,
            distance,
            row["programme_id"],
            result
        ))

    matches.sort(
        key=lambda item: item[:3]
    )

    return {
        "engine_version": VERSION,
        "mode": "HISTORICAL_PREVIEW_ONLY",
        "observed_year": 2025,
        "category": category,
        "round": round_no,
        "total_matches": len(matches),
        "within_observed_cutoff": sum(
            not item[0] for item in matches
        ),
        "results": [
            item[3] for item in matches[:limit]
        ],
        "disclaimer": (
            "Historical cutoff comparison only. "
            "Admission, eligibility and seat availability "
            "are not guaranteed."
        )
    }
