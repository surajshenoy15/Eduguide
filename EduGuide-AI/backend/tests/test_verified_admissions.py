from decimal import Decimal
from io import BytesIO
from sqlalchemy import select
from app.core.database import SessionLocal
from app.core.models import AdmissionCutoff, AdmissionSource
from test_student_flow import student_login


def _admin(client):
    r=client.post('/api/v1/auth/admin/login',json={'email':'root-test@example.com','password':'StrongTestPassword123!'})
    assert r.status_code==200,r.text


def test_fractional_cutoff_and_explicit_source_review(client):
    _admin(client)
    raw=b'exam,year,round,college_code,college,branch_code,branch,category,closing_rank\nKCET,2025,ROUND 2,E123,Verified Example,CSE,Computer Science,GM,53340.5\n'
    staged=client.post('/api/v1/admin/data/imports',data={'quota':'GENERAL'},files={'file':('source.csv',raw)})
    assert staged.status_code==201,staged.text
    id=staged.json()['id']
    assert staged.json()['preview'][0]['closing_rank']=='53340.5'
    assert client.post(f'/api/v1/admin/data/imports/{id}/publish').status_code==409
    assert client.post(f'/api/v1/admin/data/imports/{id}/review',json={
        'official_url':'https://example.com/looks-official.pdf','document_sha256':'a'*64,
        'publication_date':'2025-08-10','review_notes':'Verified against the original KCET PDF by a reviewer.','confirmed':True}).status_code==422
    review=client.post(f'/api/v1/admin/data/imports/{id}/review',json={
        'official_url':'https://cetonline.karnataka.gov.in/kea/2025.pdf','document_sha256':'a'*64,
        'publication_date':'2025-08-10','review_notes':'Manually compared exact ranks and round against PDF.','confirmed':True})
    assert review.status_code==200,review.text
    assert client.post(f'/api/v1/admin/data/imports/{id}/publish').status_code==200
    with SessionLocal() as db:
        row=db.scalar(select(AdmissionCutoff).where(AdmissionCutoff.source_id==id))
        assert row.closing_rank == Decimal('53340.5')
        assert db.scalar(select(AdmissionSource).where(AdmissionSource.id==id)).is_current
    client.post('/api/v1/auth/logout',json={})


def test_legacy_publish_blocked(client):
    _admin(client)
    r=client.post('/api/v1/admin/imports/anything/publish')
    assert r.status_code==410
    client.post('/api/v1/auth/logout',json={})


def test_fractional_rank_validation_rejects_truncation(client):
    _admin(client)
    raw=b'exam,year,round,college_code,college,branch_code,branch,category,closing_rank\nKCET,2025,ROUND 2,E123,X,CSE,Computer Science,GM,53340.1234567\n'
    r=client.post('/api/v1/admin/data/imports',data={'quota':'GENERAL'},files={'file':('bad-fraction.csv',raw)})
    assert r.status_code==201,r.text
    assert r.json()['errors']
    assert client.post('/api/v1/admin/data/imports/'+r.json()['id']+'/publish').status_code==409
    client.post('/api/v1/auth/logout',json={})

def test_reviewed_report_uses_exact_decimal_and_source_link(client):
    from types import SimpleNamespace
    from app.features.predictions.service import generate_result
    with SessionLocal() as db:
        p=SimpleNamespace(exam='KCET',category='GM',rank=53000,interests=[])
        result=generate_result(db,p)
    verified=[x for x in result['recommendations'] if x['college_code']=='E123']
    assert len(verified)==1
    assert verified[0]['closing_rank']=='53340.5'
    assert verified[0]['is_demo'] is False
    assert verified[0]['source_url'].startswith('https://cetonline.karnataka.gov.in/')


def test_student_cannot_stage_or_publish(client):
    client.cookies.clear()
    student_login(client,'stage-denied@example.org')
    assert client.get('/api/v1/admin/data/imports').status_code==404
    assert client.post('/api/v1/admin/data/imports/invalid/publish').status_code==404
    client.post('/api/v1/auth/logout',json={})
