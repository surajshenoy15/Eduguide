
"""Student-facing aliases, not official programme equivalence."""

import json
import unicodedata

from pathlib import Path

VERSION = "branch-catalogue-v1"

CATALOGUE = json.loads(
    Path(__file__).with_name(
        "branch_aliases_v1.json"
    ).read_text(encoding="utf-8")
)

assert CATALOGUE["version"] == VERSION


def normalize(value):

    return " ".join(
        unicodedata.normalize(
            "NFC", str(value or "")
        ).upper().split()
    )


def canonical_branch(value):

    key = normalize(value)

    # New or unverified names remain independent.
    # No fuzzy matching or automatic specialization merging.

    return CATALOGUE["aliases"].get(key, key)


def branch_label(value):

    key = normalize(value)

    if key in CATALOGUE["labels"]:
        return CATALOGUE["labels"][key]

    if key in CATALOGUE["unresolved"]:
        return key + " (source abbreviation)"

    return key


def is_reviewed(value):

    return normalize(value) in CATALOGUE["aliases"]


def matches_branch(prediction, original, selected):

    metadata = getattr(prediction, "result", None) or {}

    if metadata.get("branch_catalogue_version") == VERSION:
        return canonical_branch(original) == selected

    # Keep old drafts and report selections compatible.
    return normalize(original) == selected


# EG_BRANCH_LABELS_V619
from .branch_families import family_label as _family_label

_original_branch_label = branch_label


def branch_label(value):

    label = _family_label(value)

    if label is not None:
        return label

    return _original_branch_label(value)
