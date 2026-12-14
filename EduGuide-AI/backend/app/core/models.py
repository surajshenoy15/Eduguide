import uuid
from decimal import Decimal
from sqlalchemy import Numeric, Index, text
from datetime import datetime, timezone
from sqlalchemy import String, Integer, DateTime, ForeignKey, Float, Boolean, Text, JSON, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .database import Base


def uid():
    return uuid.uuid4().hex


def now():
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = 'users'
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=uid)
    # One person can have a student account and a staff account with the same email; see __table_args__.
    email: Mapped[str] = mapped_column(String(250), index=True)
    role: Mapped[str] = mapped_column(String(30), default='student')
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # A deactivated account is refused on its next request, whatever its role.
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default='1')
    # Staff controls (see app/core/security.py); None means the defaults for the role.
    permissions: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # Raising this signs the account out everywhere.
    token_version: Mapped[int] = mapped_column(Integer, default=0, server_default='0')
    created_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    last_login: Mapped[dict | None] = mapped_column(JSON, nullable=True)   # at, ip, device, location

    __table_args__ = (
        Index('uq_users_student_email', 'email', unique=True,
              postgresql_where=text("role = 'student'"), sqlite_where=text("role = 'student'")),
        Index('uq_users_staff_email', 'email', unique=True,
              postgresql_where=text("role <> 'student'"), sqlite_where=text("role <> 'student'")),
    )


class UserSession(Base):
    """One signed-in device. Only a hash of the cookie is stored (see app/core/sessions.py)."""
    __tablename__ = 'user_sessions'
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(String(40), ForeignKey('users.id'), index=True)
    kind: Mapped[str] = mapped_column(String(10))       # student | staff
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_reason: Mapped[str | None] = mapped_column(String(40), nullable=True)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    device: Mapped[str | None] = mapped_column(String(120), nullable=True)
    location: Mapped[str | None] = mapped_column(String(160), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(300), nullable=True)


class Prediction(Base):
    __tablename__ = 'predictions'
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(String(40), ForeignKey('users.id'), index=True)
    exam: Mapped[str] = mapped_column(String(10))
    rank: Mapped[Decimal] = mapped_column(Numeric(14, 6))
    category: Mapped[str] = mapped_column(String(30))
    evidence_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    round_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quota: Mapped[str | None] = mapped_column(String(30), nullable=True)
    interests: Mapped[list] = mapped_column(JSON, default=list)
    location: Mapped[str] = mapped_column(String(120), default='Any')
    budget: Mapped[str] = mapped_column(String(40), default='Any')
    status: Mapped[str] = mapped_column(String(30), default='awaiting_payment')
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Payment(Base):
    __tablename__ = 'payments'
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=uid)
    prediction_id: Mapped[str] = mapped_column(String(40), ForeignKey('predictions.id'), index=True)
    user_id: Mapped[str] = mapped_column(String(40), ForeignKey('users.id'), index=True)
    order_id: Mapped[str] = mapped_column(String(70), unique=True, index=True)
    cf_payment_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    payment_session_id: Mapped[str | None] = mapped_column(String(1500), nullable=True)
    amount_paise: Mapped[int] = mapped_column(Integer)
    payer_phone: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # PENDING | PAID | REFUNDED (in full) | CLOSED (replaced before it was paid)
    status: Mapped[str] = mapped_column(String(20), default='PENDING')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    refunded_paise: Mapped[int] = mapped_column(Integer, default=0, server_default='0')
    method: Mapped[str | None] = mapped_column(String(60), nullable=True)
    bank_reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    gateway: Mapped[dict | None] = mapped_column(JSON, nullable=True)      # Cashfree's payment record


class Refund(Base):
    __tablename__ = 'refunds'
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=uid)
    payment_id: Mapped[str] = mapped_column(String(40), ForeignKey('payments.id'), index=True)
    refund_id: Mapped[str] = mapped_column(String(60), unique=True)
    cf_refund_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    amount_paise: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(20), default='PENDING')     # PENDING | SUCCESS | FAILED
    close_report: Mapped[bool] = mapped_column(Boolean, default=False, server_default='0')
    initiated_by: Mapped[str] = mapped_column(String(40))
    message: Mapped[str | None] = mapped_column(String(300), nullable=True)
    gateway: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class PaymentEvent(Base):
    """Append-only history of one transaction. Never pruned, unlike activity_logs."""
    __tablename__ = 'payment_events'
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=uid)
    payment_id: Mapped[str] = mapped_column(String(40), ForeignKey('payments.id'), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    event: Mapped[str] = mapped_column(String(60))
    source: Mapped[str] = mapped_column(String(20))                        # student | cashfree | staff | system
    status: Mapped[str | None] = mapped_column(String(40), nullable=True)
    amount_paise: Mapped[int | None] = mapped_column(Integer, nullable=True)
    message: Mapped[str] = mapped_column(String(300), default='')
    actor_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    actor_email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    device: Mapped[str | None] = mapped_column(String(120), nullable=True)
    location: Mapped[str | None] = mapped_column(String(160), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(300), nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    data: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class AppSetting(Base):
    """Values staff change at runtime, e.g. the report price."""
    __tablename__ = 'app_settings'
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    updated_by: Mapped[str | None] = mapped_column(String(40), nullable=True)


class Cutoff(Base):
    __tablename__ = 'cutoffs'
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=uid)
    import_id: Mapped[str] = mapped_column(String(40), ForeignKey('data_imports.id'))
    exam: Mapped[str] = mapped_column(String(10), index=True)
    year: Mapped[int] = mapped_column(Integer)
    round: Mapped[str] = mapped_column(String(30))
    college_code: Mapped[str] = mapped_column(String(30))
    college: Mapped[str] = mapped_column(String(200))
    branch_code: Mapped[str] = mapped_column(String(30))
    branch: Mapped[str] = mapped_column(String(150))
    category: Mapped[str] = mapped_column(String(30))
    closing_rank: Mapped[int] = mapped_column(Integer)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (UniqueConstraint('exam','year','round','college_code','branch_code','category', name='uq_cutoff_record'),)


class DataImport(Base):
    __tablename__ = 'data_imports'
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=uid)
    filename: Mapped[str] = mapped_column(String(250))
    object_key: Mapped[str | None] = mapped_column(String(350), nullable=True)
    status: Mapped[str] = mapped_column(String(25), default='staged')
    rows: Mapped[list] = mapped_column(JSON, default=list)
    errors: Mapped[list] = mapped_column(JSON, default=list)
    uploaded_by: Mapped[str] = mapped_column(String(40), ForeignKey('users.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Trend(Base):
    __tablename__ = 'trends'
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=uid)
    technology: Mapped[str] = mapped_column(String(180), unique=True)
    summary: Mapped[str] = mapped_column(Text)
    branches: Mapped[list] = mapped_column(JSON, default=list)
    source_url: Mapped[str] = mapped_column(String(600))
    evidence_date: Mapped[str] = mapped_column(String(24), default='')
    status: Mapped[str] = mapped_column(String(20), default='draft')
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AuditLog(Base):
    __tablename__ = 'audit_logs'
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=uid)
    actor_id: Mapped[str] = mapped_column(String(40), index=True)
    action: Mapped[str] = mapped_column(String(100))
    resource: Mapped[str] = mapped_column(String(150))
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

# Admission V2 is additive. Legacy cutoffs and paid report snapshots remain untouched.

class AdmissionSource(Base):
    __tablename__ = 'admission_sources'
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=uid)
    import_id: Mapped[str] = mapped_column(String(40), ForeignKey('data_imports.id'), unique=True, index=True)
    upload_sha256: Mapped[str] = mapped_column(String(64))
    exam: Mapped[str] = mapped_column(String(10))
    year: Mapped[int] = mapped_column(Integer)
    round: Mapped[str] = mapped_column(String(40))
    quota: Mapped[str] = mapped_column(String(30))
    official_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    document_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    publication_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    review_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(40), ForeignKey('users.id'), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(24), default='staged')
    is_current: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class AdmissionCutoff(Base):
    __tablename__ = 'admission_cutoffs'
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=uid)
    source_id: Mapped[str] = mapped_column(String(40), ForeignKey('admission_sources.id'), index=True)
    college_code: Mapped[str] = mapped_column(String(30))
    college: Mapped[str] = mapped_column(String(200))
    branch_code: Mapped[str] = mapped_column(String(30))
    branch: Mapped[str] = mapped_column(String(150))
    category: Mapped[str] = mapped_column(String(30), index=True)
    closing_rank: Mapped[Decimal] = mapped_column(Numeric(14, 6))
    __table_args__ = (UniqueConstraint('source_id', 'college_code', 'branch_code', 'category', name='uq_admission_source_record'),)


class LegalDocument(Base):
    __tablename__ = 'legal_documents'
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=uid)
    kind: Mapped[str] = mapped_column(String(25), index=True)
    version: Mapped[str] = mapped_column(String(60))
    title: Mapped[str] = mapped_column(String(150))
    content: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20), default='draft')
    effective_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(40), ForeignKey('users.id'), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint('kind', 'version', name='uq_legal_kind_version'),)


class LegalAcceptance(Base):
    __tablename__ = 'legal_acceptances'
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(String(40), ForeignKey('users.id'), index=True)
    prediction_id: Mapped[str] = mapped_column(String(40), ForeignKey('predictions.id'), index=True)
    terms_document_id: Mapped[str] = mapped_column(String(40), ForeignKey('legal_documents.id'))
    privacy_document_id: Mapped[str] = mapped_column(String(40), ForeignKey('legal_documents.id'))
    disclaimer_ack: Mapped[bool] = mapped_column(Boolean, nullable=False)
    optional_email_opt_in: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    locale: Mapped[str] = mapped_column(String(20), default='en-IN')
    source_screen: Mapped[str] = mapped_column(String(60), default='predict/review')
    purpose: Mapped[str] = mapped_column(String(60), default='report_checkout')
    ip_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    accepted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


# Phase 4: private conversations bound to a paid report and student identity.
class ChatSession(Base):
    __tablename__ = 'chat_sessions'
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(String(40), ForeignKey('users.id'), nullable=False, index=True)
    prediction_id: Mapped[str] = mapped_column(String(40), ForeignKey('predictions.id'), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False)
    __table_args__ = (UniqueConstraint('user_id', 'prediction_id', name='uq_chat_owner_report'),)


class ChatMessage(Base):
    __tablename__ = 'chat_messages'
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=uid)
    session_id: Mapped[str] = mapped_column(String(40), ForeignKey('chat_sessions.id'), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(12), nullable=False)  # user | assistant
    status: Mapped[str] = mapped_column(String(16), nullable=False, default='completed')
    content: Mapped[str] = mapped_column(Text, nullable=False)
    sources: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False)

# Phase 5: independent, vetted mentor directory and reservation workflow.
class MentorProfile(Base):
    __tablename__ = 'mentor_profiles'
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(String(40), ForeignKey('users.id'), unique=True, nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    college: Mapped[str] = mapped_column(String(160), nullable=False)
    branch: Mapped[str] = mapped_column(String(120), nullable=False)
    bio: Mapped[str] = mapped_column(Text, nullable=False)
    expertise: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    languages: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    verification_status: Mapped[str] = mapped_column(String(20), default='pending', nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    verified_by: Mapped[str | None] = mapped_column(String(40), ForeignKey('users.id'), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False)


class MentorEvidence(Base):
    __tablename__ = 'mentor_evidence'
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=uid)
    mentor_id: Mapped[str] = mapped_column(String(40), ForeignKey('mentor_profiles.id'), nullable=False, index=True)
    object_key: Mapped[str] = mapped_column(String(350), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    media_type: Mapped[str] = mapped_column(String(80), nullable=False)
    uploaded_by: Mapped[str] = mapped_column(String(40), ForeignKey('users.id'), nullable=False)
    verified_by: Mapped[str | None] = mapped_column(String(40), ForeignKey('users.id'), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False)


class MentorSlot(Base):
    __tablename__ = 'mentor_availability'
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=uid)
    mentor_id: Mapped[str] = mapped_column(String(40), ForeignKey('mentor_profiles.id'), nullable=False, index=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    timezone: Mapped[str] = mapped_column(String(40), default='Asia/Kolkata', nullable=False)
    status: Mapped[str] = mapped_column(String(16), default='open', nullable=False)
    __table_args__ = (UniqueConstraint('mentor_id', 'starts_at', 'ends_at', name='uq_mentor_time_slot'),)


class MentorRequest(Base):
    __tablename__ = 'mentor_requests'
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=uid)
    student_id: Mapped[str] = mapped_column(String(40), ForeignKey('users.id'), nullable=False, index=True)
    mentor_id: Mapped[str] = mapped_column(String(40), ForeignKey('mentor_profiles.id'), nullable=False, index=True)
    slot_id: Mapped[str] = mapped_column(String(40), ForeignKey('mentor_availability.id'), nullable=False, index=True)
    report_id: Mapped[str | None] = mapped_column(String(40), ForeignKey('predictions.id'), nullable=True)
    topic: Mapped[str] = mapped_column(String(140), nullable=False)
    note: Mapped[str] = mapped_column(Text, default='', nullable=False)
    share_report_consent: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default='REQUESTED', nullable=False, index=True)
    meeting_url: Mapped[str | None] = mapped_column(String(900), nullable=True)
    status_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now, nullable=False)


class MentorRequestEvent(Base):
    __tablename__ = 'mentor_request_events'
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=uid)
    request_id: Mapped[str] = mapped_column(String(40), ForeignKey('mentor_requests.id'), nullable=False, index=True)
    actor_id: Mapped[str] = mapped_column(String(40), ForeignKey('users.id'), nullable=False)
    previous_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    next_status: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), default='', nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False)


class MentorReview(Base):
    __tablename__ = 'mentor_reviews'
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=uid)
    request_id: Mapped[str] = mapped_column(String(40), ForeignKey('mentor_requests.id'), unique=True, nullable=False)
    student_id: Mapped[str] = mapped_column(String(40), ForeignKey('users.id'), nullable=False, index=True)
    rating: Mapped[int] = mapped_column(Integer, nullable=False)
    feedback: Mapped[str] = mapped_column(Text, nullable=False)
    complaint: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    moderation_status: Mapped[str] = mapped_column(String(20), default='pending', nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False)


class MentorNotification(Base):
    __tablename__ = 'mentor_notifications'
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=uid)
    request_id: Mapped[str] = mapped_column(String(40), ForeignKey('mentor_requests.id'), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(40), ForeignKey('users.id'), nullable=False)
    event: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default='pending', nullable=False, index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False)


class CandidateAdmissionSource(Base):
    __tablename__ = "candidate_admission_sources"

    slot: Mapped[str] = mapped_column(String(80), primary_key=True)
    exam: Mapped[str] = mapped_column(String(10))
    year: Mapped[int] = mapped_column(Integer)
    round_no: Mapped[int] = mapped_column(Integer)
    quota: Mapped[str] = mapped_column(String(30))
    csv_sha256: Mapped[str] = mapped_column(String(64))
    document_stage: Mapped[str] = mapped_column(String(80))
    manifest_data: Mapped[dict] = mapped_column(JSON)


class CandidateAdmissionRecord(Base):
    __tablename__ = "candidate_admission_records"

    slot: Mapped[str] = mapped_column(
        String(80),
        ForeignKey("candidate_admission_sources.slot"),
        primary_key=True
    )
    programme_id: Mapped[str] = mapped_column(
        String(64), primary_key=True
    )
    category: Mapped[str] = mapped_column(
        String(30), primary_key=True
    )
    closing_rank: Mapped[Decimal] = mapped_column(Numeric(14, 6))
    csv_record_number: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSON)

    __table_args__ = (
        UniqueConstraint(
            "slot", "csv_record_number",
            name="uq_candidate_csv_record"
        ),
    )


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


class ActivityLog(Base):
    """Everything that happens on the platform: API requests and named events (see app/core/activity.py)."""
    __tablename__ = 'activity_logs'
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=uid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    level: Mapped[str] = mapped_column(String(10), default='info', index=True)        # info | warning | error
    category: Mapped[str] = mapped_column(String(30), index=True)                     # http, auth, payment, ...
    event: Mapped[str] = mapped_column(String(80), index=True)
    message: Mapped[str] = mapped_column(String(300), default='')
    actor_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    actor_email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    actor_role: Mapped[str | None] = mapped_column(String(30), nullable=True)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(300), nullable=True)
    method: Mapped[str | None] = mapped_column(String(10), nullable=True)
    path: Mapped[str | None] = mapped_column(String(300), nullable=True)
    status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    resource: Mapped[str | None] = mapped_column(String(150), nullable=True)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    device: Mapped[str | None] = mapped_column(String(120), nullable=True)
    location: Mapped[str | None] = mapped_column(String(160), nullable=True)
