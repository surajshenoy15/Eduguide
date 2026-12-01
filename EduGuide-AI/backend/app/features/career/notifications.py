
"""Evidence-linked experimental career updates."""

import os
import json
import hashlib

from datetime import datetime, timezone, date, timedelta
from urllib.parse import urlsplit

from sqlalchemy import select

from app.core.config import get_settings

from app.core.models import (
    User,
    CareerUpdate,
    CareerUpdatePreference
)

from .research_engine_v2 import DOMAINS, relevant

MAX_UPDATES_PER_BATCH = 8


def feature_enabled():

    return (
        get_settings().candidate_runtime
        and os.getenv(
            "EDUGUIDE_ENABLE_CAREER_NOTIFICATIONS"
        ) == "1"
    )


def validated_domains(values):

    if not isinstance(values, list):
        raise ValueError("Invalid interest selection")

    if len(values) > len(DOMAINS):
        raise ValueError("Too many interests")

    if any(
        not isinstance(v, str) or v not in DOMAINS
        for v in values
    ):
        raise ValueError("Unsupported technology interest")

    return sorted(set(values))


def parse_time(value):

    result = datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )

    if result.tzinfo is None:
        raise ValueError("Missing timestamp timezone")

    return result.astimezone(timezone.utc)


def valid_link(value):

    if not isinstance(value, str) or len(value) > 2000:
        return False

    if any(ch.isspace() for ch in value):
        return False

    try:
        parsed = urlsplit(value)

        return (
            parsed.scheme == "https"
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
            and "\\" not in value
        )

    except ValueError:
        return False


def prepare_updates(snapshot, clock=None):

    clock = clock or datetime.now(timezone.utc)

    digest = hashlib.sha256(
        json.dumps(
            {
                k: v for k, v in snapshot.items()
                if k != "id"
            },
            sort_keys=True
        ).encode()
    ).hexdigest()

    if snapshot.get("id") != digest:
        raise ValueError("Invalid research snapshot checksum")

    observed = parse_time(snapshot["observed_at"])

    if (
        observed < clock - timedelta(hours=36)
        or observed > clock + timedelta(minutes=5)
    ):
        raise ValueError("Stale or future research snapshot")

    if snapshot.get("publication") != "NONE":
        raise ValueError("Unexpected snapshot publication state")

    if snapshot.get("production_approved") is not False:
        raise ValueError("Unexpected source approval state")

    evidence = {
        item["id"]: item
        for item in snapshot["evidence"]
    }

    if (
        len(evidence) != len(snapshot["evidence"])
        or len(evidence) != snapshot["unique_evidence"]
    ):
        raise ValueError("Evidence count mismatch")

    membership = {}

    for domain in snapshot["domains"]:

        name = domain["domain"]

        if name not in DOMAINS:
            raise ValueError("Unknown research domain")

        for identifier in domain["evidence_ids"]:

            if identifier not in evidence:
                raise ValueError("Invalid evidence reference")

            membership.setdefault(
                identifier, set()
            ).add(name)

    output = []

    for identifier, item in evidence.items():

        kind = item.get("kind")
        title = item.get("title", "")
        provider = item.get("provider", "")
        url = item.get("url")

        if kind not in {"news", "research", "job"}:
            continue

        if not (
            isinstance(title, str)
            and 1 <= len(title) <= 500
            and isinstance(provider, str)
            and 1 <= len(provider) <= 150
            and valid_link(url)
        ):
            continue

        expected_id = hashlib.sha256(
            (kind + "|" + url).encode("utf-8")
        ).hexdigest()[:20]

        if identifier != expected_id:
            continue

        try:

            published = date.fromisoformat(
                item["source_date"]
            )

        except (ValueError, TypeError, KeyError):

            # Do not label undated content as fresh.

            continue

        age = (clock.date() - published).days

        max_age = 30 if kind == "research" else 7

        if not 0 <= age <= max_age:
            continue

        matched = sorted(
            domain
            for domain in membership.get(identifier, set())
            if relevant(title, DOMAINS[domain][0])
        )

        if not matched:
            continue

        output.append({
            "evidence_id": identifier,
            "snapshot_id": snapshot["id"],
            "domains": matched,
            "title": title,
            "provider": provider,
            "source_url": url,
            "source_date": published.isoformat(),
            "kind": kind
        })

    output.sort(
        key=lambda row: (
            row["source_date"],
            row["evidence_id"]
        ),
        reverse=True
    )

    return output


def deliver_updates(db, snapshot, clock=None):

    if not feature_enabled():

        return {
            "status": "DISABLED",
            "created": 0
        }

    clock = clock or datetime.now(timezone.utc)

    candidates = prepare_updates(snapshot, clock)

    preferences = db.scalars(
        select(CareerUpdatePreference)
        .join(
            User,
            User.id == CareerUpdatePreference.user_id
        )
        .where(
            User.role == "student",
            CareerUpdatePreference.enabled.is_(True)
        )
        .order_by(CareerUpdatePreference.user_id)
        .with_for_update(of=CareerUpdatePreference)
    ).all()

    dialect = db.get_bind().dialect.name

    if dialect == "postgresql":

        from sqlalchemy.dialects.postgresql import insert

    elif dialect == "sqlite":

        from sqlalchemy.dialects.sqlite import insert

    else:

        raise RuntimeError("Unsupported notification database")

    created = 0

    for preference in preferences:

        interests = set(
            validated_domains(preference.domains)
        )

        matching = [
            item for item in candidates
            if interests.intersection(item["domains"])
        ][:MAX_UPDATES_PER_BATCH]

        for item in matching:

            values = {
                **item,
                "user_id": preference.user_id,
                "domains": sorted(
                    interests.intersection(item["domains"])
                ),
                "is_read": False,
                "created_at": clock
            }

            statement = (
                insert(CareerUpdate)
                .values(**values)
                .on_conflict_do_nothing(
                    index_elements=[
                        "user_id",
                        "evidence_id"
                    ]
                )
            )

            inserted_id = db.execute(
                statement.returning(
                    CareerUpdate.evidence_id
                )
            ).scalar_one_or_none()

            if inserted_id is not None:
                created += 1

    db.commit()

    return {
        "status": "COMPLETE",
        "eligible_evidence": len(candidates),
        "subscriptions_examined": len(preferences),
        "created": created,
        "email_sent": 0,
        "experimental": True
    }
