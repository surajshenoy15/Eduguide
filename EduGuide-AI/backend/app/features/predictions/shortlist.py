"""Paid-report-only shortlists and comparisons.

Snapshots stay in predictions.result JSON. Neither operation looks up a fresh
cutoff or recomputes admission guidance, preserving historic paid reports.
"""
import hashlib
from decimal import Decimal
import json

from fastapi import HTTPException

MAX_SAVED = 20
MAX_COMPARE = 3
MIN_COMPARE = 2
DISCLAIMER = (
    'These are historical cutoff comparisons, not guaranteed admission, '
    'seat allotment or measured probabilities. Verify the current round, '
    'eligibility and seat matrix with KEA or COMEDK.'
)


def programme_id(exam: str, item: dict) -> str | None:
    """Stable within a report, without storing client-controlled identifiers."""
    internal_id = item.get('internal_programme_id')
    if isinstance(internal_id, str) and len(internal_id) == 64:
        return internal_id
    college = str(item.get('college_code') or item.get('college') or '').strip().upper()
    branch = str(item.get('branch_code') or item.get('branch') or '').strip().upper()
    if not college or not branch:
        return None
    key = [str(exam).strip().upper(), college, branch,
           str(item.get('quota') or 'GENERAL').strip().upper()]
    return hashlib.sha256(json.dumps(key, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()[:24]


def programme_catalogue(prediction):
    result = prediction.result if isinstance(prediction.result, dict) else {}
    matches = result.get('recommendations') or []
    output = {}
    for raw in matches:
        if not isinstance(raw, dict):
            continue
        uid = programme_id(prediction.exam, raw)
        if uid and uid not in output:
            # Copy to prevent mutation of a paid snapshot when serializing.
            output[uid] = {**raw, 'programme_id': uid}
    return output


def saved_ids(prediction, catalogue=None):
    catalogue = catalogue if catalogue is not None else programme_catalogue(prediction)
    result = prediction.result if isinstance(prediction.result, dict) else {}
    saved = result.get('shortlist_programme_ids') or []
    if not isinstance(saved, list):
        return []
    return list(dict.fromkeys(i for i in saved if isinstance(i, str) and i in catalogue))[:MAX_SAVED]


def _display(prediction, raw):
    """Readable names and the Reach / Target / Safer band, shared with the PDF and the chatbot."""
    from app.features.reports.priority_report import describe_option
    try:
        option = describe_option(prediction, raw)
    except Exception:
        return None
    out = {k: (float(v) if isinstance(v, Decimal) else v) for k, v in option.items()}
    try:
        from .college_facts import college_facts
        out['facts'] = college_facts(prediction.exam, raw)
    except Exception:
        out['facts'] = {}       # extra facts never stop a paid report from opening
    return out


def view_result(prediction):
    """Decorate the API response only; legacy purchased snapshots remain valid."""
    result = prediction.result if isinstance(prediction.result, dict) else {}
    catalogue = programme_catalogue(prediction)
    recommendations = []
    for raw in result.get('recommendations') or []:
        if not isinstance(raw, dict):
            continue
        uid = programme_id(prediction.exam, raw)
        recommendations.append({**raw, 'programme_id': uid, 'display': _display(prediction, raw)})
    return {**result, 'recommendations': recommendations,
            'shortlist_programme_ids': saved_ids(prediction, catalogue)}


def validate_programme_ids(ids: list[str], catalogue: dict, *, compare=False):
    if len(ids) != len(set(ids)):
        raise HTTPException(422, 'Duplicate programme selections are not allowed')
    if compare:
        if not MIN_COMPARE <= len(ids) <= MAX_COMPARE:
            raise HTTPException(422, 'Select exactly 2 or 3 programmes to compare')
    elif len(ids) > MAX_SAVED:
        raise HTTPException(422, 'A report may contain at most 20 saved programmes')
    if any(uid not in catalogue for uid in ids):
        raise HTTPException(422, 'A selected programme does not belong to this purchased report')


def shortlist_response(prediction):
    catalogue = programme_catalogue(prediction)
    ids = saved_ids(prediction, catalogue)
    return {'prediction_id': prediction.id, 'programme_ids': ids,
            'items': [catalogue[uid] for uid in ids],
            'count': len(ids), 'limit': MAX_SAVED,
            'is_demo': bool((prediction.result or {}).get('is_demo')),
            'disclaimer': DISCLAIMER}


def comparison_response(prediction, ids: list[str]):
    catalogue = programme_catalogue(prediction)
    validate_programme_ids(ids, catalogue, compare=True)
    return {'prediction_id': prediction.id, 'programme_ids': ids,
            'programmes': [catalogue[uid] for uid in ids],
            'count': len(ids), 'is_demo': bool((prediction.result or {}).get('is_demo')),
            'unverified_fields': ['Placements', 'Seat availability'],
            'disclaimer': DISCLAIMER}
