"""Shortlists must never expose or fabricate admission data, or bypass payment."""
from app.core.database import SessionLocal
from app.core.models import Prediction
from sqlalchemy import select


def login(client, email):
    request = client.post('/api/v1/auth/otp/request', json={'email': email})
    assert request.status_code == 200, request.text
    verified = client.post('/api/v1/auth/otp/verify',
                           json={'email': email, 'code': request.json()['demo_code']})
    assert verified.status_code == 200, verified.text


def new_draft(client):
    r = client.post('/api/v1/predictions/draft',
                    json={'exam': 'KCET', 'rank': 24000, 'category': 'GM'})
    assert r.status_code == 201, r.text
    return r.json()['id']


def pay_demo(client, pred_id):
    versions = client.get('/api/v1/legal/documents').json()['documents']
    consent = client.post('/api/v1/legal/acceptances', json={
        'prediction_id': pred_id, 'terms_version': versions['terms']['version'],
        'privacy_version': versions['privacy']['version'],
        'terms_accepted': True, 'disclaimer_ack': True,
    })
    assert consent.status_code == 201, consent.text
    order = client.post('/api/v1/payments/create-order', json={'prediction_id': pred_id})
    assert order.status_code == 200, order.text
    paid = client.post('/api/v1/payments/demo/confirm/' + order.json()['order_id'])
    assert paid.status_code == 200, paid.text


def test_shortlist_lifecycle_and_compare(client):
    login(client, 'shortlist-owner@example.org')
    pred_id = new_draft(client)
    url = '/api/v1/predictions/' + pred_id
    assert client.get(url + '/shortlist').status_code == 402
    assert client.put(url + '/shortlist', json={'programme_ids': []}).status_code == 402
    assert client.post(url + '/compare', json={'programme_ids': ['a', 'b']}).status_code == 402
    pay_demo(client, pred_id)

    original = client.get(url).json()['result']
    programmes = original['recommendations']
    assert len(programmes) >= 3
    ids = [p['programme_id'] for p in programmes[:3]]
    assert len(set(ids)) == 3
    assert all(len(uid) == 24 for uid in ids)
    assert original['shortlist_programme_ids'] == []
    assert client.get(url + '/shortlist').json()['count'] == 0

    saved = client.put(url + '/shortlist', json={'programme_ids': ids[:2]})
    assert saved.status_code == 200, saved.text
    assert saved.json()['programme_ids'] == ids[:2]
    assert saved.json()['count'] == 2
    assert saved.json()['limit'] == 20
    assert client.get(url + '/shortlist').json()['programme_ids'] == ids[:2]
    assert client.get(url).json()['result']['shortlist_programme_ids'] == ids[:2]
    assert client.get(url).json()['result']['recommendations'] == programmes

    compared = client.post(url + '/compare', json={'programme_ids': ids[:2]})
    assert compared.status_code == 200, compared.text
    assert compared.json()['count'] == 2
    assert [p['programme_id'] for p in compared.json()['programmes']] == ids[:2]
    assert 'Placements' in compared.json()['unverified_fields']
    assert 'not guaranteed' in compared.json()['disclaimer']
    assert compared.json()['is_demo'] is True
    three = client.post(url + '/compare', json={'programme_ids': ids})
    assert three.status_code == 200
    assert three.json()['count'] == 3

    # Full replacement means remove and reorder are deterministic.
    assert client.put(url + '/shortlist', json={'programme_ids': ids[1:2]}).status_code == 200
    assert client.get(url + '/shortlist').json()['programme_ids'] == ids[1:2]
    assert client.put(url + '/shortlist', json={'programme_ids': []}).status_code == 200
    assert client.get(url + '/shortlist').json()['count'] == 0
    client.post('/api/v1/auth/logout', json={})


def test_invalid_ids_and_number_limits(client):
    login(client, 'shortlist-invalid@example.org')
    pred_id = new_draft(client)
    pay_demo(client, pred_id)
    url = '/api/v1/predictions/' + pred_id
    items = client.get(url).json()['result']['recommendations']
    ids = [p['programme_id'] for p in items[:3]]
    assert client.put(url + '/shortlist', json={'programme_ids': [ids[0], ids[0]]}).status_code == 422
    assert client.put(url + '/shortlist', json={'programme_ids': ['made-up']}).status_code == 422
    assert client.post(url + '/compare', json={'programme_ids': [ids[0]]}).status_code == 422
    assert client.post(url + '/compare', json={'programme_ids': []}).status_code == 422
    assert client.post(url + '/compare', json={'programme_ids': [ids[0], ids[0]]}).status_code == 422
    assert client.post(url + '/compare', json={'programme_ids': ids + ['made-up']}).status_code == 422
    assert client.post(url + '/compare', json={'programme_ids': ['made-up', ids[0]]}).status_code == 422
    assert client.get(url + '/shortlist').json()['programme_ids'] == []
    client.post('/api/v1/auth/logout', json={})


def test_max_twenty_and_snapshot_immutability(client):
    login(client, 'shortlist-twenty@example.org')
    pred_id = new_draft(client)
    pay_demo(client, pred_id)
    # Test-only synthetic fixture, deliberately not an official import or source record.
    with SessionLocal() as db:
        p = db.get(Prediction, pred_id)
        original = p.result
        p.result = {**original, 'recommendations': [
            {'college_code': 'DEMO%03d' % i, 'college': 'Synthetic college %d' % i,
             'branch_code': 'CSE', 'branch': 'Synthetic CSE', 'year': 2025,
             'round': 'Round 1', 'category': 'GM', 'quota': 'GENERAL',
             'closing_rank': 2000 + i, 'is_demo': True, 'fit': 'historically_within'}
            for i in range(21)]}
        db.commit()
    url = '/api/v1/predictions/' + pred_id
    ids = [p['programme_id'] for p in client.get(url).json()['result']['recommendations']]
    assert len(set(ids)) == 21
    assert client.put(url + '/shortlist', json={'programme_ids': ids}).status_code == 422
    success = client.put(url + '/shortlist', json={'programme_ids': ids[:20]})
    assert success.status_code == 200, success.text
    assert success.json()['count'] == 20
    again = client.put(url + '/shortlist', json={'programme_ids': ids[:20]})
    assert again.status_code == 200
    assert client.get(url + '/shortlist').json()['count'] == 20
    with SessionLocal() as db:
        snapshot = db.get(Prediction, pred_id).result
        assert snapshot['shortlist_programme_ids'] == ids[:20]
        assert len(snapshot['recommendations']) == 21
    client.post('/api/v1/auth/logout', json={})


def test_student_ownership_and_authentication(client):
    login(client, 'shortlist-private-owner@example.org')
    pred_id = new_draft(client)
    pay_demo(client, pred_id)
    url = '/api/v1/predictions/' + pred_id
    ids = [p['programme_id'] for p in client.get(url).json()['result']['recommendations'][:2]]
    client.post('/api/v1/auth/logout', json={})
    assert client.get(url + '/shortlist').status_code == 401
    assert client.put(url + '/shortlist', json={'programme_ids': ids}).status_code == 401
    assert client.post(url + '/compare', json={'programme_ids': ids}).status_code == 401
    login(client, 'shortlist-attacker@example.org')
    assert client.get(url + '/shortlist').status_code == 404
    assert client.put(url + '/shortlist', json={'programme_ids': ids}).status_code == 404
    assert client.post(url + '/compare', json={'programme_ids': ids}).status_code == 404
    assert client.get(url).status_code == 404
    client.post('/api/v1/auth/logout', json={})


def test_admin_cannot_use_student_shortlist(client):
    login = client.post('/api/v1/auth/admin/login', json={
        'email': 'root-test@example.com', 'password': 'StrongTestPassword123!'})
    assert login.status_code == 200
    # A console sign-in is not a student sign-in, so this is refused before any lookup.
    r = client.put('/api/v1/predictions/any/shortlist', json={'programme_ids': []})
    assert r.status_code == 401
    client.post('/api/v1/auth/admin/logout', json={})
