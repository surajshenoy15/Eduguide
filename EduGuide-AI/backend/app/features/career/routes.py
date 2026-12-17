from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, HttpUrl
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.models import Trend, User, AuditLog
from app.core.security import admin_user
from .service import INTERESTS

router=APIRouter(tags=['Career intelligence'])

@router.get('/career/interests')
def interests():
    return [{'name':k,'branches':v['branches']} for k,v in INTERESTS.items()]

@router.get('/career/trends')
def trends(db:Session=Depends(get_db)):
    return [{'id':t.id,'technology':t.technology,'summary':t.summary,'branches':t.branches,'source_url':t.source_url,'evidence_date':t.evidence_date,'is_demo':t.is_demo} for t in db.scalars(select(Trend).where(
        Trend.status=='published',
        Trend.is_demo.is_(False)
    ).order_by(Trend.technology)).all()]

@router.get('/admin/trends')
def all_trends(db:Session=Depends(get_db),admin:User=Depends(admin_user)):
    return [{'id':t.id,'technology':t.technology,'summary':t.summary,'branches':t.branches,'source_url':t.source_url,'status':t.status,'is_demo':t.is_demo,'evidence_date':t.evidence_date} for t in db.scalars(select(Trend).order_by(Trend.created_at.desc())).all()]

class TrendInput(BaseModel):
    technology:str=Field(min_length=3,max_length=180)
    summary:str=Field(min_length=12,max_length=5000)
    branches:list[str]=Field(min_length=1,max_length=15)
    source_url:HttpUrl
    evidence_date:str=Field(min_length=8,max_length=24)

@router.post('/admin/trends',status_code=201)
def add_trend(body:TrendInput,db:Session=Depends(get_db),admin:User=Depends(admin_user)):
    if db.scalar(select(Trend).where(Trend.technology==body.technology)):
        raise HTTPException(409,'Technology already exists')
    t=Trend(**{**body.model_dump(),'source_url':str(body.source_url)},is_demo=False,status='draft')
    db.add(t);db.add(AuditLog(actor_id=admin.id,action='create_trend',resource=t.technology));db.commit();db.refresh(t)
    return {'id':t.id,'status':t.status}

@router.post('/admin/trends/{trend_id}/publish')
def publish_trend(trend_id:str,db:Session=Depends(get_db),admin:User=Depends(admin_user)):
    t=db.get(Trend,trend_id)
    if not t:raise HTTPException(404,'Trend not found')
    t.status='published';db.add(AuditLog(actor_id=admin.id,action='publish_trend',resource=trend_id));db.commit()
    return {'published':True}


@router.get("/admin/career/research-snapshot")
def research_snapshot(admin: User = Depends(admin_user)):

    from .pipeline import (
        redis_client, latest_snapshot
    )

    from redis.exceptions import RedisError

    try:

        result = latest_snapshot(redis_client())

    except RedisError:

        raise HTTPException(
            503, "Career research cache unavailable"
        )

    return result or {
        "status": "NO_SNAPSHOT",
        "publication": "NONE"
    }


from .branch_discovery import discover
from .evidence_digest import digest


class DiscoveryInput(BaseModel):
    interests: list[str] = Field(
        default_factory=list, max_length=5
    )


@router.post("/career/discover")
def discover_pathways(body: DiscoveryInput):

    if any(
        value not in INTERESTS
        for value in body.interests
    ):
        raise HTTPException(422, "Unknown interest")

    return discover(body.interests)


@router.get("/admin/career/evidence-digest")
def career_evidence_digest(
    admin: User = Depends(admin_user)
):

    from .pipeline import redis_client, latest_snapshot
    from redis.exceptions import RedisError

    client = None

    try:

        client = redis_client()

        return digest(latest_snapshot(client))

    except (RedisError, ValueError):

        return {
            "status": "RESEARCH_CACHE_UNAVAILABLE",
            "domains": [],
            "production_approved": False,
            "career_growth_forecast": None,
            "publication": "NONE"
        }

    finally:

        if client is not None:
            client.close()


# Student career updates.

from datetime import datetime, timezone

from fastapi import Response
from pydantic import StrictBool

from app.core.security import current_user

from app.core.models import (
    CareerUpdatePreference,
    CareerUpdate
)

from .notifications import (
    feature_enabled,
    validated_domains
)

from .research_engine_v2 import DOMAINS


def update_student(
    user: User = Depends(current_user)
):

    if user.role != "student":
        raise HTTPException(403, "Student access required")

    if not feature_enabled():
        raise HTTPException(409, "Career updates are disabled")

    return user


class CareerPreferenceInput(BaseModel):

    enabled: StrictBool

    domains: list[str] = Field(max_length=8)


@router.get("/career/updates/preferences")
def career_preferences(
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(update_student)
):

    response.headers["Cache-Control"] = "no-store"

    preference = db.get(
        CareerUpdatePreference, user.id
    )

    return {
        "enabled": preference.enabled if preference else False,
        "domains": preference.domains if preference else [],
        "available_domains": list(DOMAINS),
        "experimental": True
    }


@router.post("/career/updates/preferences")
def save_career_preferences(
    body: CareerPreferenceInput,
    db: Session = Depends(get_db),
    user: User = Depends(update_student)
):

    try:
        domains = validated_domains(body.domains)

    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    if body.enabled and not domains:
        raise HTTPException(422, "Select at least one interest")

    # Serialize preference creation and updates for a user.

    db.scalar(
        select(User)
        .where(User.id == user.id)
        .with_for_update()
    )

    preference = db.scalar(
        select(CareerUpdatePreference)
        .where(CareerUpdatePreference.user_id == user.id)
        .with_for_update()
    )

    if preference is None:

        preference = CareerUpdatePreference(
            user_id=user.id
        )

        db.add(preference)

    preference.enabled = body.enabled
    preference.domains = domains
    preference.updated_at = datetime.now(timezone.utc)

    db.commit()

    return {
        "enabled": body.enabled,
        "domains": domains
    }


@router.get("/career/updates")
def career_updates(
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(update_student)
):

    response.headers["Cache-Control"] = "no-store"

    preference = db.get(
        CareerUpdatePreference, user.id
    )

    if not preference or not preference.enabled:

        return {
            "items": [],
            "unread": 0,
            "experimental": True
        }

    rows = db.scalars(
        select(CareerUpdate)
        .where(CareerUpdate.user_id == user.id)
        .order_by(
            CareerUpdate.created_at.desc(),
            CareerUpdate.evidence_id
        )
        .limit(200)
    ).all()

    items = []

    for row in rows:

        matches = sorted(
            set(preference.domains)
            .intersection(row.domains)
        )

        if not matches:
            continue

        items.append({
            "id": row.evidence_id,
            "title": row.title,
            "provider": row.provider,
            "source_url": row.source_url,
            "source_date": row.source_date,
            "kind": row.kind,
            "domains": matches,
            "is_read": row.is_read,
            "verification": "SOURCE_METADATA_ONLY"
        })

    return {
        "items": items[:50],
        "unread": sum(
            not row["is_read"] for row in items[:50]
        ),
        "experimental": True
    }


@router.post("/career/updates/{evidence_id}/read")
def read_career_update(
    evidence_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(update_student)
):

    row = db.get(
        CareerUpdate,
        (user.id, evidence_id)
    )

    if row is None:
        raise HTTPException(404, "Update not found")

    row.is_read = True

    db.commit()

    return {"is_read": True}


@router.get("/career/research-feed")
def public_research_feed(
    response: Response,
    domain: str | None = None,
    limit: int = 30
):
    """Public, payment-independent experimental evidence feed."""

    from app.core.config import get_settings
    from .pipeline import redis_client, latest_snapshot
    from .notifications import prepare_updates
    from redis.exceptions import RedisError

    response.headers["Cache-Control"] = "no-store"

    if domain is not None and domain not in DOMAINS:
        raise HTTPException(422, "Unknown technology domain")

    if not 1 <= limit <= 100:
        raise HTTPException(422, "Limit must be between 1 and 100")

    base = {
        "free_access": True,
        "payment_required": False,
        "domains": list(DOMAINS),
        "items": [],
        "experimental": True,
        "production_approved": False
    }

    # Existing raw research snapshots are experimental.
    # Do not promote them to production automatically.

    if not get_settings().candidate_runtime:
        return {
            **base,
            "status": "RESEARCH_RELEASE_REVIEW_REQUIRED"
        }

    client = None

    try:
        client = redis_client()
        cached = latest_snapshot(client)

        if not cached:
            return {**base, "status": "NO_SNAPSHOT"}

        snapshot = cached["snapshot"]

        rows = prepare_updates(
            snapshot,
            datetime.now(timezone.utc)
        )

        if domain:
            rows = [
                row for row in rows
                if domain in row["domains"]
            ]

        fields = (
            "evidence_id", "title", "provider",
            "source_url", "source_date", "kind",
            "domains"
        )

        return {
            **base,
            "status": "AVAILABLE" if rows else "NO_MATCHES",
            "observed_at": snapshot["observed_at"],
            "items": [
                {
                    **{key: row[key] for key in fields},
                    "verification": "SOURCE_METADATA_ONLY"
                }
                for row in rows[:limit]
            ]
        }

    except (RedisError, ValueError, KeyError, TypeError):
        return {
            **base,
            "status": "STALE_OR_UNAVAILABLE"
        }

    finally:
        if client is not None:
            client.close()


from typing import Literal
from fastapi import Query

@router.get("/career/opportunities")
def career_opportunities(
    response: Response,
    kind: Literal["job", "internship", "news", "research"] | None = None,
    domain: str | None = Query(default=None, max_length=100),
    query: str = Query(default="", max_length=150),
    location: str = Query(default="", max_length=100),
    stage: Literal[
        "fresher",
        "internship",
        "apprenticeship",
        "entry_level",
        "experienced",
        "unspecified"
    ] | None = None,
    offset: int = Query(default=0, ge=0, le=100000),
    limit: int = Query(default=30, ge=1, le=100)
):
    from app.core.config import get_settings
    from .opportunity_engine import browse, DOMAINS
    from redis.exceptions import RedisError

    response.headers["Cache-Control"] = "no-store"

    if not get_settings().career_live:
        raise HTTPException(
            503, "Career intelligence is switched off"
        )

    if domain is not None and domain not in DOMAINS:
        raise HTTPException(422, "Unknown domain")

    try:
        result = browse(
            kind=kind,
            domain=domain,
            query=query,
            location=location,
            stage=stage,
            offset=offset,
            limit=limit
        )

        if not result["last_collection"]:
            from .inline_refresh import request_refresh
            request_refresh()
            result["collecting"] = True

        return result

    except RedisError:
        raise HTTPException(
            503, "Career evidence cache unavailable"
        )


@router.get("/admin/career/opportunity-sources")
def career_opportunity_sources(
    admin: User = Depends(admin_user)
):
    import json
    from .opportunity_engine import PREFIX
    from .pipeline import redis_client

    client = redis_client()

    try:
        raw = client.get(PREFIX + "status")

        return {
            "sources": json.loads(raw) if raw else [],
            "production_approved": False
        }

    finally:
        client.close()


@router.get("/career/market-intelligence")
def career_market_intelligence(
    response: Response,
    domain: str | None = Query(default=None, max_length=100)
):
    from app.core.config import get_settings
    from .career_market import market_summary
    from .opportunity_engine import DOMAINS
    from redis.exceptions import RedisError

    response.headers["Cache-Control"] = "no-store"

    if not get_settings().career_live:
        raise HTTPException(503, "Career intelligence is switched off")

    if domain is not None and domain not in DOMAINS:
        raise HTTPException(422, "Unknown engineering domain")

    try:
        return market_summary(domain)

    except RedisError:
        raise HTTPException(503, "Career evidence unavailable")


@router.get("/career/roadmap")
def career_roadmap(
    response: Response,
    domain: str = Query(
        default="Software Engineering",
        max_length=100
    )
):
    from app.core.config import get_settings
    from .career_roadmap import roadmap
    from .opportunity_engine import DOMAINS
    from redis.exceptions import RedisError

    response.headers["Cache-Control"] = "no-store"

    if not get_settings().career_live:
        raise HTTPException(503, "Career intelligence is switched off")

    if domain not in DOMAINS:
        raise HTTPException(422, "Unknown engineering domain")

    try:
        return roadmap(domain)

    except RedisError:
        raise HTTPException(503, "Career evidence unavailable")


from fastapi import Request, Response


class OutboundClick(BaseModel):
    kind: Literal["job", "internship", "news", "research", "roadmap"]
    title: str = Field(max_length=300)
    provider: str = Field(default="", max_length=150)
    url: str = Field(max_length=1000, pattern=r"^https?://")
    domain: str = Field(default="", max_length=100)
    stage: str = Field(default="", max_length=40)
    location: str = Field(default="", max_length=150)


@router.post("/career/opened", status_code=204)
def record_opened(body: OutboundClick, request: Request, db: Session = Depends(get_db)):
    """A visitor opened a job, internship, paper or news link. Recorded for the console; nothing is returned."""
    from app.core.activity import log_event
    from app.core.client_net import client_ip
    from app.core.otp_store import throttle
    from app.core import sessions
    if not throttle("opened:" + (client_ip(request) or "unknown"), 120, 3600):
        return Response(status_code=204)
    user = None
    try:
        user, _ = sessions.load(db, request, sessions.STUDENT)
    except HTTPException:
        pass
    verb = {"job": "applied link", "internship": "applied link", "research": "paper", "news": "news", "roadmap": "roadmap source"}[body.kind]
    log_event("outbound", f"opened_{body.kind}", f"Opened {verb}: {body.title[:120]}" + (f" · {body.provider}" if body.provider else ""),
              user=user, resource=body.url[:250], details=body.model_dump())
    return Response(status_code=204)

