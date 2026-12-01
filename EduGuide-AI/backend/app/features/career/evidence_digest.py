
"""Summarize cached research metadata without forecasting demand."""

import json
import hashlib

from datetime import datetime, timezone, timedelta
from collections import Counter
from urllib.parse import urlsplit

MAX_SNAPSHOT_AGE = timedelta(hours=36)

def safe_link(value):

    if not isinstance(value, str) or len(value) > 2000:
        return False

    try:
        parsed = urlsplit(value)

        return (
            parsed.scheme == "https"
            and bool(parsed.hostname)
            and not parsed.username
            and not parsed.password
            and parsed.port in (None, 443)
        )

    except ValueError:
        return False


def digest(bundle, now=None):

    result = {
        "status": "NO_SNAPSHOT",
        "domains": [],
        "production_approved": False,
        "career_growth_forecast": None,
        "publication": "NONE",
        "automatic_market_ranking": False
    }

    if not bundle:
        return result

    now = now or datetime.now(timezone.utc)

    try:

        snapshot = bundle["snapshot"]

        assert snapshot["production_approved"] is False

        raw = {
            key: value for key, value in snapshot.items()
            if key != "id"
        }

        checksum = hashlib.sha256(
            json.dumps(raw, sort_keys=True).encode()
        ).hexdigest()

        if checksum != snapshot["id"]:
            raise ValueError("Snapshot checksum mismatch")

        observed = datetime.fromisoformat(
            snapshot["observed_at"]
        )

        if observed.tzinfo is None:
            raise ValueError("Missing timezone")

        age = now - observed

        if age < -timedelta(minutes=5):
            raise ValueError("Future snapshot")

        result.update({
            "snapshot_id": snapshot["id"],
            "observed_at": observed.isoformat(),
            "collector_status": snapshot["status"],
            "successful_agents": snapshot["successful_agents"],
            "failed_agents": snapshot["failed_agents"],
            "unique_evidence": snapshot["unique_evidence"],
            "qwen_review_status": bundle.get(
                "qwen_review", {}
            ).get("status", "UNKNOWN")
        })

        if age > MAX_SNAPSHOT_AGE:
            result["status"] = "STALE_SNAPSHOT"
            return result

        evidence = {
            row["id"]: row
            for row in snapshot["evidence"]
        }

        if len(evidence) != snapshot["unique_evidence"]:
            raise ValueError("Evidence count mismatch")

        for domain in snapshot["domains"]:

            ids = set(domain["evidence_ids"])

            if not ids.issubset(evidence):
                raise ValueError("Unknown evidence reference")

            rows = [
                evidence[key] for key in sorted(ids)
                if safe_link(evidence[key].get("url"))
            ]

            counts = Counter(
                row["kind"] for row in rows
            )

            result["domains"].append({
                "domain": domain["domain"],
                "candidate_branches": domain["candidate_branches"],
                "metadata_counts": dict(counts),
                "distinct_providers": len({
                    row["provider"] for row in rows
                }),
                "evidence_examples": [{
                    "id": row["id"],
                    "title": row["title"][:300],
                    "url": row["url"],
                    "provider": row["provider"],
                    "kind": row["kind"],
                    "source_date": row.get("source_date"),
                    "verification": "SOURCE_METADATA_ONLY"
                } for row in rows[:5]]
            })

        result["status"] = "RESEARCH_REVIEW_AVAILABLE"
        result["notice"] = (
            "Collection volume is not employment demand. "
            "Fresh collection does not prove recent publication. "
            "Metadata requires source and relevance review."
        )

    except (KeyError, TypeError, ValueError, AssertionError):

        result["status"] = "INVALID_SNAPSHOT"
        result["domains"] = []

    return result
