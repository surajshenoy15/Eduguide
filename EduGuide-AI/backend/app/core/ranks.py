
"""Exact admission rank validation and serialization."""
import re

from decimal import Decimal

MAX_RANK = Decimal("5000000")


def validate_student_rank(value, exam):

    # JSON integer ranks remain backward compatible.
    # Fractional ranks must arrive as exact strings.

    if isinstance(value, bool):
        raise ValueError("Boolean is not a valid rank")

    if not isinstance(value, (str, int, Decimal)):
        raise ValueError(
            "Use an integer or an exact decimal rank string"
        )

    raw = str(value).strip()

    if not re.fullmatch(
        r"[0-9]{1,7}(?:\.[0-9]{1,6})?", raw
    ):
        raise ValueError(
            "Rank must be positive with at most six decimal places"
        )

    number = Decimal(raw)

    if not Decimal(1) <= number <= MAX_RANK:
        raise ValueError("Rank outside supported range")

    if exam not in {"KCET", "COMEDK"}:
        raise ValueError("Unsupported examination")

    if exam == "COMEDK" and number % 1:
        raise ValueError("COMEDK rank must be an integer")

    return number


def rank_text(value):

    number = Decimal(str(value))

    if not number.is_finite():
        raise ValueError("Non-finite rank")

    output = format(number, "f")

    if "." in output:
        output = output.rstrip("0").rstrip(".")

    return output


def formatted_rank(value):

    whole, separator, fraction = rank_text(value).partition(".")

    result = format(int(whole), ",")

    return result + separator + fraction
