"""Admin console APIs: activity log explorer, summary charts, CSV export and system health."""
import csv
import io
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.core.activity import CATEGORIES, LEVELS, flush
from app.core.config import get_settings
from app.core.database import get_db
from app.core.models import ActivityLog, AuditLog, Payment, Prediction, User
from app.core.pricing import price_inr
from app.core.security import admin_user

router = APIRouter(tags=['Admin console'])

WINDOWS = {'1h': timedelta(hours=1), '24h': timedelta(hours=24), '7d': timedelta(days=7),
           '30d': timedelta(days=30), '90d': timedelta(days=90)}


def _since(window: str | None):
    delta = WINDOWS.get(window or '')
    return datetime.now(timezone.utc) - delta if delta else None


def _iso(value):
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def _activity_out(row: ActivityLog):
    return {'id': row.id, 'source': 'activity', 'created_at': _iso(row.created_at), 'level': row.level,
            'category': row.category, 'event': row.event, 'message': row.message, 'actor_id': row.actor_id,
            'actor_email': row.actor_email, 'actor_role': row.actor_role, 'ip': row.ip,
            'user_agent': row.user_agent, 'method': row.method, 'path': row.path,
            'status_code': row.status_code, 'duration_ms': row.duration_ms, 'request_id': row.request_id,
            'device': row.device, 'location': row.location,
            'resource': row.resource, 'details': row.details or {}}


def _audit_out(row: AuditLog, emails: dict):
    email = emails.get(row.actor_id)
    return {'id': 'audit-' + row.id, 'source': 'audit', 'created_at': _iso(row.created_at), 'level': 'info',
            'category': 'admin', 'event': row.action, 'message': f'{row.action.replace("_", " ")} · {row.resource}',
            'actor_id': row.actor_id, 'actor_email': email, 'actor_role': 'admin', 'ip': None, 'user_agent': None,
            'method': None, 'path': None, 'status_code': None, 'duration_ms': None, 'request_id': None,
            'device': (row.details or {}).get('device'), 'location': (row.details or {}).get('location'),
            'resource': row.resource, 'details': row.details or {}}


def _activity_query(category, level, q, actor, since, status, events_only=False):
    query = select(ActivityLog)
    if events_only:
        query = query.where(ActivityLog.category != 'http')
    if category:
        query = query.where(ActivityLog.category == category)
    if level:
        query = query.where(ActivityLog.level == level)
    if since:
        query = query.where(ActivityLog.created_at >= since)
    if actor:
        query = query.where(or_(ActivityLog.actor_id == actor, ActivityLog.actor_email.ilike(f'%{actor}%')))
    if status == '2xx':
        query = query.where(ActivityLog.status_code.between(200, 299))
    elif status == '4xx':
        query = query.where(ActivityLog.status_code.between(400, 499))
    elif status == '5xx':
        query = query.where(ActivityLog.status_code >= 500)
    if q:
        like = f'%{q}%'
        query = query.where(or_(ActivityLog.event.ilike(like), ActivityLog.message.ilike(like),
                                ActivityLog.path.ilike(like), ActivityLog.actor_email.ilike(like),
                                ActivityLog.resource.ilike(like), ActivityLog.request_id == q,
                                ActivityLog.ip == q, ActivityLog.device.ilike(like),
                                ActivityLog.location.ilike(like)))
    return query


# These are also written to the activity log, with device and location, so the permanent audit copy
# (kept after activity logs expire) is not listed a second time.
_AUDIT_ONLY = and_(AuditLog.action.not_like('staff%'), AuditLog.resource != 'auth', AuditLog.action.not_in(
    ('student_activated', 'student_deactivated', 'student_signed_out', 'price_changed', 'payments_exported', 'refund_requested')))


def _audit_query(category, level, q, actor, since, status):
    if (category and category != 'admin') or (level and level != 'info') or status:
        return None
    query = select(AuditLog).where(_AUDIT_ONLY)
    if since:
        query = query.where(AuditLog.created_at >= since)
    if actor:
        query = query.where(AuditLog.actor_id == actor)
    if q:
        query = query.where(or_(AuditLog.action.ilike(f'%{q}%'), AuditLog.resource.ilike(f'%{q}%')))
    return query


@router.get('/logs')
def list_logs(category: str | None = None, level: str | None = None, q: str | None = None,
              actor: str | None = None, window: str | None = '24h', status: str | None = None,
              events_only: bool = False, page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
              db: Session = Depends(get_db), admin: User = Depends(admin_user)):
    flush(1.5)
    if category and category not in CATEGORIES:
        raise HTTPException(422, 'Unknown category')
    if level and level not in LEVELS:
        raise HTTPException(422, 'Unknown level')
    since = _since(window)
    q = (q or '').strip()[:120] or None
    actor = (actor or '').strip()[:254] or None
    take = page * page_size

    activity_q = _activity_query(category, level, q, actor, since, status, events_only)
    activity = db.scalars(activity_q.order_by(ActivityLog.created_at.desc()).limit(take)).all()
    total = db.scalar(select(func.count()).select_from(activity_q.subquery())) or 0

    audit_rows, audit_total = [], 0
    audit_q = _audit_query(category, level, q, actor, since, status)
    if audit_q is not None:
        audit_rows = db.scalars(audit_q.order_by(AuditLog.created_at.desc()).limit(take)).all()
        audit_total = db.scalar(select(func.count()).select_from(audit_q.subquery())) or 0
    emails = {u.id: u.email for u in db.scalars(select(User).where(User.id.in_({a.actor_id for a in audit_rows})))}

    merged = [_activity_out(r) for r in activity] + [_audit_out(r, emails) for r in audit_rows]
    merged.sort(key=lambda r: r['created_at'] or '', reverse=True)
    items = merged[(page - 1) * page_size: take]
    return {'items': items, 'total': total + audit_total, 'page': page, 'page_size': page_size,
            'pages': max(1, -(-(total + audit_total) // page_size))}


@router.get('/logs/summary')
def logs_summary(window: str = '24h', db: Session = Depends(get_db), admin: User = Depends(admin_user)):
    flush(1.5)
    since = _since(window) or (datetime.now(timezone.utc) - timedelta(days=3650))
    base = select(ActivityLog).where(ActivityLog.created_at >= since)

    by_category = dict(db.execute(select(ActivityLog.category, func.count())
                                  .where(ActivityLog.created_at >= since).group_by(ActivityLog.category)).all())
    by_level = dict(db.execute(select(ActivityLog.level, func.count())
                               .where(ActivityLog.created_at >= since).group_by(ActivityLog.level)).all())
    by_category['admin'] = by_category.get('admin', 0) + (db.scalar(
        select(func.count(AuditLog.id)).where(AuditLog.created_at >= since, _AUDIT_ONLY)) or 0)

    http = db.execute(select(ActivityLog.created_at, ActivityLog.level, ActivityLog.duration_ms, ActivityLog.path,
                             ActivityLog.status_code, ActivityLog.ip, ActivityLog.actor_id)
                      .where(ActivityLog.created_at >= since, ActivityLog.category == 'http')
                      .order_by(ActivityLog.created_at.desc()).limit(50000)).all()
    durations = sorted(r.duration_ms for r in http if r.duration_ms is not None)

    def pct(p):
        return durations[min(len(durations) - 1, int(len(durations) * p))] if durations else None

    # timeline: 24 equal buckets across the window
    span = (datetime.now(timezone.utc) - since).total_seconds()
    bucket = max(60, span / 24)
    timeline = [{'start': _iso(since + timedelta(seconds=i * bucket)), 'requests': 0, 'errors': 0} for i in range(24)]
    paths = defaultdict(lambda: {'count': 0, 'errors': 0, 'total_ms': 0})
    for r in http:
        created = r.created_at if r.created_at.tzinfo else r.created_at.replace(tzinfo=timezone.utc)
        index = min(23, max(0, int((created - since).total_seconds() // bucket)))
        timeline[index]['requests'] += 1
        if (r.status_code or 0) >= 500:
            timeline[index]['errors'] += 1
        stats = paths[r.path or '?']
        stats['count'] += 1
        stats['errors'] += int((r.status_code or 0) >= 400)
        stats['total_ms'] += r.duration_ms or 0
    top_paths = sorted(({'path': p, 'count': s['count'], 'errors': s['errors'],
                         'avg_ms': round(s['total_ms'] / s['count'])} for p, s in paths.items()),
                       key=lambda x: -x['count'])[:8]

    error_events = db.execute(select(ActivityLog.event, ActivityLog.category, func.count(), func.max(ActivityLog.created_at))
                              .where(ActivityLog.created_at >= since, ActivityLog.level == 'error')
                              .group_by(ActivityLog.event, ActivityLog.category)
                              .order_by(func.count().desc()).limit(6)).all()
    events = Counter(dict(db.execute(select(ActivityLog.event, func.count())
                                     .where(ActivityLog.created_at >= since, ActivityLog.category != 'http')
                                     .group_by(ActivityLog.event)).all()))
    return {
        'window': window, 'since': _iso(since),
        'by_category': {c: by_category.get(c, 0) for c in CATEGORIES},
        'by_level': {lvl: by_level.get(lvl, 0) for lvl in LEVELS},
        'requests': len(http), 'server_errors': sum(1 for r in http if (r.status_code or 0) >= 500),
        'client_errors': sum(1 for r in http if 400 <= (r.status_code or 0) < 500),
        'p50_ms': pct(.5), 'p95_ms': pct(.95),
        'unique_visitors': len({r.ip for r in http if r.ip}), 'signed_in_users': len({r.actor_id for r in http if r.actor_id}),
        'timeline': timeline, 'top_paths': top_paths,
        'top_errors': [{'event': e, 'category': c, 'count': n, 'last_seen': _iso(t)} for e, c, n, t in error_events],
        'events': dict(events.most_common(20)),
    }


@router.get('/logs/export')
def export_logs(category: str | None = None, level: str | None = None, q: str | None = None,
                actor: str | None = None, window: str | None = '24h', status: str | None = None,
                db: Session = Depends(get_db), admin: User = Depends(admin_user)):
    flush(1.5)
    rows = db.scalars(_activity_query(category, level, (q or '').strip() or None, (actor or '').strip() or None,
                                      _since(window), status)
                      .order_by(ActivityLog.created_at.desc()).limit(20000)).all()
    columns = ['created_at', 'level', 'category', 'event', 'message', 'actor_email', 'actor_role', 'ip', 'location', 'device', 'method',
               'path', 'status_code', 'duration_ms', 'request_id', 'resource', 'user_agent', 'details']

    def generate():
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(columns)
        for row in rows:
            data = _activity_out(row)
            writer.writerow([data[c] if c != 'details' else __import__('json').dumps(data['details'])[:4000]
                             for c in columns])
            if buffer.tell() > 65536:
                yield buffer.getvalue()
                buffer.seek(0)
                buffer.truncate()
        yield buffer.getvalue()

    stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M')
    return StreamingResponse(generate(), media_type='text/csv',
                             headers={'Content-Disposition': f'attachment; filename="eduguide-logs-{stamp}.csv"'})


@router.get('/logs/{log_id}')
def log_detail(log_id: str, db: Session = Depends(get_db), admin: User = Depends(admin_user)):
    if log_id.startswith('audit-'):
        row = db.get(AuditLog, log_id[6:])
        if not row:
            raise HTTPException(404, 'Log entry not found')
        user = db.get(User, row.actor_id)
        entry = _audit_out(row, {row.actor_id: user.email if user else None})
        related = []
    else:
        row = db.get(ActivityLog, log_id)
        if not row:
            raise HTTPException(404, 'Log entry not found')
        entry = _activity_out(row)
        related = [_activity_out(r) for r in db.scalars(
            select(ActivityLog).where(ActivityLog.request_id == row.request_id, ActivityLog.id != row.id)
            .order_by(ActivityLog.created_at)).all()] if row.request_id else []
    return {**entry, 'related': related}


@router.get('/system')
def system_health(db: Session = Depends(get_db), admin: User = Depends(admin_user)):
    """What is configured and working, for the console's health panel."""
    settings = get_settings()
    from app.features.assistant.routes import provider
    last_jobs = db.scalars(select(ActivityLog).where(ActivityLog.category == 'career')
                           .order_by(ActivityLog.created_at.desc()).limit(1)).first()
    career = {'last_collection': _iso(last_jobs.created_at) if last_jobs else None,
              'last_result': last_jobs.event if last_jobs else None,
              'details': last_jobs.details if last_jobs else {}}
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    errors = db.scalar(select(func.count(ActivityLog.id)).where(ActivityLog.created_at >= since,
                                                                ActivityLog.level == 'error')) or 0
    last_email = db.scalar(select(ActivityLog.created_at).where(ActivityLog.category == 'email')
                           .order_by(ActivityLog.created_at.desc()).limit(1))
    return {
        'environment': settings.environment,
        'database': db.get_bind().dialect.name,
        'redis': 'memory' if settings.redis_url.startswith('memory://') else 'redis',
        'email': {'mode': 'simulated' if settings.email_simulated else 'brevo',
                  'sender': settings.brevo_sender_email, 'last_activity': _iso(last_email)},
        'payments': {'mode': 'simulated' if settings.payment_simulated else f'cashfree-{settings.cashfree_environment}',
                     'price_inr': price_inr(db)},
        'storage': {'r2_configured': bool(settings.r2_endpoint and settings.r2_bucket)},
        'assistant': {'provider': provider()},
        'career': {**career, 'live': settings.career_live},
        'errors_24h': errors,
        'log_retention_days': settings.activity_log_retention_days,
    }


@router.get('/students/{user_id}')
def student_detail(user_id: str, db: Session = Depends(get_db), admin: User = Depends(admin_user)):
    user = db.get(User, user_id)
    if not user or user.role != 'student':
        raise HTTPException(404, 'Student not found')
    predictions = db.scalars(select(Prediction).where(Prediction.user_id == user.id)
                             .order_by(Prediction.created_at.desc()).limit(50)).all()
    payments = db.scalars(select(Payment).where(Payment.user_id == user.id)
                          .order_by(Payment.created_at.desc()).limit(50)).all()
    activity = db.scalars(select(ActivityLog).where(ActivityLog.actor_id == user.id, ActivityLog.category != 'http')
                          .order_by(ActivityLog.created_at.desc()).limit(40)).all()
    return {
        'id': user.id, 'email': user.email, 'joined': _iso(user.created_at), 'is_active': user.is_active,
        'predictions': [{'id': p.id, 'exam': p.exam, 'rank': str(p.rank), 'category': p.category,
                         'round': p.round_no, 'location': p.location, 'status': p.status,
                         'created_at': _iso(p.created_at)} for p in predictions],
        'payments': [{'order_id': p.order_id, 'status': p.status, 'amount_inr': p.amount_paise / 100,
                      'created_at': _iso(p.created_at)} for p in payments],
        'activity': [_activity_out(a) for a in activity],
    }
