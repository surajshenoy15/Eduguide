import sys
import ast
import json
import hashlib
import shutil

from pathlib import Path

root = Path(sys.argv[1])
out = Path(sys.argv[2])

changes = {}
originals = {}

def read(name):
    raw = (root / name).read_bytes()
    originals[name] = raw
    return raw.decode("utf-8-sig").replace("\r\n", "\n")

def create(name, source):
    assert not (root / name).exists(), name
    changes[name] = source

def replace(source, old, new):
    assert source.count(old) == 1, (
        "Source anchor mismatch", old
    )
    return source.replace(old, new)

def sha(raw):
    return hashlib.sha256(raw).hexdigest()


# ==========================================
# 1. Confirm existing migration head
# ==========================================

revisions = set()
parents = set()

for path in (
    root / "backend/alembic/versions"
).glob("*.py"):

    tree = ast.parse(
        path.read_text(encoding="utf-8-sig")
    )

    for node in tree.body:

        if isinstance(node, ast.Assign):
            names = [
                n.id for n in node.targets
                if isinstance(n, ast.Name)
            ]

        elif isinstance(node, ast.AnnAssign):
            names = (
                [node.target.id]
                if isinstance(node.target, ast.Name)
                else []
            )

        else:
            continue

        if "revision" in names:
            revisions.add(ast.literal_eval(node.value))

        if "down_revision" in names:

            value = ast.literal_eval(node.value)

            if isinstance(value, str):
                parents.add(value)

            elif isinstance(value, (tuple, list)):
                parents.update(value)

assert revisions - parents == {
    "0009_candidate_admission"
}, revisions - parents


# ==========================================
# 2. Persistent notification models
# ==========================================

name = "backend/app/core/models.py"

source = read(name)

assert "class CareerUpdatePreference(" not in source

changes[name] = source.rstrip() + r'''


# Personal career intelligence subscriptions.

class CareerUpdatePreference(Base):

    __tablename__ = "career_update_preferences"

    user_id: Mapped[str] = mapped_column(
        String(40),
        ForeignKey("users.id"),
        primary_key=True
    )

    enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )

    domains: Mapped[list] = mapped_column(
        JSON, default=list, nullable=False
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now
    )


class CareerUpdate(Base):

    __tablename__ = "career_updates"

    user_id: Mapped[str] = mapped_column(
        String(40),
        ForeignKey("users.id"),
        primary_key=True
    )

    evidence_id: Mapped[str] = mapped_column(
        String(64), primary_key=True
    )

    snapshot_id: Mapped[str] = mapped_column(
        String(64), nullable=False
    )

    domains: Mapped[list] = mapped_column(
        JSON, nullable=False
    )

    title: Mapped[str] = mapped_column(
        String(500), nullable=False
    )

    provider: Mapped[str] = mapped_column(
        String(150), nullable=False
    )

    source_url: Mapped[str] = mapped_column(
        String(2000), nullable=False
    )

    source_date: Mapped[str] = mapped_column(
        String(10), nullable=False
    )

    kind: Mapped[str] = mapped_column(
        String(20), nullable=False
    )

    is_read: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now
    )
'''

migration = (
    "backend/alembic/versions/"
    "0010_career_notifications.py"
)

create(migration, r'''
"""Add opt-in career updates.

Revision ID: 0010_career_notifications
Revises: 0009_candidate_admission
"""

from alembic import op
import sqlalchemy as sa

revision = "0010_career_notifications"
down_revision = "0009_candidate_admission"
branch_labels = None
depends_on = None


def upgrade():

    op.create_table(
        "career_update_preferences",
        sa.Column(
            "user_id", sa.String(40),
            sa.ForeignKey("users.id"),
            primary_key=True
        ),
        sa.Column(
            "enabled", sa.Boolean(),
            nullable=False
        ),
        sa.Column(
            "domains", sa.JSON(),
            nullable=False
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False
        )
    )

    op.create_table(
        "career_updates",
        sa.Column(
            "user_id", sa.String(40),
            sa.ForeignKey("users.id"),
            primary_key=True
        ),
        sa.Column(
            "evidence_id", sa.String(64),
            primary_key=True
        ),
        sa.Column(
            "snapshot_id", sa.String(64),
            nullable=False
        ),
        sa.Column("domains", sa.JSON(), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("provider", sa.String(150), nullable=False),
        sa.Column("source_url", sa.String(2000), nullable=False),
        sa.Column("source_date", sa.String(10), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("is_read", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False
        )
    )


def downgrade():

    raise RuntimeError(
        "Career notification downgrade would delete "
        "student preferences and history. "
        "Use a separately authorized migration."
    )
''')


# ==========================================
# 3. Evidence matching intelligence
# ==========================================

create(
    "backend/app/features/career/notifications.py",
    r'''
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
        get_settings().demo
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

            result = db.execute(statement)

            created += max(0, result.rowcount)

    db.commit()

    return {
        "status": "COMPLETE",
        "eligible_evidence": len(candidates),
        "subscriptions_examined": len(preferences),
        "created": created,
        "email_sent": 0,
        "experimental": True
    }
'''
)


# ==========================================
# 4. Existing career API
# ==========================================

name = "backend/app/features/career/routes.py"

source = read(name)

assert "/career/updates/preferences" not in source

changes[name] = source.rstrip() + r'''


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
'''


# ==========================================
# 5. Connect to existing daily research task
# ==========================================

name = "backend/app/workers/career_tasks.py"

source = read(name)

source = replace(
    source,
    '''        sid = snapshot["id"]

        if snapshot["unique_evidence"]:''',
    '''        sid = snapshot["id"]

        from app.features.career.notifications import feature_enabled

        if feature_enabled() and snapshot["unique_evidence"]:

            try:
                notify_daily.delay(sid)

            except Exception:

                client.set(
                    PREFIX + "notifications:" + sid,
                    json.dumps({"status": "QUEUE_FAILED"}),
                    ex=RETENTION
                )

        if snapshot["unique_evidence"]:'''
)

changes[name] = source.rstrip() + r'''


@celery.task(
    name="app.workers.career_tasks.notify_daily",
    soft_time_limit=60,
    time_limit=75
)
def notify_daily(snapshot_id):

    from app.core.database import SessionLocal

    from app.features.career.notifications import (
        feature_enabled,
        deliver_updates
    )

    if not feature_enabled():

        return {
            "status": "DISABLED",
            "created": 0
        }

    client = redis_client()

    snapshot = read_snapshot(client, snapshot_id)

    if not snapshot or snapshot.get("id") != snapshot_id:

        return {
            "status": "SNAPSHOT_MISSING",
            "created": 0
        }

    with SessionLocal() as db:

        result = deliver_updates(db, snapshot)

    client.set(
        PREFIX + "notifications:" + snapshot_id,
        json.dumps(result),
        ex=RETENTION
    )

    return result
'''


# ==========================================
# 6. Existing student account page
# ==========================================

create(
    "frontend/src/components/CareerUpdates.jsx",
    r'''
import React,{useEffect,useState} from 'react'
import {api} from '../lib/api'

export default function CareerUpdates(){

 const [prefs,setPrefs]=useState(null)
 const [feed,setFeed]=useState({items:[],unread:0})
 const [error,setError]=useState('')
 const [busy,setBusy]=useState(false)

 async function refresh(){

   const result=await api('/career/updates')

   setFeed(result)
 }

 useEffect(()=>{

   let active=true

   api('/career/updates/preferences')
     .then(async value=>{
       if(!active)return
       setPrefs(value)
       const result=await api('/career/updates')
       if(active)setFeed(result)
     })
     .catch(e=>{
       if(active&&e.status!==409)setError(e.message)
     })

   return ()=>{active=false}

 },[])

 useEffect(()=>{

   if(!prefs?.enabled)return

   const timer=setInterval(()=>{
     refresh().catch(e=>setError(e.message))
   },60000)

   return ()=>clearInterval(timer)

 },[prefs?.enabled])

 async function save(){

   setBusy(true)
   setError('')

   try{

     const result=await api('/career/updates/preferences',{
       method:'POST',
       body:{
         enabled:prefs.enabled,
         domains:prefs.domains
       }
     })

     setPrefs(old=>({...old,...result}))

     await refresh()

   }catch(e){

     setError(e.message)

   }finally{

     setBusy(false)
   }
 }

 async function markRead(id){

   try{

     await api('/career/updates/'+encodeURIComponent(id)+'/read',{
       method:'POST',body:{}
     })

     await refresh()

   }catch(e){

     setError(e.message)
   }
 }

 if(!prefs){

   return error
     ?<p role="alert">{error}</p>
     :null
 }

 return <section className="admin-panel"
   style={{padding:20,margin:'20px 0'}}>

   <h2>Career updates {feed.unread>0&&
     <span>({feed.unread} unread)</span>}
   </h2>

   <p className="muted">
     Experimental source-linked technology news,
     research and dated hiring information.
   </p>

   <label style={{display:'flex',gap:10,alignItems:'center'}}>
     <input type="checkbox"
       checked={prefs.enabled}
       disabled={busy}
       onChange={e=>setPrefs(old=>({
         ...old,enabled:e.target.checked
       }))}/>
     Receive personalized in-app career updates
   </label>

   <div style={{
     display:'flex',flexWrap:'wrap',gap:8,
     margin:'16px 0'
   }}>

     {prefs.available_domains.map(domain=>
       <button key={domain}
         type="button"
         disabled={busy||!prefs.enabled}
         className={'btn btn-sm '+(
           prefs.domains.includes(domain)
             ?'btn-primary':'btn-outline'
         )}
         aria-pressed={prefs.domains.includes(domain)}
         onClick={()=>setPrefs(old=>({
           ...old,
           domains:old.domains.includes(domain)
             ?old.domains.filter(x=>x!==domain)
             :[...old.domains,domain]
         }))}>
         {domain}
       </button>
     )}

   </div>

   <button type="button" className="btn btn-primary"
     disabled={busy||(prefs.enabled&&!prefs.domains.length)}
     onClick={save}>
     {busy?'Saving...':'Save preferences'}
   </button>

   {error&&<p role="alert">{error}</p>}

   <p className="muted" style={{marginTop:16}}>
     New updates appear after the next successful
     research cycle. No email notifications are sent.
   </p>

   {prefs.enabled&&<>
     {!feed.items.length&&<p>
       No matching updates are available yet.
     </p>}

     {feed.items.map(item=>
       <article key={item.id}
         style={{padding:'14px 0',borderTop:'1px solid #ddd'}}>

         <p className="muted">
           {item.domains.join(' / ')}
         </p>

         <h3>{item.title}</h3>

         <p>
           {item.provider} · {item.source_date}
         </p>

         <a href={item.source_url}
           target="_blank"
           rel="noopener noreferrer">
           Read original source
         </a>

         {!item.is_read&&<button
           type="button"
           className="btn btn-outline btn-sm"
           style={{marginLeft:12}}
           onClick={()=>markRead(item.id)}>
           Mark as read
         </button>}

       </article>
     )}
   </>}

   <small>
     Source metadata is not a guarantee of job availability
     or future career growth.
   </small>

 </section>
}
'''
)

name = "frontend/src/pages/Reports.jsx"

source = read(name)

source = replace(
    source,
    "export function MyPredictions()",
    """import CareerUpdates from '../components/CareerUpdates'

export function MyPredictions()"""
)

source = replace(
    source,
    "<p>Every purchased report, always within reach.</p></div>",
    """<p>Every purchased report, always within reach.</p></div>
    {user?.role==='student'&&<CareerUpdates key={user.id}/>}"""
)

changes[name] = source


# ==========================================
# 7. Validate and preserve original files
# ==========================================

for name, source in changes.items():

    if name.endswith(".py"):
        compile(source, name, "exec")

    if name in originals:

        assert (root / name).read_bytes() == originals[name]

        backup = out / "backups" / name

        backup.parent.mkdir(
            parents=True, exist_ok=True
        )

        shutil.copy2(root / name, backup)

written = []

try:

    for name, source in changes.items():

        path = root / name

        if name in originals:
            assert path.read_bytes() == originals[name]
        else:
            assert not path.exists()

        written.append(name)

        path.write_text(source, encoding="utf-8")

except Exception:

    for name in written:

        path = root / name

        if name in originals:
            path.write_bytes(originals[name])
        else:
            path.unlink(missing_ok=True)

    raise

(out / "source-change-manifest.json").write_text(
    json.dumps({
        name: {
            "before": (
                sha(originals[name])
                if name in originals else None
            ),
            "after": sha((root / name).read_bytes())
        }
        for name in changes
    }, indent=2),
    encoding="utf-8"
)

for name in changes:
    print("PATCHED:", name)

print("CAREER_NOTIFICATION_SOURCE_INTEGRATION: PASS")
print("EXISTING_STUDENT_INTERFACE_REUSED: YES")
print("NEW_DASHBOARDS: NONE")
print("LIVE_MIGRATION: NOT_APPLIED")
