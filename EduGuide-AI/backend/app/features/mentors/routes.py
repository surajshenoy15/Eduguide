"""Vetted independent mentors; public disclosure is strictly separate from private booking data."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from html import escape
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.models import (AuditLog, MentorEvidence, MentorNotification,
    MentorProfile, MentorRequest, MentorRequestEvent, MentorReview, MentorSlot,
    Prediction, User, now)
from app.core.security import current_user, super_admin
from app.features.predictions.routes import paid_owned_report
from app.integrations.r2 import store, signed_download

public_router = APIRouter(prefix='/mentors', tags=['Verified Mentors'])
request_router = APIRouter(prefix='/mentor-requests', tags=['Mentor Session Requests'])
admin_router = APIRouter(prefix='/admin/mentors', tags=['Admin Mentor Verification'])
admin_request_router = APIRouter(prefix='/admin/mentor-requests', tags=['Admin Mentor Requests'])
settings = get_settings()
FINAL = {'CANCELLED', 'DECLINED', 'COMPLETED', 'NO_SHOW', 'DISPUTED'}


def fail(code, detail):
    raise HTTPException(code, detail)


def utc(value):
    if value.tzinfo is None:
        fail(422, 'Times require a UTC offset')
    return value.astimezone(timezone.utc)


def public_profile(p):
    return {'id': p.id, 'name': p.display_name, 'college': p.college,
            'branch': p.branch, 'bio': p.bio, 'expertise': p.expertise,
            'languages': p.languages, 'verified': p.verification_status == 'approved' and p.active}


def public_slot(s):
    return {'id': s.id, 'starts_at': s.starts_at.isoformat(),
            'ends_at': s.ends_at.isoformat(), 'timezone': s.timezone}


def request_view(r, p=None, s=None):
    data = {'id': r.id, 'mentor_id': r.mentor_id, 'mentor_name': p.display_name if p else None,
            'slot': public_slot(s) if s else None, 'topic': r.topic, 'status': r.status,
            'reason': r.status_reason, 'report_shared': r.share_report_consent,
            'created_at': r.created_at.isoformat(), 'updated_at': r.updated_at.isoformat()}
    # Meeting URLs only ever appear inside authenticated owner/mentor/admin responses.
    if r.status in ('CONFIRMED', 'COMPLETED'):
        data['meeting_url'] = r.meeting_url
    return data


def audited(db, actor, action, resource, details=None):
    db.add(AuditLog(actor_id=actor.id, action=action, resource=resource,
                    details=details or {}))


def notify_after_commit(db, req, event):
    # Add to the same transaction as the request change; worker retries failures.
    mentor = db.get(MentorProfile, req.mentor_id)
    for owner in {req.student_id, mentor.user_id}:
        db.add(MentorNotification(request_id=req.id, user_id=owner, event=event))


def enqueue_notifications():
    # Celery worker/beat are opt-in; records remain pending if unavailable.
    if settings.demo:
        return
    try:
        from app.workers.tasks import flush_mentor_notifications
        flush_mentor_notifications.delay()
    except Exception:
        pass  # persisted outbox will be retried by beat


class CreateMentor(BaseModel):
    email: EmailStr
    name: str = Field(min_length=2, max_length=100)
    college: str = Field(min_length=2, max_length=160)
    branch: str = Field(min_length=2, max_length=120)
    bio: str = Field(min_length=20, max_length=1500)
    expertise: list[str] = Field(min_length=1, max_length=10)
    languages: list[str] = Field(min_length=1, max_length=8)

    @field_validator('expertise', 'languages')
    @classmethod
    def validated_labels(cls, v):
        if any(not x.strip() or len(x) > 50 for x in v):
            raise ValueError('Each entry must contain 1-50 characters')
        return list(dict.fromkeys(x.strip() for x in v))


class SlotInput(BaseModel):
    starts_at: datetime
    ends_at: datetime
    timezone: str = Field(default='Asia/Kolkata', max_length=40)


class RequestInput(BaseModel):
    mentor_id: str = Field(min_length=1, max_length=40)
    slot_id: str = Field(min_length=1, max_length=40)
    topic: str = Field(min_length=5, max_length=140)
    note: str = Field(default='', max_length=1500)
    report_id: str | None = Field(default=None, max_length=40)
    share_report: bool = False


class DecisionInput(BaseModel):
    status: str
    reason: str = Field(default='', max_length=500)
    meeting_url: str | None = Field(default=None, max_length=900)


class RebookInput(BaseModel):
    slot_id: str = Field(min_length=1, max_length=40)


class FeedbackInput(BaseModel):
    rating: int = Field(ge=1, le=5)
    feedback: str = Field(min_length=10, max_length=1200)
    complaint: bool = False


@public_router.get('')
def discover(college: str = '', branch: str = '', language: str = '',
             db: Session = Depends(get_db)):
    q = select(MentorProfile).where(MentorProfile.verification_status == 'approved',
                                    MentorProfile.active.is_(True))
    if college.strip():
        q = q.where(MentorProfile.college.ilike('%' + college.strip()[:60] + '%'))
    if branch.strip():
        q = q.where(MentorProfile.branch.ilike('%' + branch.strip()[:60] + '%'))
    profiles = db.scalars(q.order_by(MentorProfile.created_at.desc()).limit(100)).all()
    if language.strip():
        profiles = [p for p in profiles if any(language.strip().casefold() == l.casefold()
                                            for l in (p.languages or []))]
    return {'mentors': [public_profile(p) for p in profiles],
            'notice': 'Only manually approved mentors appear here. Guidance is not official counselling.'}


@public_router.get('/me')
def own_profile(db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = db.scalar(select(MentorProfile).where(MentorProfile.user_id == user.id))
    if not p:
        fail(404, 'No mentor profile is assigned to your account')
    return {**public_profile(p), 'verification_status': p.verification_status,
            'active': p.active}


@public_router.get('/{mentor_id}')
def mentor_detail(mentor_id: str, db: Session = Depends(get_db)):
    p = db.get(MentorProfile, mentor_id)
    if not p or p.verification_status != 'approved' or not p.active:
        fail(404, 'Mentor not available')
    slots = db.scalars(select(MentorSlot).where(MentorSlot.mentor_id == p.id,
        MentorSlot.status == 'open', MentorSlot.starts_at > now())
        .order_by(MentorSlot.starts_at).limit(30)).all()
    return {**public_profile(p), 'slots': [public_slot(s) for s in slots],
            'disclaimer': 'Mentor advice is independent and does not guarantee college admission.'}


def require_approved_mentor(db, user):
    profile = db.scalar(select(MentorProfile).where(MentorProfile.user_id == user.id))
    if not profile or profile.verification_status != 'approved' or not profile.active:
        fail(403, 'Approved mentor account required')
    return profile


@public_router.post('/me/slots', status_code=201)
def add_slot(body: SlotInput, db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = require_approved_mentor(db, user)
    start, end = utc(body.starts_at), utc(body.ends_at)
    if not (now() + timedelta(hours=2) < start < now() + timedelta(days=60)):
        fail(422, 'Choose a slot 2 hours to 60 days in the future')
    if not timedelta(minutes=15) <= end-start <= timedelta(hours=2):
        fail(422, 'Mentor slots must be between 15 minutes and 2 hours')
    try:
        ZoneInfo(body.timezone)
    except (KeyError, ValueError):
        fail(422, 'Invalid IANA timezone')
    # Serialize creation against the mentor profile row. Without this lock, two
    # simultaneous POSTs could both see no overlap and create overlapping slots.
    db.scalar(select(MentorProfile).where(MentorProfile.id == p.id).with_for_update())
    overlaps = db.scalar(select(MentorSlot.id).where(MentorSlot.mentor_id == p.id,
          MentorSlot.status != 'closed', MentorSlot.starts_at < end, MentorSlot.ends_at > start))
    if overlaps:
        fail(409, 'This availability overlaps an existing slot')
    slot = MentorSlot(mentor_id=p.id, starts_at=start, ends_at=end,
                      timezone=body.timezone, status='open')
    db.add(slot)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        fail(409, 'Duplicate availability slot')
    db.refresh(slot)
    return public_slot(slot)


@public_router.get('/me/slots')
def my_slots(db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = require_approved_mentor(db, user)
    return [{'id': s.id, 'starts_at': s.starts_at.isoformat(),
             'ends_at': s.ends_at.isoformat(), 'status': s.status}
            for s in db.scalars(select(MentorSlot).where(MentorSlot.mentor_id == p.id)
                                .order_by(MentorSlot.starts_at.desc()).limit(100)).all()]


@request_router.post('', status_code=201)
def book(body: RequestInput, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if user.role != 'student':
        fail(403, 'Student account required')
    p = db.get(MentorProfile, body.mentor_id)
    if not p or p.verification_status != 'approved' or not p.active:
        fail(404, 'Mentor not available')
    if p.user_id == user.id:
        fail(403, 'You cannot book your own mentor profile')
    if body.share_report and not body.report_id:
        fail(422, 'Choose a purchased report before authorizing sharing')
    if body.report_id:
        paid_owned_report(body.report_id, user, db)
    # Single-unit time slots are locked while the request is created.
    s = db.scalar(select(MentorSlot).where(MentorSlot.id == body.slot_id,
                                            MentorSlot.mentor_id == p.id).with_for_update())
    if not s or s.status != 'open' or s.starts_at.replace(tzinfo=timezone.utc) <= now():
        fail(409, 'The selected appointment is no longer available')
    recent_count = db.scalar(select(func.count(MentorRequest.id)).where(
        MentorRequest.student_id == user.id, MentorRequest.created_at >= now()-timedelta(hours=24))) or 0
    if recent_count >= 3:
        fail(429, 'You can make up to three mentor requests per 24 hours')
    s.status = 'reserved'
    r = MentorRequest(student_id=user.id, mentor_id=p.id, slot_id=s.id, topic=body.topic.strip(),
        note=body.note.strip(), report_id=body.report_id, share_report_consent=body.share_report)
    db.add(r)
    db.flush()
    db.add(MentorRequestEvent(request_id=r.id, actor_id=user.id, next_status='REQUESTED'))
    notify_after_commit(db, r, 'requested')
    db.commit()
    db.refresh(r)
    enqueue_notifications()
    return request_view(r, p, s)


@request_router.get('/mine')
def my_requests(db: Session = Depends(get_db), user: User = Depends(current_user)):
    if user.role != 'student':
        fail(403, 'Student account required')
    rows = db.scalars(select(MentorRequest).where(MentorRequest.student_id == user.id)
        .order_by(MentorRequest.created_at.desc()).limit(100)).all()
    return [request_view(r, db.get(MentorProfile, r.mentor_id), db.get(MentorSlot, r.slot_id)) for r in rows]


@request_router.get('/assigned')
def assigned(db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = require_approved_mentor(db, user)
    rows = db.scalars(select(MentorRequest).where(MentorRequest.mentor_id == p.id)
        .order_by(MentorRequest.created_at.desc()).limit(100)).all()
    # Never include student contact, original report, rank or private notes in the mentor listing.
    return [request_view(r, p, db.get(MentorSlot, r.slot_id)) for r in rows]


def locked_request(db, request_id):
    r = db.scalar(select(MentorRequest).where(MentorRequest.id == request_id).with_for_update())
    if not r:
        fail(404, 'Mentor request not found')
    return r


def change_status(db, r, actor, status, reason='', meeting_url=None):
    transitions = {'REQUESTED': {'CONFIRMED', 'DECLINED', 'CANCELLED'},
                   'CONFIRMED': {'COMPLETED', 'NO_SHOW', 'CANCELLED'},
                   'COMPLETED': {'DISPUTED'},
                   'NO_SHOW': {'DISPUTED'}}
    if status not in transitions.get(r.status, set()):
        fail(409, 'Invalid mentor booking status transition')
    if status == 'CONFIRMED':
        profile = db.get(MentorProfile, r.mentor_id)
        if not profile or not profile.active or profile.verification_status != 'approved':
            fail(409, 'Mentor is no longer available for confirmation')
        if not meeting_url or not meeting_url.startswith('https://'):
            fail(422, 'Confirmation requires a private HTTPS meeting link')
        if db.get(MentorSlot, r.slot_id).starts_at.replace(tzinfo=timezone.utc) <= now():
            fail(409, 'Cannot confirm an appointment in the past')
        r.meeting_url = meeting_url
    if status in ('CANCELLED', 'DECLINED'):
        slot = db.get(MentorSlot, r.slot_id)
        if slot.status == 'reserved' and slot.starts_at.replace(tzinfo=timezone.utc) > now():
            slot.status = 'open'
        r.meeting_url = None
    if status in ('COMPLETED', 'NO_SHOW'):
        db.get(MentorSlot, r.slot_id).status = 'closed'
    prior = r.status
    r.status = status
    r.status_reason = reason.strip() or None
    r.updated_at = now()
    db.add(MentorRequestEvent(request_id=r.id, actor_id=actor.id,
        previous_status=prior, next_status=status, reason=reason.strip()))
    audited(db, actor, 'mentor.request.' + status.lower(), r.id)
    notify_after_commit(db, r, status.lower())
    db.commit()
    enqueue_notifications()
    return request_view(r, db.get(MentorProfile, r.mentor_id), db.get(MentorSlot, r.slot_id))


@request_router.post('/{request_id}/cancel')
def cancel(request_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    r = locked_request(db, request_id)
    if r.student_id != user.id:
        fail(404, 'Request not found')
    return change_status(db, r, user, 'CANCELLED', 'Cancelled by student')


@request_router.post('/{request_id}/reschedule')
def reschedule(request_id: str, body: RebookInput, db: Session = Depends(get_db),
               user: User = Depends(current_user)):
    r = locked_request(db, request_id)
    if r.student_id != user.id:
        fail(404, 'Request not found')
    if r.status not in ('REQUESTED', 'CONFIRMED'):
        fail(409, 'Only active bookings can be rescheduled')
    if body.slot_id == r.slot_id:
        fail(422, 'Choose a different time')
    new = db.scalar(select(MentorSlot).where(MentorSlot.id == body.slot_id,
        MentorSlot.mentor_id == r.mentor_id).with_for_update())
    if not new or new.status != 'open' or new.starts_at.replace(tzinfo=timezone.utc) <= now():
        fail(409, 'New time is no longer available')
    old = db.get(MentorSlot, r.slot_id)
    if old.starts_at.replace(tzinfo=timezone.utc) <= now():
        fail(409, 'The appointment has started; contact support instead')
    if old.status == 'reserved' and old.starts_at.replace(tzinfo=timezone.utc) > now():
        old.status = 'open'
    new.status = 'reserved'
    r.slot_id = new.id
    prior = r.status
    r.status = 'REQUESTED'
    r.meeting_url = None
    r.updated_at = now()
    db.add(MentorRequestEvent(request_id=r.id, actor_id=user.id,
        previous_status=prior, next_status='REQUESTED', reason='Reschedule requested'))
    audited(db, user, 'mentor.request.reschedule', r.id)
    notify_after_commit(db, r, 'rescheduled')
    db.commit()
    enqueue_notifications()
    return request_view(r, db.get(MentorProfile, r.mentor_id), new)


@request_router.post('/{request_id}/decision')
def mentor_decision(request_id: str, body: DecisionInput, db: Session = Depends(get_db),
                    user: User = Depends(current_user)):
    p = require_approved_mentor(db, user)
    r = locked_request(db, request_id)
    if r.mentor_id != p.id:
        fail(404, 'Request not found')
    if body.status not in ('CONFIRMED', 'DECLINED', 'COMPLETED', 'NO_SHOW'):
        fail(403, 'That status requires administrative review')
    return change_status(db, r, user, body.status, body.reason, body.meeting_url)


@request_router.post('/{request_id}/feedback', status_code=201)
def feedback(request_id: str, body: FeedbackInput, db: Session = Depends(get_db),
             user: User = Depends(current_user)):
    r = db.get(MentorRequest, request_id)
    if not r or r.student_id != user.id:
        fail(404, 'Request not found')
    if r.status not in ('COMPLETED', 'NO_SHOW'):
        fail(409, 'Feedback is available only after a session closes')
    if db.scalar(select(MentorReview.id).where(MentorReview.request_id == request_id)):
        fail(409, 'Feedback already submitted')
    db.add(MentorReview(request_id=r.id, student_id=user.id,
        rating=body.rating, feedback=body.feedback.strip(), complaint=body.complaint))
    audited(db, user, 'mentor.feedback.submitted', request_id, {'complaint': body.complaint})
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        fail(409, 'Feedback already submitted')
    return {'status': 'submitted', 'moderation': 'pending'}


@admin_router.get('')
def list_profiles(db: Session = Depends(get_db), admin: User = Depends(super_admin)):
    profiles = db.scalars(select(MentorProfile).order_by(MentorProfile.created_at.desc()).limit(100)).all()
    return [{**public_profile(p), 'verification_status': p.verification_status,
             'active': p.active, 'email': db.get(User, p.user_id).email,
             'evidence_count': db.scalar(select(func.count(MentorEvidence.id)).where(
                 MentorEvidence.mentor_id == p.id)) or 0} for p in profiles]


@admin_router.post('', status_code=201)
def create_profile(body: CreateMentor, db: Session = Depends(get_db),
                   admin: User = Depends(super_admin)):
    owner = db.scalar(select(User).where(User.email == body.email.lower().strip()))
    if not owner or owner.role != 'student':
        fail(422, 'Mentor must first verify this email with Namma College student OTP')
    if db.scalar(select(MentorProfile.id).where(MentorProfile.user_id == owner.id)):
        fail(409, 'Mentor profile already exists for this account')
    p = MentorProfile(user_id=owner.id, display_name=body.name.strip(), college=body.college.strip(),
        branch=body.branch.strip(), bio=body.bio.strip(), expertise=body.expertise,
        languages=body.languages, verification_status='pending', active=False)
    db.add(p)
    db.flush()
    audited(db, admin, 'mentor.profile.created', p.id)
    db.commit()
    db.refresh(p)
    return {**public_profile(p), 'verification_status': p.verification_status}


@admin_router.post('/{mentor_id}/evidence', status_code=201)
async def upload_proof(mentor_id: str, file: UploadFile = File(...),
                       db: Session = Depends(get_db), admin: User = Depends(super_admin)):
    p = db.get(MentorProfile, mentor_id)
    if not p:
        fail(404, 'Mentor profile not found')
    if file.content_type not in {'application/pdf', 'image/jpeg', 'image/png'}:
        fail(422, 'Only PDF, JPG or PNG evidence is supported')
    payload = await file.read(4*1024*1024 + 1)
    if not payload or len(payload) > 4*1024*1024:
        fail(422, 'Evidence must be no more than 4 MB')
    if file.content_type == 'application/pdf' and not payload.startswith(b'%PDF'):
        fail(422, 'Invalid PDF data')
    if file.content_type == 'image/jpeg' and not payload.startswith(b'\xff\xd8\xff'):
        fail(422, 'Invalid JPG data')
    if file.content_type == 'image/png' and not payload.startswith(b'\x89PNG\r\n\x1a\n'):
        fail(422, 'Invalid PNG data')
    digest = sha256(payload).hexdigest()
    ext = {'application/pdf': 'pdf', 'image/png': 'png', 'image/jpeg': 'jpg'}[file.content_type]
    key = f'mentor-evidence/{mentor_id}/{digest}.{ext}'
    try:
        store(payload, key, file.content_type)
    except Exception:
        fail(503, 'Private evidence storage unavailable')
    evidence = MentorEvidence(mentor_id=mentor_id, object_key=key, sha256=digest,
        media_type=file.content_type, uploaded_by=admin.id)
    db.add(evidence)
    audited(db, admin, 'mentor.evidence.uploaded', mentor_id, {'sha256': digest})
    db.commit()
    db.refresh(evidence)
    return {'id': evidence.id, 'sha256': evidence.sha256, 'message': 'Private evidence saved; review required'}


@admin_router.get('/{mentor_id}/evidence')
def private_evidence(mentor_id: str, db: Session = Depends(get_db),
                     admin: User = Depends(super_admin)):
    if not db.get(MentorProfile, mentor_id):
        fail(404, 'Mentor not found')
    rows = db.scalars(select(MentorEvidence).where(MentorEvidence.mentor_id == mentor_id)).all()
    return [{'id': e.id, 'sha256': e.sha256, 'media_type': e.media_type,
             'temporary_url': signed_download(e.object_key)} for e in rows]


class ApproveInput(BaseModel):
    evidence_id: str = Field(min_length=1, max_length=40)
    identity_and_college_verified: bool


@admin_router.post('/{mentor_id}/approve')
def approve(mentor_id: str, body: ApproveInput, db: Session = Depends(get_db),
            admin: User = Depends(super_admin)):
    p = db.get(MentorProfile, mentor_id)
    if not p:
        fail(404, 'Mentor not found')
    if not body.identity_and_college_verified:
        fail(422, 'Administrator must attest independent identity and affiliation checks')
    proof = db.scalar(select(MentorEvidence).where(MentorEvidence.id == body.evidence_id,
                                                    MentorEvidence.mentor_id == p.id))
    if not proof:
        fail(422, 'Upload a matching private evidence file before approving')
    proof.verified_by = admin.id
    proof.verified_at = now()
    p.verification_status = 'approved'
    p.active = True
    p.verified_by = admin.id
    p.verified_at = now()
    audited(db, admin, 'mentor.profile.approved', p.id, {'evidence_id': proof.id})
    db.commit()
    return {**public_profile(p), 'verification_status': p.verification_status}


class DisableInput(BaseModel):
    reason: str = Field(min_length=5, max_length=500)


@admin_router.post('/{mentor_id}/disable')
def disable(mentor_id: str, body: DisableInput, db: Session = Depends(get_db),
            admin: User = Depends(super_admin)):
    p = db.get(MentorProfile, mentor_id)
    if not p:
        fail(404, 'Mentor not found')
    p.active = False
    # Existing requests remain auditable and require admin cancellation/reassignment.
    audited(db, admin, 'mentor.profile.disabled', p.id, {'reason': body.reason})
    db.commit()
    return {'id': p.id, 'active': False}


@admin_request_router.get('')
def admin_requests(db: Session = Depends(get_db), admin: User = Depends(super_admin)):
    rows = db.scalars(select(MentorRequest).order_by(MentorRequest.created_at.desc()).limit(100)).all()
    return [{**request_view(r, db.get(MentorProfile, r.mentor_id), db.get(MentorSlot, r.slot_id)),
             'student_email': db.get(User, r.student_id).email} for r in rows]


@admin_request_router.post('/{request_id}/decision')
def admin_decision(request_id: str, body: DecisionInput, db: Session = Depends(get_db),
                   admin: User = Depends(super_admin)):
    if body.status not in ('CONFIRMED', 'DECLINED', 'CANCELLED', 'COMPLETED', 'NO_SHOW', 'DISPUTED'):
        fail(422, 'Unsupported status transition')
    r = locked_request(db, request_id)
    return change_status(db, r, admin, body.status, body.reason, body.meeting_url)


@admin_request_router.get('/feedback')
def admin_feedback(db: Session = Depends(get_db), admin: User = Depends(super_admin)):
    rows = db.scalars(select(MentorReview).order_by(MentorReview.created_at.desc()).limit(100)).all()
    return [{'id': r.id, 'request_id': r.request_id, 'rating': r.rating,
             'feedback': r.feedback, 'complaint': r.complaint,
             'moderation_status': r.moderation_status} for r in rows]


class ModerateInput(BaseModel):
    status: str
    note: str = Field(min_length=5, max_length=500)


@admin_request_router.post('/feedback/{feedback_id}/moderate')
def moderate_feedback(feedback_id: str, body: ModerateInput,
                      db: Session = Depends(get_db), admin: User = Depends(super_admin)):
    if body.status not in ('reviewed', 'action_required', 'dismissed'):
        fail(422, 'Invalid moderation status')
    review = db.get(MentorReview, feedback_id)
    if not review:
        fail(404, 'Feedback not found')
    review.moderation_status = body.status
    audited(db, admin, 'mentor.feedback.moderated', review.request_id,
            {'feedback_id': review.id, 'moderation': body.status, 'note': body.note})
    db.commit()
    return {'id': review.id, 'moderation_status': review.moderation_status}


@public_router.post('/me/slots/{slot_id}/close')
def close_slot(slot_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    p = require_approved_mentor(db, user)
    slot = db.scalar(select(MentorSlot).where(MentorSlot.id == slot_id,
        MentorSlot.mentor_id == p.id).with_for_update())
    if not slot:
        fail(404, 'Availability not found')
    if slot.status != 'open':
        fail(409, 'Reserved slots must be cancelled by the booking owner or an administrator')
    slot.status = 'closed'
    audited(db, user, 'mentor.slot.closed', slot.id)
    db.commit()
    return {'id': slot.id, 'status': slot.status}
