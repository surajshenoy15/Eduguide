"""Extra facts about a college for the report and Compare: NIRF, placements, fees, seats and demand.

Every fact carries its year and source, and one we don't hold is left out rather than guessed. These facts
never change a prediction, an order or a group.
"""
import gzip
import json
import re
from functools import lru_cache
from pathlib import Path
from statistics import median

from .college_intelligence import catalogue_indexes, lexical

NIRF_URL = "https://www.nirfindia.org/Rankings/2025/EngineeringRanking.html"
# NIRF India Rankings 2025, Engineering. Below 100 NIRF publishes bands, not exact ranks.
_NIRF = [(re.compile(pattern, re.I), band) for pattern, band in (
    (r"RAMAIAH INSTITUTE OF TECHNOLOGY", "Top 100"),
    (r"^R\.? ?V\.? COLLEGE OF ENGINEERING", "101 to 150"),
    (r"^P\.? ?E\.? ?S\.? UNIVERSITY", "101 to 150"),
    (r"SIDDAGANGA INSTITUTE OF TECHNOLOGY", "101 to 150"),
    (r"^B\.? ?M\.? ?S\.? COLLEGE OF ENGINEERING", "151 to 200"),
    (r"^(THE )?NATIONAL INSTITUTE OF ENGINEERING", "151 to 200"),
    (r"K\.? ?L\.? ?E\.? TECHNOLOGICAL UNIVERSITY", "151 to 200"),
    (r"^B\.? ?M\.? ?S\.? INSTITUTE OF TECHNOLOGY", "201 to 300"),
    (r"^DAYANANDA SAGAR COLLEGE OF ENGINEERING", "201 to 300"),
    (r"^P\.? ?E\.? ?S\.? COLLEGE OF ENGINEERING", "201 to 300"),
    (r"J\.? ?S\.? ?S\.? SCIENCE (AND|&) TECHNOLOGY UNIVERSITY", "201 to 300"),
    (r"^PRESIDENCY UNIVERSITY", "201 to 300"),
    (r"^REVA UNIVERSITY", "201 to 300"),
)]
# Separate campuses that file on their own, so the main campus's figures don't describe them.
_OTHER_CAMPUS = re.compile(r"CAMBRIDGE.*NORTH CAMPUS|K\.? ?L\.? ?E\.? TECHNOLOGICAL.*BELAGAVI CAMPUS", re.I)
_HERE = Path(__file__)


def _plain(name) -> str:
    return " ".join(str(name or "").split())


@lru_cache(maxsize=1)
def _placements():
    data = json.loads(_HERE.with_name("placement_evidence_v1.json").read_text(encoding="utf-8"))
    return [(re.compile(row["match"], re.I), row) for row in data["colleges"]]


@lru_cache(maxsize=1)
def _demand():
    """{(exam, code): (top %, typical rank)} from 2025 General Merit Round 1 closing ranks.

    A college's typical rank is the median of its three most sought-after branches, so one small niche
    seat can't make it look more popular than it is.
    """
    data = json.loads(gzip.decompress(_HERE.with_name("historical_preview_data_v1.json.gz").read_bytes()))
    out = {}
    for exam in ("KCET", "COMEDK"):
        ranks, names = {}, {}
        for row in data[exam]:
            if row["round"] == 1 and row["category"] == "GM" and row.get("quota", "GENERAL") == "GENERAL":
                ranks.setdefault(row["college_code"], []).append(float(row["closing_rank"]))
                names[row["college_code"]] = row["college"]
        order = sorted((median(sorted(r)[:3]), code) for code, r in ranks.items())
        for position, (typical, code) in enumerate(order, 1):
            out[(exam, code)] = {"top_percent": max(1, round(100 * position / len(order))), "typical_rank": int(typical),
                                 "branches": len(ranks[code]), "name": names[code]}
    return out


def _same_college(a, b) -> bool:
    a, b = lexical(a), lexical(b)
    return a[:12] == b[:12]


def college_facts(exam: str, item: dict) -> dict:
    name, code = _plain(item.get("college")), str(item.get("college_code") or "").upper()
    facts = {}

    own_filing = not _OTHER_CAMPUS.search(name)
    band = next((band for pattern, band in _NIRF if own_filing and pattern.search(name)), None)
    if band:
        facts["nirf"] = {"band": band, "year": 2025, "url": NIRF_URL}

    row = next((row for pattern, row in _placements() if own_filing and pattern.search(name)), None)
    if row:
        placed, graduated = row.get("placed"), row.get("graduated")
        facts["placement"] = {"median_inr": row.get("median"), "year": row["year"], "source": row["source"], "url": row["url"],
                              "placed_percent": round(100 * placed / graduated) if placed and graduated else None,
                              "placed": placed}

    demand = _demand().get((exam, code))
    if demand and _same_college(demand["name"], name):
        facts["demand"] = {"top_percent": demand["top_percent"], "typical_rank": demand["typical_rank"], "year": 2025}
        facts["branches"] = demand["branches"]

    if exam == "COMEDK":
        fees, directory = catalogue_indexes()
        branch = str(item.get("source_branch_code") or item.get("branch_code") or "").upper()
        fee = fees.get((code, branch))
        if fee and _same_college(fee["college"], name):
            facts["fee"] = {"annual_inr": fee["listed_annual_fee_inr"], "year": fee["year"], "url": fee["source_url"]}
            facts["seats"] = {"total": fee["total_seats"], "year": fee["year"]}
        place = directory.get(code)
        if place and _same_college(place["college"], name) and str(place.get("reported_website") or "").startswith("https://"):
            facts["page"] = place["reported_website"]
    if "AUTONOMOUS" in name.upper():
        facts["autonomous"] = True
    return facts
