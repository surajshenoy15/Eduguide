
"""Dynamic experimental cutoff forecasts.

Reads historical candidates and verified uploaded PDF versions.
No LLM, external API, payment or production publication.
"""

import unicodedata
from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from statistics import median

from sqlalchemy import select

from app.core.models import (
    CandidateAdmissionSource,
    CandidateAdmissionRecord,
    AdmissionSource,
    DataImport,
    AuditLog
)

from app.core.admission_scope import allowed_categories
from app.core.ranks import validate_student_rank, rank_text

from app.features.career.branch_discovery import (
    classify_branch, assess_branch
)

from app.features.predictions.college_location import (
    filter_programmes
)

VERSION = "dynamic-cutoff-forecast-v2"


def normalize(value):

    return " ".join(
        unicodedata.normalize(
            "NFC", str(value or "")
        ).upper().split()
    )


def identity(row):

    # Deliberately conservative matching.
    # No fuzzy cross-year programme equivalence.

    return (
        normalize(row["college_code"]),
        normalize(row["college"]),
        normalize(row["branch"]),
        normalize(
            row.get("source_branch_code")
            or row.get("branch_code")
        )
    )


def valid_request(
    exam, year, round_no, as_of_round, quota, category
):

    if exam not in {"KCET", "COMEDK"}:
        raise ValueError("Invalid examination")

    if not 2023 <= year <= date.today().year + 2:
        raise ValueError("Unsupported target year")

    maximum = 4 if exam == "COMEDK" else 3

    if not 1 <= round_no <= maximum:
        raise ValueError("Invalid target round")

    if not 0 <= as_of_round < round_no:
        raise ValueError(
            "Only completed earlier rounds can be used"
        )

    categories = set(
        allowed_categories(exam, min(year, 2026), quota)
    )

    if year > 2026:
        categories.update(
            allowed_categories(exam, 2025, quota)
        )

    if category not in categories:
        raise ValueError("Unsupported category or quota")


def eligible_period(year, rnd, target, as_of):

    return year < target or (
        year == target and rnd <= as_of
    )


def eligible_stage(stage, year, target):

    stage = str(stage or "").upper()

    # Mock allotments are rehearsals, and replaced lists have a newer copy.
    if "MOCK" in stage or stage.startswith("REPLACED"):
        return False

    # Provisional allotment lists are what KEA publishes for each round, so they count.
    return True


def insert_rank(records, key, rank):

    if not all(key[:3]):
        raise ValueError("Incomplete programme identity")

    if key in records:
        raise ValueError("Duplicate programme identity")

    records[key] = rank


def load_versions(db, exam, target, as_of, quota, category):
    from .data_cache import memo
    return memo(("versions", exam, target, as_of, quota, category),
                lambda: _load_versions(db, exam, target, as_of, quota, category), copy_result=True)


def _load_versions(
    db, exam, target, as_of, quota, category
):

    versions = defaultdict(list)
    excluded = []

    historical = db.scalars(
        select(CandidateAdmissionSource).where(
            CandidateAdmissionSource.exam == exam,
            CandidateAdmissionSource.quota == quota,
            CandidateAdmissionSource.year <= target
        )
    ).all()

    selected = {}

    for src in historical:

        if not eligible_period(
            src.year, src.round_no, target, as_of
        ):
            continue

        if not eligible_stage(
            src.document_stage, src.year, target
        ):
            excluded.append({
                "source": src.slot,
                "reason": "DOCUMENT_STAGE_EXCLUDED"
            })
            continue

        selected[src.slot] = {
            "source": src.slot,
            "digest": src.csv_sha256,
            "digest_type": "CSV_SHA256",
            "kind": "HISTORICAL_CANDIDATE",
            "year": src.year,
            "round": src.round_no,
            "document_stage": src.document_stage,
            "records": {},
            "valid": True
        }

    if selected:

        rows = db.scalars(
            select(CandidateAdmissionRecord).where(
                CandidateAdmissionRecord.slot.in_(selected),
                CandidateAdmissionRecord.category == category
            )
        )

        for record in rows:

            entry = selected[record.slot]

            item = record.payload
            reference = item["reference"]
            info = item["identity"]

            if reference.get("scope") == "NON_ENGINEERING_REVIEW":
                continue

            # Limit V1 to mapped engineering pathways.

            if not classify_branch(info["branch"]):
                continue

            try:

                key = identity(info)

                rank = validate_student_rank(
                    record.closing_rank, exam
                )

                insert_rank(entry["records"], key, rank)

            except ValueError:

                entry["valid"] = False

    for entry in selected.values():

        if not entry["valid"]:

            excluded.append({
                "source": entry["source"],
                "reason": "INVALID_HISTORICAL_IDENTITIES"
            })

            continue

        versions[
            (entry["year"], entry["round"])
        ].append(entry)

    # V6.0.3 release governance.
    # Staged uploads are not authorized forecast evidence.
    # Keep the existing historical candidate inventory
    # separate from unapproved administrator uploads.

    staged = db.execute(
        select(
            AdmissionSource.id,
            AdmissionSource.year,
            AdmissionSource.round
        )
        .where(
            AdmissionSource.exam == exam,
            AdmissionSource.quota == quota,
            AdmissionSource.year <= target,
            AdmissionSource.status.in_([
                "pdf_candidate",
                "pdf_needs_review"
            ])
        )
    ).all()

    for source_id, source_year, source_round in staged:

        try:
            rnd = int(source_round.removeprefix("Round "))
        except (ValueError, AttributeError):
            continue

        if eligible_period(
            source_year, rnd, target, as_of
        ):

            excluded.append({
                "source": source_id,
                "reason": "PDF_RELEASE_AUTHORIZATION_REQUIRED"
            })

    return versions, excluded


def resolve_versions(versions):

    resolved = {}
    conflicts = []

    for period, entries in sorted(versions.items()):

        first = entries[0]["records"]

        # Equivalent versions may coexist.
        # Conflicting versions must not be silently chosen.

        if any(
            item["records"] != first
            for item in entries[1:]
        ):

            conflicts.append({
                "year": period[0],
                "round": period[1],
                "sources": [
                    item["source"] for item in entries
                ],
                "reason": "CONFLICTING_SOURCE_VERSIONS"
            })

            continue

        resolved[period] = {
            "records": first,
            "sources": [
                {
                    k: v
                    for k, v in item.items()
                    if k not in {"records", "valid"}
                }
                for item in entries
            ]
        }

    return resolved, conflicts


def estimate_programme(
    key, resolved, year, round_no, as_of_round, model=None
):

    history = []

    for (yr, rnd), item in sorted(resolved.items()):

        if yr >= year or rnd != round_no:
            continue

        if key in item["records"]:

            history.append((
                yr,
                item["records"][key]
            ))

    current = []

    for (yr, rnd), item in sorted(resolved.items()):

        if yr != year or rnd > as_of_round:
            continue

        if key in item["records"]:

            current.append((
                rnd,
                item["records"][key]
            ))

    estimate = None
    baseline = None
    pairs = []

    method = "INSUFFICIENT_COMPARABLE_HISTORY"

    if len(history) >= 2:

        baseline = median([
            rank for _, rank in history
        ])

        estimate = baseline

        method = "HISTORICAL_SAME_ROUND_MEDIAN"

    if current:

        latest_round, current_rank = current[-1]

        for historical_year, final_rank in history:

            earlier = resolved.get(
                (historical_year, latest_round)
            )

            if earlier and key in earlier["records"]:

                prior = earlier["records"][key]

                pairs.append({
                    "year": historical_year,
                    "earlier_rank": rank_text(prior),
                    "target_rank": rank_text(final_rank),
                    "ratio": final_rank / prior
                })

        if len(pairs) >= 2:

            movement = median([
                pair["ratio"] for pair in pairs
            ])

            estimate = current_rank * movement

            method = "CURRENT_ROUND_ADJUSTED_MEDIAN"

        elif not history:

            method = "CURRENT_ROUND_ONLY_NO_FORECAST"

    low = high = None
    if model is not None:
        # Round-aware model: links the programme across years and learns from past errors.
        from .round_model import forecast, history as linked_history, link_key
        linked = linked_history(model["periods"], link_key(key))
        if linked:
            result = forecast(linked, year, round_no, model["exam"], model["model"])
            if result:
                estimate, low, high = Decimal(result["estimate"]), result["low"], result["high"]
                method = "ROUND_AWARE_IN_SEASON" if result["mode"] == "in" else "ROUND_AWARE_FORECAST"
                pairs = [] if result["mode"] != "in" else [None]
            seen = {yr for (yr, rnd) in linked if rnd == round_no and yr < year}
            if len(seen) > len(history):
                # Earlier years spelt the branch differently; show them too.
                history = sorted((yr, Decimal(str(linked[(yr, round_no)]))) for yr in seen)

    if estimate is not None:

        estimate = max(
            Decimal(1),
            min(Decimal(5000000), estimate)
        )

        estimate = estimate.quantize(
            Decimal("1"),
            rounding=ROUND_HALF_UP
        )

    return {
        "college_code": key[0],
        "college": key[1],
        "branch": key[2],
        "source_branch_code": key[3] or None,
        "historical_observations": [
            {
                "year": yr,
                "round": round_no,
                "closing_rank": rank_text(rank),
                "sources": resolved.get((yr, round_no), {}).get("sources", [])
            }
            for yr, rank in history
        ],
        "current_year_observations": [
            {
                "year": year,
                "round": rnd,
                "closing_rank": rank_text(rank),
                "sources": resolved[(year, rnd)]["sources"]
            }
            for rnd, rank in current
        ],
        "historical_baseline": (
            rank_text(baseline)
            if baseline is not None else None
        ),
        "experimental_estimate": (
            rank_text(estimate)
            if estimate is not None else None
        ),
        # Likely range: past forecasts like this one landed inside it about 80% of the time.
        "estimate_low": low,
        "estimate_high": high,
        "historical_year_count": len(history),
        "paired_round_year_count": len([p for p in pairs if p]),
        "method": method,
        "admission_probability": None,
        "cross_year_identity_approved": False
    }


def preview(
    db, exam, year, round_no,
    as_of_round, quota, category, limit=100,
    location="Any", rank=None, interests=None,
    intelligence_enricher=None
):

    exam = exam.upper().strip()
    quota = quota.upper().strip()
    category = category.upper().strip()

    valid_request(
        exam, year, round_no,
        as_of_round, quota, category
    )

    # EG_COMPLETE_RESULTS_V611
    # Existing bounded preview APIs retain their limit.
    # Only the trusted internal student enricher may
    # request an unrestricted result set.

    if limit is None:
        if intelligence_enricher is None:
            raise ValueError("Unbounded preview is not permitted")
    elif not 1 <= limit <= 200:
        raise ValueError("Invalid result limit")

    versions, excluded = load_versions(
        db, exam, year, as_of_round,
        quota, category
    )

    resolved, conflicts = resolve_versions(versions)

    keys = set()

    for (yr, rnd), item in resolved.items():

        if (
            (yr < year and rnd == round_no)
            or (yr == year and rnd <= as_of_round)
        ):
            keys.update(item["records"])

    from .round_model import current_model, index_periods, link_key
    periods = index_periods(resolved)
    model = {"exam": exam, "periods": periods, "model": current_model(db, exam, quota)}

    # One programme, one row: when a branch was spelt differently in earlier years, keep only the
    # newest spelling. Programmes that share a link in one list stay separate (see index_periods).
    newest = {}
    for (yr, rnd), item in sorted(resolved.items()):
        for key in item["records"]:
            link = link_key(key)
            if link in periods.get((yr, rnd), {}):
                newest[link] = key
    keys = {key for key in keys if newest.get(link_key(key), key) == key}

    items = [
        estimate_programme(
            key, resolved, year, round_no, as_of_round, model
        )
        for key in sorted(keys)
    ]

    total_before_location = len(items)

    items, location_info = filter_programmes(
        items, location
    )

    student_rank = (
        validate_student_rank(rank, exam)
        if rank is not None else None
    )

    for item in items:

        item.update(
            assess_branch(
                item["branch"], interests or []
            )
        )

        estimate = item["experimental_estimate"]

        item["forecast_fit"] = None
        item["forecast_rank_margin"] = None

        if student_rank is not None and estimate is not None:

            cutoff = Decimal(estimate)

            item["forecast_fit"] = (
                "WITHIN_EXPERIMENTAL_ESTIMATE"
                if student_rank <= cutoff
                else "ABOVE_EXPERIMENTAL_ESTIMATE"
            )

            item["forecast_rank_margin"] = rank_text(
                cutoff - student_rank
            )

    intelligence_info = {
        "college_intelligence_enabled": False,
        "budget_filter_applied": False
    }

    if intelligence_enricher is not None:

        items, intelligence_info = intelligence_enricher(
            items, exam, year, interests or []
        )

    def fit_order(item):

        return {
            "WITHIN_EXPERIMENTAL_ESTIMATE": 0,
            "ABOVE_EXPERIMENTAL_ESTIMATE": 1,
            None: 2
        }[item["forecast_fit"]]

    items.sort(key=lambda item: (
        fit_order(item),
        item["experimental_estimate"] is None,
        -item["interest_score"],
        -item["historical_year_count"],
        item["college"],
        item["branch"],
        item["source_branch_code"] or ""
    ))

    return {
        "version": VERSION,
        "forecast_model": model["model"].get("version", "round-aware defaults"),
        "exam": exam,
        "target_year": year,
        "target_round": round_no,
        "as_of_round": as_of_round,
        "quota": quota,
        "category": category,
        "source_periods": len(resolved),
        "programmes_examined": len(items),
        "programmes_before_location_filter": total_before_location,
        "location_filter": location_info,
        "student_rank": (
            rank_text(student_rank)
            if student_rank is not None else None
        ),
        "interests": list(interests or []),
        **intelligence_info,
        "programmes_with_estimates": sum(
            x["experimental_estimate"] is not None
            for x in items
        ),
        "current_round_adjusted": sum(
            x["method"] == "CURRENT_ROUND_ADJUSTED_MEDIAN"
            for x in items
        ),
        "conflicting_versions": conflicts,
        "excluded_sources": excluded,
        "results": (
            items if limit is None else items[:limit]
        ),
        "refresh_strategy": "READ_LATEST_DATABASE_VERSIONS",
        "preview_only": True,
        "production_approved": False,
        "admission_probability_available": False,
        "payment_allowed": False,
        "notice": (
            "Experimental estimates only. Cross-year identities, "
            "source authorization and forecast accuracy require "
            "validation before production use."
        )
    }
