from app.core.database import SessionLocal
from app.core.models import LegalAcceptance, LegalDocument, Prediction
from app.features.legal.routes import settings
from sqlalchemy import select


def login(client, email):
    r = client.post('/api/v1/auth/otp/request', json={'email': email})
    assert r.status_code == 200, r.text
    return client.post('/api/v1/auth/otp/verify', json={'email': email, 'code': r.json()['demo_code']})


def make_prediction(client):
    r = client.post('/api/v1/predictions/draft', json={'exam': 'KCET', 'rank': 16000, 'category': 'GM'})
    assert r.status_code == 201, r.text
    return r.json()['id']


def valid_consent(client, pred_id):
    docs = client.get('/api/v1/legal/documents').json()['documents']
    return {'prediction_id': pred_id,
            'terms_version': docs['terms']['version'],
            'privacy_version': docs['privacy']['version'],
            'terms_accepted': True, 'disclaimer_ack': True}


def test_public_guide_and_published_policies(client):
    assert len(client.get('/api/v1/guide').json()['steps']) == 5
    assert len(client.get('/api/v1/guide/faqs').json()['faqs']) >= 4
    policy = client.get('/api/v1/legal/documents')
    assert policy.status_code == 200
    assert policy.json()['legal_review_required'] is False
    terms = policy.json()['documents']['terms']['content']
    assert 'not guarantee' in terms and '{support_email}' not in terms
    assert 'guarantee' in policy.json()['disclaimer'].lower()
    assert client.get('/api/v1/legal/my-acceptances').status_code == 401


def test_requires_both_explicit_checkboxes_and_current_versions(client):
    login(client, 'consent-test@example.org')
    pred_id = make_prediction(client)
    assert client.post('/api/v1/payments/create-order', json={'prediction_id': pred_id}).status_code == 409
    consent = valid_consent(client, pred_id)
    for field in ('terms_accepted', 'disclaimer_ack'):
        rejected = client.post('/api/v1/legal/acceptances', json={**consent, field: False})
        assert rejected.status_code == 422, rejected.text
    stale = client.post('/api/v1/legal/acceptances', json={**consent, 'terms_version': 'outdated'})
    assert stale.status_code == 409
    valid = client.post('/api/v1/legal/acceptances', json=consent)
    assert valid.status_code == 201, valid.text
    receipts = client.get('/api/v1/legal/my-acceptances').json()
    assert any(r['prediction_id'] == pred_id and r['optional_email_opt_in'] is False for r in receipts)
    assert client.post('/api/v1/payments/create-order', json={'prediction_id': pred_id}).status_code == 200
    with SessionLocal() as db:
        acceptance = db.scalar(select(LegalAcceptance).where(LegalAcceptance.prediction_id == pred_id))
        assert acceptance.ip_hash is not None and acceptance.purpose == 'report_checkout'
    client.post('/api/v1/auth/logout', json={})


def test_consent_cannot_be_forged_for_another_student(client):
    login(client, 'consent-owner@example.org')
    pred_id = make_prediction(client)
    client.post('/api/v1/auth/logout', json={})
    login(client, 'consent-attacker@example.org')
    assert client.post('/api/v1/legal/acceptances', json=valid_consent(client, pred_id)).status_code == 404
    assert client.post('/api/v1/payments/create-order', json={'prediction_id': pred_id}).status_code == 404
    client.post('/api/v1/auth/logout', json={})


def test_admin_publish_needs_explicit_review(client):
    assert client.post('/api/v1/admin/legal/documents', json={'kind': 'terms'}).status_code == 404
    r = client.post('/api/v1/auth/admin/login', json={
        'email': 'root-test@example.com', 'password': 'StrongTestPassword123!'})
    assert r.status_code == 200
    content = ('Approved sample terms for an automated publication test only. '
               'The administrator must verify this content before go-live. ') * 3
    draft = client.post('/api/v1/admin/legal/documents', json={
        'kind': 'terms', 'version': '2026-12-01-legal-test',
        'title': 'Approved test policy', 'content': content})
    assert draft.status_code == 201, draft.text
    doc = draft.json()
    wrong_hash = client.post('/api/v1/admin/legal/documents/' + doc['id'] + '/publish', json={
        'approved': True, 'expected_sha256': 'a' * 64,
        'approval_note': 'Reviewed against approved text.'})
    assert wrong_hash.status_code == 409
    good = client.post('/api/v1/admin/legal/documents/' + doc['id'] + '/publish', json={
        'approved': True, 'expected_sha256': doc['content_hash'],
        'approval_note': 'Reviewed and accepted for automated test.'})
    assert good.status_code == 200, good.text
    assert good.json()['status'] == 'published'
    client.post('/api/v1/auth/logout', json={})


def test_production_mode_never_uses_demo_legal_drafts(client, monkeypatch):
    original = settings.environment
    monkeypatch.setattr(settings, 'environment', 'production')
    try:
        # Production serves only published policies, never the demo drafts.
        docs = client.get('/api/v1/legal/documents').json()['documents']
        assert all(d['status'] == 'published' and 'DRAFT' not in d['content'] for d in docs.values())
    finally:
        monkeypatch.setattr(settings, 'environment', original)
