import json
import hashlib

from pathlib import Path
from collections import Counter
from datetime import datetime, timezone
from time import perf_counter

from app.core.config import get_settings

from app.features.career.research_engine_v2 import (
    DOMAINS,
    FEEDS,
    BOARDS,
    relevant,
    self_test
)

from app.features.career.pipeline import collect_snapshot

from app.features.career.notifications import prepare_updates

assert get_settings().demo

assert len(DOMAINS) == 8
assert len(FEEDS) == 9
assert len(BOARDS) == 6

self_test()

cases = [
    (
        "Lead SoC Design Engineer",
        "Semiconductors"
    ),
    (
        "Silicon Physical Design Engineer",
        "Semiconductors"
    ),
    (
        "Robotics Hardware Intern",
        "Robotics"
    ),
    (
        "Solar PV project development",
        "Renewable Energy"
    ),
    (
        "Metro rail construction technology",
        "Infrastructure"
    ),
    (
        "Large language model research",
        "Artificial Intelligence"
    )
]

for title, domain in cases:

    assert relevant(
        title, DOMAINS[domain][0]
    ), (title, domain)

for domain in DOMAINS:

    assert not relevant(
        "Retail sales associate",
        DOMAINS[domain][0]
    )

assert not relevant(
    "Physical fitness trainer",
    DOMAINS["Semiconductors"][0]
)

assert not relevant(
    "Cloud infrastructure engineer",
    DOMAINS["Infrastructure"][0]
)


from unittest.mock import patch

import app.features.career.research_engine_v2 as collector

for title, domain in [
    ("Electric car charging stations", "Electric Vehicles"),
    ("Reinforced concrete bridge engineering", "Infrastructure"),
    ("Metro project construction", "Infrastructure")
]:

    assert relevant(
        title, DOMAINS[domain][0]
    ), (title, domain)

assert not relevant(
    "Cloud infrastructure engineer",
    DOMAINS["Infrastructure"][0]
)

assert not relevant(
    "Retail sales associate",
    DOMAINS["Electric Vehicles"][0]
)

# Validate fallback after an empty primary query
# and a failed secondary query.

sample = {"id": "synthetic-fallback-evidence"}

with patch.object(
    collector,
    "research_query",
    side_effect=[
        [],
        TimeoutError("synthetic timeout"),
        [sample]
    ]
) as query:

    assert collector.research_agent(
        "Electric Vehicles"
    ) == [sample]

    assert query.call_count == 3

# Verify total provider failure remains visible.

with patch.object(
    collector,
    "research_query",
    side_effect=TimeoutError("synthetic timeout")
):

    try:

        collector.research_agent("Infrastructure")

    except TimeoutError:

        pass

    else:

        raise AssertionError("Research failure was hidden")

print("TARGETED_RESEARCH_FALLBACK: PASS")

print("TECHNICAL_RELEVANCE_TESTS: PASS", flush=True)


baseline = json.loads(
    Path("/tmp/baseline.json").read_text(
        encoding="utf-8-sig"
    )
)["snapshot"]

old_updates = prepare_updates(
    baseline,
    datetime.fromisoformat(
        baseline["observed_at"]
    )
)

assert len(old_updates) >= 17

print("BASELINE_ELIGIBLE_UPDATES:", len(old_updates))

started = perf_counter()

print("STARTING_EXPANDED_LIVE_RESEARCH", flush=True)

snapshot = collect_snapshot()

elapsed = round(
    perf_counter() - started, 2
)

assert snapshot["logical_agents"] == 24

assert (
    snapshot["successful_agents"]
    + snapshot["failed_agents"]
) == 24

assert snapshot["production_approved"] is False
assert snapshot["publication"] == "NONE"
assert snapshot["career_growth_forecast"] is None

updates = prepare_updates(
    snapshot,
    datetime.now(timezone.utc)
)

old_counts = Counter()

for row in old_updates:
    old_counts.update(row["domains"])

new_counts = Counter()

for row in updates:
    new_counts.update(row["domains"])

print("\n========== SOURCE HEALTH ==========")

for row in snapshot["sources"]:

    print(
        "SOURCE:",
        row["provider"],
        "| STATUS:", row["status"],
        "| RECORDS:", row.get("records", 0)
    )

print("\n========== DOMAIN COMPARISON ==========")

india_total = 0

for domain in snapshot["domains"]:

    name = domain["domain"]

    india_total += domain[
        "india_location_mentions"
    ]

    print(
        "DOMAIN:", name,
        "| EVIDENCE:", len(domain["evidence_ids"]),
        "| ELIGIBLE_BEFORE:", old_counts[name],
        "| ELIGIBLE_AFTER:", new_counts[name],
        "| INDIA_JOB_MENTIONS:",
        domain["india_location_mentions"]
    )

new_providers = {
    "PIB India",
    "electrive",
    "ET Auto Technology",
    "ET Infra Construction",
    "ET Infra Urban",
    "Semiconductor Engineering",
    "pv magazine India",
    "asteralabs",
    "graphcore",
    "skildai-careers",
    "instawork"
}

working_new_sources = [
    source["provider"]
    for source in snapshot["sources"]
    if source["provider"] in new_providers
    and source["status"] == "OK"
    and source.get("records", 0) > 0
]

old_domains = set(old_counts)
new_domains = set(new_counts)

# Experimental acceptance criteria.
# Not a measure of labour market accuracy.

checks = {
    "more_eligible_updates": len(updates) > len(old_updates),
    "electric_vehicle_coverage": new_counts["Electric Vehicles"] > 0,
    "civil_infrastructure_coverage": new_counts["Infrastructure"] > 0,
    "at_least_six_domains": len(new_domains) >= 6,
    "existing_domains_retained": old_domains.issubset(new_domains),
    "india_job_signals_available": india_total > 0,
    "new_sources_working": len(working_new_sources) >= 3
}

promotion_eligible = all(
    checks.values()
)

report = {
    "snapshot": snapshot,
    "eligible_updates": updates,
    "baseline_eligible_updates": len(old_updates),
    "new_eligible_updates": len(updates),
    "baseline_covered_domains": len(old_domains),
    "new_covered_domains": len(new_domains),
    "baseline_domain_counts": dict(old_counts),
    "new_domain_counts": dict(new_counts),
    "india_job_mentions": india_total,
    "working_new_sources": working_new_sources,
    "elapsed_seconds": elapsed,
    "acceptance_checks": checks,
    "promotion_eligible": promotion_eligible,
    "production_approved": False,
    "student_notifications_sent": 0
}

Path("/tmp/expanded-career-run.json").write_text(
    json.dumps(report, indent=2),
    encoding="utf-8"
)

print("\n========== EXPANSION RESULTS ==========")

for key, value in checks.items():
    print(key.upper() + ":", value)

print("SUCCESSFUL_AGENTS:", snapshot["successful_agents"])
print("FAILED_AGENTS:", snapshot["failed_agents"])
print("UNIQUE_EVIDENCE:", snapshot["unique_evidence"])
print("ELIGIBLE_UPDATES:", len(updates))
print("COVERED_DOMAINS:", len(new_domains))
print("INDIA_JOB_MENTIONS:", india_total)
print("ELAPSED_SECONDS:", elapsed)
print("PROMOTION_ELIGIBLE:", promotion_eligible)
print("CAREER_EXPANSION_TRIAL_V4: PASS")
