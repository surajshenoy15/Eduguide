
"""Evidence-backed career roadmaps with bounded local AI."""

import json
import hashlib

from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx

from app.core.config import get_settings

from .pipeline import redis_client
from .career_market import market_summary
from .opportunity_engine import PREFIX, DOMAINS, browse

VERSION = "career-roadmap-v55"
KEY = PREFIX + "roadmap:v55:"
AI_TTL = 86400


def iso():
    return datetime.now(timezone.utc).isoformat()


def candidates(market):

    # Use only skills observed in the selected domain.

    skills = sorted(
        market["skills"],
        key=lambda item: (
            -item["qualification_mentions"],
            -item["mentions"],
            item["name"]
        )
    )

    return [
        item for item in skills
        if item["mentions"] > 0 and item["evidence"]
    ][:6]


def fingerprint(domain, skills):

    payload = {
        "version": VERSION,
        "domain": domain,
        "model": get_settings().qwen_model,
        "skills": [
            {
                "name": item["name"],
                "mentions": item["mentions"],
                "qualification_mentions":
                    item["qualification_mentions"]
            }
            for item in skills
        ]
    }

    return hashlib.sha256(json.dumps(
        payload, sort_keys=True
    ).encode()).hexdigest()


def valid_order(order, size):

    return (
        isinstance(order, list)
        and len(order) == size
        and all(type(index) is int for index in order)
        and sorted(order) == list(range(size))
    )


def cached_order(client, signature, size):

    raw = client.get(KEY + signature)

    if not raw:
        return None

    try:
        result = json.loads(raw)

        if (
            result["signature"] == signature
            and valid_order(result["order"], size)
        ):
            return result

    except (ValueError, TypeError, KeyError):
        pass

    return None


def local_order(domain, skills):

    settings = get_settings()

    endpoint = settings.ollama_url.rstrip("/")
    parsed = urlsplit(endpoint)

    # Configuration-controlled local endpoint.
    # Never accept an endpoint from student input.

    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise RuntimeError("Local Ollama URL is unavailable")

    if not settings.qwen_model:
        raise RuntimeError("Local Qwen model is not configured")

    evidence = [
        {
            "index": index,
            "skill": item["name"],
            "mentions": item["mentions"],
            "qualification_mentions":
                item["qualification_mentions"]
        }
        for index, item in enumerate(skills)
    ]

    prompt = {
        "engineering_domain": domain,
        "observed_skills": evidence,
        "task": (
            "Arrange every supplied skill index exactly once "
            "in a sensible beginner-to-advanced learning order. "
            "Return only JSON with the key order. "
            "Do not add skills, salaries, statistics or claims."
        )
    }

    with httpx.Client(
        timeout=httpx.Timeout(90.0, connect=5.0),
        follow_redirects=False,
        trust_env=False
    ) as client:

        response = client.post(
            endpoint + "/api/chat",
            json={
                "model": settings.qwen_model,
                "stream": False,
                "think": False,
                "format": {
                    "type": "object",
                    "properties": {
                        "order": {
                            "type": "array",
                            "items": {
                                "type": "integer",
                                "minimum": 0,
                                "maximum": len(skills)-1
                            },
                            "minItems": len(skills),
                            "maxItems": len(skills)
                        }
                    },
                    "required": ["order"],
                    "additionalProperties": False
                },
                "keep_alive": "5m",
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "You sequence only the supplied "
                            "skill indices. Output JSON only."
                        )
                    },
                    {
                        "role": "user",
                        "content": json.dumps(prompt)
                    }
                ],
                "options": {
                    "temperature": 0.0,
                    "num_ctx": 4096,
                    "num_predict": 256
                }
            }
        )

        response.raise_for_status()

        output = response.json()["message"]["content"]

    if len(output) > 2000:
        raise ValueError("Unexpected AI output length")

    try:
        result = json.loads(output)
    except json.JSONDecodeError as exc:
        raise ValueError(
            "Local model returned invalid JSON; "
            "content length=" + str(len(output))
        ) from exc

    if not isinstance(result, dict) or set(result) != {"order"}:
        raise ValueError("Unexpected AI schema")

    order = result["order"]

    if not valid_order(order, len(skills)):
        raise ValueError("AI returned invalid skill indices")

    return order


def refresh_roadmap():

    # Only the background worker and local CLI invoke this.
    # The public API never calls Ollama.

    assert get_settings().real_staging

    client = redis_client()

    lock = client.lock(
        KEY + "inference-lock",
        timeout=300
    )

    acquired = False

    try:
        acquired = lock.acquire(blocking=False)

        if not acquired:
            return {"status": "ALREADY_RUNNING"}

        pending = []

        for domain in DOMAINS:

            market = market_summary(domain)
            skills = candidates(market)

            if len(skills) < 2:
                continue

            signature = fingerprint(domain, skills)

            if cached_order(client, signature, len(skills)):
                continue

            if client.exists(KEY + "retry:" + signature):
                continue

            pending.append((
                market["skill_sample_size"],
                domain,
                skills,
                signature
            ))

        if not pending:
            return {"status": "NO_PENDING_ELIGIBLE_DOMAIN"}

        # One bounded inference per scheduler cycle.
        # Prioritize the domains with stronger evidence.

        pending.sort(key=lambda row: (-row[0], row[1]))

        sample_n, domain, skills, signature = pending[0]

        try:
            order = local_order(domain, skills)

        except Exception as exc:

            client.setex(
                KEY + "retry:" + signature,
                3600,
                "1"
            )

            return {
                "status": "LOCAL_AI_UNAVAILABLE",
                "domain": domain,
                "error_type": type(exc).__name__
            }

        result = {
            "signature": signature,
            "order": order,
            "model": get_settings().qwen_model,
            "generated_at": iso()
        }

        client.setex(
            KEY + signature,
            AI_TTL,
            json.dumps(result)
        )

        return {
            "status": "AI_ROADMAP_GENERATED",
            "domain": domain,
            "sample_size": sample_n,
            "skills": len(order),
            "model": result["model"]
        }

    finally:

        if acquired:
            try:
                lock.release()
            except Exception:
                pass

        client.close()


def compact_items(kind, domain, location=""):

    result = browse(
        kind=kind,
        domain=domain,
        location=location,
        limit=5
    )

    return {
        "total": result["total"],
        "items": [
            {
                "title": row["title"],
                "provider": row["provider"],
                "source_url": row["source_url"],
                "source_date": row.get("source_date"),
                "observed_at": row["observed_at"],
                "location": row.get("location"),
                "career_stage": row.get("career_stage"),
                "source_url_type": row.get("source_url_type")
            }
            for row in result["items"]
        ]
    }


def roadmap(domain):

    market = market_summary(domain)
    skills = candidates(market)

    signature = fingerprint(domain, skills)

    client = redis_client()

    try:
        ai = cached_order(client, signature, len(skills))
    finally:
        client.close()

    order = ai["order"] if ai else list(range(len(skills)))

    steps = []

    for position, index in enumerate(order, start=1):

        skill = skills[index]

        steps.append({
            "step": position,
            "skill": skill["name"],
            "mentions": skill["mentions"],
            "qualification_mentions":
                skill["qualification_mentions"],
            "activities": [
                "Learn the basic concepts and terminology.",
                "Complete a small practical exercise.",
                "Build and document a relevant example project."
            ],
            "evidence": skill["evidence"]
        })

    return {
        "version": VERSION,
        "domain": domain,
        "domains": list(DOMAINS),

        "free_access": True,
        "payment_required": False,
        "production_approved": False,

        "roadmap_mode": (
            "LOCAL_AI_VALIDATED" if ai
            else "EVIDENCE_ORDERED" if steps
            else "INSUFFICIENT_SKILL_EVIDENCE"
        ),

        "ai_model": ai["model"] if ai else None,
        "ai_generated_at": ai["generated_at"] if ai else None,

        "sample_size": market["skill_sample_size"],
        "sample_employers": market["skill_sample_employers"],

        "market": {
            "indian_listings": market["listings"],
            "employers": market["employer_count"],
            "career_stages": market["career_stages"],
            "top_employers": market["top_employers"]
        },

        "learning_steps": steps,

        "jobs": compact_items("job", domain, "India"),
        "internships": compact_items("internship", domain, "India"),
        "news": compact_items("news", domain),
        "research": compact_items("research", domain),

        "salary_status": market["salary_status"],

        "notice": (
            "Learning activities are suggested exercises, "
            "not employer requirements. Skill frequencies "
            "come from a limited sample. AI sequences only "
            "observed skills. No employment or salary guarantee."
        )
    }


if __name__ == "__main__":
    print(json.dumps(refresh_roadmap(), indent=2))
