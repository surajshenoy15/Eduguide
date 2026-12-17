import hashlib
import hmac
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.models import AuditLog, LegalAcceptance, LegalDocument, Prediction, User
from app.core.security import current_user, super_admin
from .content import DISCLAIMER

router = APIRouter(prefix='/legal', tags=['Legal & Consent'])
admin_router = APIRouter(prefix='/admin/legal', tags=['Admin - Legal'])
settings = get_settings()
REQUIRED_KINDS = ('terms', 'privacy')


def selected_document(db: Session, kind: str):
    statement = select(LegalDocument).where(
        LegalDocument.kind == kind, LegalDocument.status == 'published'
    ).order_by(LegalDocument.published_at.desc())
    published = db.scalars(statement).first()
    if published or not settings.candidate_runtime:
        return published
    # Development-only drafts are never considered published policies.
    return db.scalars(select(LegalDocument).where(
        LegalDocument.kind == kind, LegalDocument.status == 'draft'
    ).order_by(LegalDocument.created_at.desc())).first()


def current_documents(db: Session):
    documents = {kind: selected_document(db, kind) for kind in REQUIRED_KINDS}
    if not all(documents.values()):
        raise HTTPException(503, 'Legal documents not available. Checkout is disabled until policies are approved.')
    return documents


def public_document(document: LegalDocument):
    return {'id': document.id, 'kind': document.kind, 'version': document.version,
            'title': document.title, 'status': document.status,
            'content': document.content.replace('{support_email}', settings.support_email or settings.brevo_sender_email),
            'content_hash': document.content_hash}


@router.get('/documents')
def list_documents(db: Session = Depends(get_db)):
    docs = current_documents(db)
    return {'documents': {name: public_document(doc) for name, doc in docs.items()},
            'disclaimer': DISCLAIMER,
            'legal_review_required': any(doc.status != 'published' for doc in docs.values())}


class AcceptanceInput(BaseModel):
    prediction_id: str = Field(min_length=1, max_length=40)
    terms_version: str = Field(min_length=1, max_length=60)
    privacy_version: str = Field(min_length=1, max_length=60)
    terms_accepted: bool
    disclaimer_ack: bool
    optional_email_opt_in: bool = False
    locale: Literal['en-IN'] = 'en-IN'
    source_screen: Literal['predict/review', 'unlock'] = 'predict/review'


def attribute_hash(value: str | None):
    if not value:
        return None
    return hmac.new(settings.secret_key.encode(), value.encode(), hashlib.sha256).hexdigest()


@router.post('/acceptances', status_code=201)
def accept_terms(body: AcceptanceInput, request: Request,
                 db: Session = Depends(get_db), user: User = Depends(current_user)):
    if user.role != 'student':
        raise HTTPException(403, 'Student account required')
    prediction = db.get(Prediction, body.prediction_id)
    if not prediction or prediction.user_id != user.id:
        raise HTTPException(404, 'Prediction request not found')
    if prediction.status == 'paid':
        raise HTTPException(409, 'Report is already purchased')
    if body.terms_accepted is not True or body.disclaimer_ack is not True:
        raise HTTPException(422, 'Terms and the admission disclaimer must be acknowledged')
    documents = current_documents(db)
    if body.terms_version != documents['terms'].version or body.privacy_version != documents['privacy'].version:
        raise HTTPException(409, 'Legal documents have changed. Please review the latest versions.')
    if not settings.candidate_runtime and any(doc.status != 'published' for doc in documents.values()):
        raise HTTPException(503, 'Legal policies are pending approval')
    receipt = LegalAcceptance(user_id=user.id, prediction_id=prediction.id,
        terms_document_id=documents['terms'].id, privacy_document_id=documents['privacy'].id,
        disclaimer_ack=True, optional_email_opt_in=body.optional_email_opt_in,
        locale=body.locale, source_screen=body.source_screen, purpose='report_checkout',
        ip_hash=attribute_hash(request.client.host if request.client else None),
        user_agent_hash=attribute_hash(request.headers.get('user-agent')))
    db.add(receipt)
    db.commit()
    db.refresh(receipt)
    return {'id': receipt.id, 'prediction_id': prediction.id, 'accepted_at': receipt.accepted_at.isoformat(),
            'terms_version': documents['terms'].version, 'privacy_version': documents['privacy'].version}


def assert_checkout_consent(db: Session, prediction: Prediction, user: User):
    documents = current_documents(db)
    receipt = db.scalars(select(LegalAcceptance).where(
        LegalAcceptance.user_id == user.id,
        LegalAcceptance.prediction_id == prediction.id,
        LegalAcceptance.terms_document_id == documents['terms'].id,
        LegalAcceptance.privacy_document_id == documents['privacy'].id,
        LegalAcceptance.disclaimer_ack.is_(True)
    ).order_by(LegalAcceptance.accepted_at.desc())).first()
    if not receipt:
        raise HTTPException(409, 'Review and accept the current Terms, Privacy Notice and admission disclaimer before checkout.')
    return receipt


@router.get('/my-acceptances')
def my_acceptances(db: Session = Depends(get_db), user: User = Depends(current_user)):
    rows = db.scalars(select(LegalAcceptance).where(LegalAcceptance.user_id == user.id)
                      .order_by(LegalAcceptance.accepted_at.desc()).limit(100)).all()
    docs = {}
    result = []
    for row in rows:
        for document_id in (row.terms_document_id, row.privacy_document_id):
            if document_id not in docs:
                docs[document_id] = db.get(LegalDocument, document_id)
        result.append({'id': row.id, 'prediction_id': row.prediction_id,
                       'terms_version': docs[row.terms_document_id].version,
                       'privacy_version': docs[row.privacy_document_id].version,
                       'disclaimer_ack': row.disclaimer_ack,
                       'optional_email_opt_in': row.optional_email_opt_in,
                       'accepted_at': row.accepted_at.isoformat()})
    return result


class DraftDocumentInput(BaseModel):
    kind: Literal['terms', 'privacy']
    version: str = Field(min_length=2, max_length=60)
    title: str = Field(min_length=5, max_length=150)
    content: str = Field(min_length=100, max_length=30000)


@admin_router.post('/documents', status_code=201)
def create_document(body: DraftDocumentInput, db: Session = Depends(get_db),
                    admin: User = Depends(super_admin)):
    existing = db.scalar(select(LegalDocument).where(
        LegalDocument.kind == body.kind, LegalDocument.version == body.version))
    if existing:
        raise HTTPException(409, 'This document version already exists')
    document = LegalDocument(kind=body.kind, version=body.version, title=body.title,
        content=body.content, content_hash=hashlib.sha256(body.content.encode()).hexdigest(),
        status='draft')
    db.add(document)
    db.flush()  # Assign the ID before writing the immutable audit event.
    db.add(AuditLog(actor_id=admin.id, action='legal_document_drafted', resource=document.id,
                    details={'kind': body.kind, 'version': body.version, 'hash': document.content_hash}))
    db.commit()
    return public_document(document)


class PublishInput(BaseModel):
    approved: Literal[True]
    expected_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    approval_note: str = Field(min_length=12, max_length=1000)


@admin_router.post('/documents/{document_id}/publish')
def publish_document(document_id: str, body: PublishInput,
                     db: Session = Depends(get_db), admin: User = Depends(super_admin)):
    document = db.get(LegalDocument, document_id)
    if not document:
        raise HTTPException(404, 'Document not found')
    if document.status != 'draft':
        raise HTTPException(409, 'Only draft documents can be published')
    if document.content_hash != body.expected_sha256:
        raise HTTPException(409, 'Content changed. Review again before publishing.')
    if document.version.endswith('-demo') or document.content.startswith('DRAFT'):
        raise HTTPException(409, 'Demo or draft-text policies cannot be published')
    # Retire the previous active version without deleting any legal content or receipts.
    previous = db.scalars(select(LegalDocument).where(
        LegalDocument.kind == document.kind, LegalDocument.status == 'published')).all()
    for item in previous:
        item.status = 'superseded'
    document.status = 'published'
    document.published_at = datetime.now(timezone.utc)
    document.effective_at = document.published_at
    document.approved_by = admin.id
    db.add(AuditLog(actor_id=admin.id, action='legal_document_published', resource=document.id,
                    details={'kind': document.kind, 'version': document.version,
                             'hash': document.content_hash, 'approval_note': body.approval_note}))
    db.commit()
    return public_document(document)
