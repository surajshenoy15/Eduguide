
"""Experimental evidence enrichment for admission forecasts."""

import json
import hashlib
import unicodedata

from pathlib import Path
from functools import lru_cache
from datetime import datetime, timezone

from app.core.config import get_settings

from app.features.career.branch_discovery import PATHWAYS

from app.features.career.notifications import prepare_updates

CATALOGUE_HASH = (
    "742f5d7e7f98e5b6d41dbf80778499470da2e653853134398ee908f0cf02c5f5"
)


def lexical(value):

    value = unicodedata.normalize(
        "NFKC",str(value or "")
    ).casefold()

    value = value.replace("&"," and ")

    return "".join(
        x for x in value if x.isalnum()
    )


@lru_cache(maxsize=1)
def catalogue_indexes():

    path = Path(__file__).with_name(
        "college_evidence_v1.json"
    )

    raw = path.read_bytes()

    if hashlib.sha256(raw).hexdigest() != CATALOGUE_HASH:
        raise RuntimeError("College evidence checksum mismatch")

    data = json.loads(raw)

    assert data["production_approved"] is False

    fees = {}

    for row in data["comedk_2026_programmes"]:

        assert row["year"] == 2026
        assert row["exam"] == "COMEDK"

        key = (
            row["college_code"].upper(),
            row["branch_code"].upper()
        )

        assert key not in fees

        fees[key] = row

    assert len(fees) == 1064

    directory = {
        row["college_code"].upper(): row
        for row in data["comedk_directory"]
    }

    assert len(directory) == 157

    return fees,directory


def college_evidence(item, exam, year):

    result = {
        "fee_evidence":None,
        "seat_evidence":None,
        "college_directory_evidence":None,
        "placement_median_salary":None,
        "placement_percentage":None,
        "current_vacancies":None,
        "fee_status":"NO_COMPARABLE_FEE_EVIDENCE"
    }

    observations = (
        item.get("historical_observations", [])
        + item.get("current_year_observations", [])
    )

    # Never attach a newer fee document to an
    # earlier historical evaluation.

    if (
        exam != "COMEDK"
        or year < 2026
        or not any(
            x["year"] == 2026 for x in observations
        )
    ):
        return result

    fees,directory = catalogue_indexes()

    code = str(
        item.get("college_code") or ""
    ).upper()

    branch = str(
        item.get("source_branch_code") or ""
    ).upper()

    college = directory.get(code)

    if (
        college
        and lexical(college["college"])
            == lexical(item["college"])
    ):

        result["college_directory_evidence"] = {
            "reported_region":college["reported_region"],
            "source_url":college["source_url"],
            "retrieved_at":college["retrieved_at"],
            "campus_boundary_verified":False
        }

    fee = fees.get((code,branch))

    if not fee:
        return result

    # Same-year exact identity only. No fuzzy
    # names or cross-examination matching.

    if (
        lexical(item["college"]) != lexical(fee["college"])
        or lexical(item["branch"]) != lexical(fee["branch"])
    ):
        return result

    result["fee_status"] = "PUBLISHED_2026_REFERENCE"

    result["fee_evidence"] = {
        "year":2026,
        "listed_annual_fee_inr":
            fee["listed_annual_fee_inr"],
        "annual_tuition_inr":
            fee["annual_tuition_inr"],
        "annual_other_fee_inr":
            fee["annual_other_fee_inr"],
        "published_on":fee["published_on"],
        "source_url":fee["source_url"],
        "source_sha256":fee["source_sha256"],
        "source_page":fee["source_page"],
        "independent_numeric_cell_verification":True,
        "additional_charges_possible":True,
        "future_fee_guaranteed":False
    }

    result["seat_evidence"] = {
        "year":2026,
        "total_seats":fee["total_seats"],
        "GM_seats":fee["GM_seats"],
        "KKR_seats":fee["KKR_seats"],
        "document_stage":fee["document_stage"],
        "source_url":fee["source_url"],
        "source_page":fee["source_page"],
        "current_vacancies":None
    }

    return result


def career_domains(item, selected):

    family = item.get("career_family")

    pathway = PATHWAYS.get(family,{})

    domains = set(
        pathway.get("interests",[])
    )

    # Explicit academic mapping, not a
    # statistical labour-market inference.

    domains.discard("Sustainability")

    if family in {"ELECTRICAL","MECHANICAL"}:
        domains.add("Renewable Energy")

    if family == "INFRASTRUCTURE":
        domains.add("Infrastructure")

    if selected:

        selected = set(selected)

        if "Sustainability" in selected:

            selected.update({
                "Renewable Energy",
                "Infrastructure"
            })

        domains.intersection_update(selected)

    return domains


def make_enricher(
    snapshot=None,
    annual_budget=None,
    clock=None
):

    if not get_settings().candidate_runtime:
        raise ValueError("Experimental intelligence is disabled")

    if annual_budget is not None:

        if (
            type(annual_budget) is not int
            or not 1 <= annual_budget <= 10000000
        ):
            raise ValueError("Invalid annual budget in INR")

    clock = clock or datetime.now(timezone.utc)

    updates = []
    career_status = "NO_SNAPSHOT"

    if snapshot is not None:

        try:

            updates = prepare_updates(snapshot,clock)

            career_status = (
                "EVIDENCE_AVAILABLE"
                if updates else "NO_ELIGIBLE_EVIDENCE"
            )

        except (ValueError,KeyError,TypeError):

            career_status = "INVALID_OR_STALE_SNAPSHOT"

    def enrich(items, exam, year, interests):

        results = []

        unknown = 0
        exceeds = 0
        with_fees = 0

        for original in items:

            item = {
                **original,
                **college_evidence(original,exam,year)
            }

            fee = item["fee_evidence"]

            if fee is not None:
                with_fees += 1

            if annual_budget is not None:

                if fee is None:

                    unknown += 1
                    continue

                if (
                    fee["listed_annual_fee_inr"]
                    > annual_budget
                ):

                    exceeds += 1
                    continue

                item["budget_status"] = (
                    "WITHIN_HISTORICAL_LISTED_FEE"
                )

            else:

                item["budget_status"] = "NOT_FILTERED"

            domains = career_domains(
                item,interests
            )

            item["career_evidence"] = [
                {
                    "title":row["title"],
                    "provider":row["provider"],
                    "source_url":row["source_url"],
                    "source_date":row["source_date"],
                    "kind":row["kind"],
                    "domains":sorted(
                        domains.intersection(row["domains"])
                    ),
                    "verification":"SOURCE_METADATA_ONLY"
                }
                for row in updates
                if domains.intersection(row["domains"])
            ][:3]

            item["career_growth_forecast"] = None

            results.append(item)

        return results,{
            "college_intelligence_enabled":True,
            "catalogue_sha256":CATALOGUE_HASH,
            "programmes_with_fee_evidence":with_fees,
            "budget_filter_applied":annual_budget is not None,
            "annual_budget_inr":annual_budget,
            "budget_basis":"PUBLISHED_2026_LISTED_FEES_ONLY",
            "excluded_unknown_fee":unknown,
            "excluded_above_budget":exceeds,
            "career_evidence_status":career_status,
            "eligible_career_evidence":len(updates),
            "placement_data_available":False,
            "production_approved":False
        }

    return enrich


def current_enricher(annual_budget=None):

    from redis.exceptions import RedisError

    from app.features.career.pipeline import (
        redis_client,
        latest_snapshot
    )

    snapshot = None

    client = None

    try:

        client = redis_client()

        cached = latest_snapshot(client)

        if cached:
            snapshot = cached["snapshot"]

    except RedisError:

        pass

    finally:

        if client is not None:
            client.close()

    return make_enricher(
        snapshot=snapshot,
        annual_budget=annual_budget
    )
