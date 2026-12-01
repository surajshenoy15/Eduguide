"""Mentor MVP tests: no fabricated mentors, owner isolation and slot locks."""
from datetime import datetime, timedelta, timezone
from io import BytesIO

import pytest
from app.core import otp_store

@pytest.fixture(autouse=True)
def isolate_test_rate_limits():
    # Previous module tests share this session-scoped TestClient and in-memory limiter.
    with otp_store._lock:
        for key in list(otp_store._mem):
            if key.startswith('rate:'):
                del otp_store._mem[key]

def student_login(client, email):
    req = client.post('/api/v1/auth/otp/request', json={'email': email})
    assert req.status_code == 200, req.text
    verify = client.post('/api/v1/auth/otp/verify', json={
        'email': email, 'code': req.json()['demo_code']})
    assert verify.status_code == 200, verify.text
    return verify.json()['user']


def admin_login(c):
    r = c.post('/api/v1/auth/admin/login', json={
        'email': 'root-test@example.com', 'password': 'StrongTestPassword123!'})
    assert r.status_code == 200, r.text


def logout(c):
    assert c.post('/api/v1/auth/logout', json={}).status_code == 200


def test_vetted_mentor_booking_and_privacy(client):
    # Invitee verifies own account first, then admin proposes profile.
    student_login(client, 'mentor-phase5@example.org')
    logout(client)
    admin_login(client)
    payload = {'email': 'mentor-phase5@example.org', 'name': 'Example Mentor',
        'college': 'Example Institute', 'branch': 'Mechanical Engineering',
        'bio': 'I help students understand how to compare branches.',
        'expertise': ['College choice', 'Engineering branches'], 'languages': ['English', 'Kannada']}
    p = client.post('/api/v1/admin/mentors', json=payload)
    assert p.status_code == 201, p.text
    mentor_id = p.json()['id']
    # Newly created / unverified mentors cannot appear publicly.
    assert client.get('/api/v1/mentors').json()['mentors'] == []
    assert client.get('/api/v1/mentors/' + mentor_id).status_code == 404
    premature = client.post('/api/v1/admin/mentors/' + mentor_id + '/approve', json={
        'evidence_id': 'none', 'identity_and_college_verified': True})
    assert premature.status_code == 422
    proof = client.post('/api/v1/admin/mentors/' + mentor_id + '/evidence',
        files={'file': ('id.pdf', BytesIO(b'%PDF-1.4\nTest only'), 'application/pdf')})
    assert proof.status_code == 201, proof.text
    approved = client.post('/api/v1/admin/mentors/' + mentor_id + '/approve', json={
        'evidence_id': proof.json()['id'], 'identity_and_college_verified': True})
    assert approved.status_code == 200, approved.text
    assert client.get('/api/v1/mentors/' + mentor_id).status_code == 200
    public = client.get('/api/v1/mentors').json()['mentors'][0]
    assert public['verified'] is True
    assert 'email' not in public and 'object_key' not in public
    logout(client)

    # Only profile owner creates times.
    student_login(client, 'mentor-phase5@example.org')
    start = datetime.now(timezone.utc) + timedelta(days=3)
    slot_payload = {'starts_at': start.isoformat(),
                    'ends_at': (start + timedelta(minutes=40)).isoformat(),
                    'timezone': 'Asia/Kolkata'}
    newslot = client.post('/api/v1/mentors/me/slots', json=slot_payload)
    assert newslot.status_code == 201, newslot.text
    slot_id = newslot.json()['id']
    later_start = start + timedelta(hours=2)
    later_payload = {'starts_at': later_start.isoformat(),
                     'ends_at': (later_start + timedelta(minutes=40)).isoformat(),
                     'timezone': 'Asia/Kolkata'}
    later_slot = client.post('/api/v1/mentors/me/slots', json=later_payload)
    assert later_slot.status_code == 201, later_slot.text
    later_id = later_slot.json()['id']
    assert client.post('/api/v1/mentors/me/slots', json=slot_payload).status_code == 409
    logout(client)

    student_login(client, 'student-phase5@example.org')
    r = client.post('/api/v1/mentor-requests', json={
        'mentor_id': mentor_id, 'slot_id': slot_id,
        'topic': 'Engineering branch selection', 'note': 'Which questions should I ask?'})
    assert r.status_code == 201, r.text
    request_id = r.json()['id']
    assert r.json()['status'] == 'REQUESTED'
    assert not r.json()['report_shared']
    assert client.post('/api/v1/mentor-requests', json={
        'mentor_id': mentor_id, 'slot_id': slot_id,
        'topic': 'Another appointment at same time'}).status_code == 409
    assert client.get('/api/v1/mentor-requests/mine').json()[0]['id'] == request_id
    moved = client.post('/api/v1/mentor-requests/'+request_id+'/reschedule',
        json={'slot_id': later_id})
    assert moved.status_code == 200, moved.text
    assert moved.json()['slot']['id'] == later_id
    detail = client.get('/api/v1/mentors/'+mentor_id).json()
    assert any(slot['id'] == slot_id for slot in detail['slots'])  # released old slot
    assert not any(slot['id'] == later_id for slot in detail['slots'])  # reserved new slot
    logout(client)

    # A different student cannot view, cancel, change or review another booking.
    student_login(client, 'other-phase5@example.org')
    assert client.get('/api/v1/mentor-requests/mine').json() == []
    assert client.get('/api/v1/admin/mentors').status_code == 403
    assert client.get('/api/v1/admin/mentor-requests/feedback').status_code == 403
    assert client.post('/api/v1/mentor-requests/' + request_id + '/cancel').status_code == 404
    assert client.post('/api/v1/mentor-requests/' + request_id + '/feedback', json={
        'rating': 5, 'feedback': 'Very helpful discussion.'}).status_code == 404
    logout(client)

    # An authenticated profile owner confirms and completes without seeing the private report.
    student_login(client, 'mentor-phase5@example.org')
    assigned = client.get('/api/v1/mentor-requests/assigned')
    assert assigned.status_code == 200
    assert assigned.json()[0]['id'] == request_id
    assert 'student_email' not in assigned.json()[0]
    assert 'report_id' not in assigned.json()[0]
    confirm = client.post('/api/v1/mentor-requests/' + request_id + '/decision', json={
        'status': 'CONFIRMED', 'meeting_url': 'https://meet.example.org/private-room'})
    assert confirm.status_code == 200, confirm.text
    assert confirm.json()['meeting_url'] == 'https://meet.example.org/private-room'
    closed = client.post('/api/v1/mentor-requests/' + request_id + '/decision', json={
        'status': 'COMPLETED'})
    assert closed.status_code == 200
    assert client.post('/api/v1/mentor-requests/' + request_id + '/decision', json={
        'status': 'CONFIRMED', 'meeting_url': 'https://meet.example.org/another'}).status_code == 409
    logout(client)

    student_login(client, 'student-phase5@example.org')
    review = client.post('/api/v1/mentor-requests/' + request_id + '/feedback', json={
        'rating': 5, 'feedback': 'Clear guidance and useful discussion.', 'complaint': False})
    assert review.status_code == 201, review.text
    assert client.post('/api/v1/mentor-requests/' + request_id + '/feedback', json={
        'rating': 5, 'feedback': 'Duplicate feedback'}).status_code == 409
    logout(client)

    admin_login(client)
    assert client.get('/api/v1/admin/mentor-requests/feedback').status_code == 200
    assert client.post('/api/v1/admin/mentors/' + mentor_id + '/disable', json={
        'reason': 'Temporary administrative restriction'}).status_code == 200
    assert client.get('/api/v1/mentors/' + mentor_id).status_code == 404
    logout(client)


def test_anonymous_and_unauthorized_admin(client):
    logout(client)
    assert client.get('/api/v1/mentors').status_code == 200
    assert client.post('/api/v1/admin/mentors', json={}).status_code == 401
    assert client.post('/api/v1/mentor-requests', json={}).status_code == 401
