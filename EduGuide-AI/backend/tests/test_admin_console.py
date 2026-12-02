import json

import pytest

from app.core.activity import flush

ORIGIN = {'Origin': 'http://localhost:5173'}


@pytest.fixture(autouse=True, scope='module')
def leave_no_trace(client):
    """These tests sign in several times; restore rate-limit counters and the signed-out
    session afterwards so later test files see the same state as before."""
    from app.core import otp_store
    before = {k: dict(v) for k, v in otp_store._mem.items() if k.startswith('rate:')}
    yield
    for key in [k for k in otp_store._mem if k.startswith('rate:')]:
        del otp_store._mem[key]
    otp_store._mem.update(before)
    client.cookies.clear()


def admin_login(client):
    r = client.post('/api/v1/auth/admin/login', headers=ORIGIN,
                    json={'email': 'root-test@example.com', 'password': 'StrongTestPassword123!'})
    assert r.status_code == 200, r.text


def test_activity_is_logged_and_searchable(client):
    # a student signs in (OTP) and asks the assistant something
    code = client.post('/api/v1/auth/otp/request', headers=ORIGIN,
                       json={'email': 'console-student@example.org'}).json()['demo_code']
    assert client.post('/api/v1/auth/otp/verify', headers=ORIGIN,
                       json={'email': 'console-student@example.org', 'code': code}).status_code == 200
    client.post('/api/v1/assistant/chat', headers=ORIGIN,
                json={'messages': [{'role': 'user', 'content': 'How much does a report cost?'}]})
    client.post('/api/v1/auth/logout', headers=ORIGIN, json={})
    client.post('/api/v1/auth/admin/login', headers=ORIGIN,
                json={'email': 'root-test@example.com', 'password': 'wrong-password'})
    admin_login(client)
    flush()

    logs = client.get('/api/v1/admin/logs', params={'window': '1h', 'page_size': 200}).json()
    events = {item['event'] for item in logs['items']}
    assert {'otp_requested', 'student_signed_up', 'chat_answered', 'admin_login_failed',
            'admin_signed_in', 'request'} <= events
    assert logs['total'] >= len(logs['items'])

    # every API request carries method, path, status and timing
    request = next(i for i in logs['items'] if i['event'] == 'request' and i['path'] == '/api/v1/auth/otp/verify')
    assert request['method'] == 'POST' and request['status_code'] == 200 and request['duration_ms'] is not None

    # secrets never reach the log
    dumped = json.dumps(logs)
    assert code not in dumped and 'wrong-password' not in dumped

    # filters
    auth_only = client.get('/api/v1/admin/logs', params={'category': 'auth', 'window': '1h'}).json()
    assert auth_only['items'] and all(i['category'] == 'auth' for i in auth_only['items'])
    warnings = client.get('/api/v1/admin/logs', params={'level': 'warning', 'window': '1h'}).json()
    assert all(i['level'] == 'warning' for i in warnings['items'])
    found = client.get('/api/v1/admin/logs', params={'q': 'console-student', 'window': '1h'}).json()
    assert found['items']

    # detail with related entries from the same request
    chat = next(i for i in logs['items'] if i['event'] == 'chat_answered')
    detail = client.get('/api/v1/admin/logs/' + chat['id']).json()
    assert detail['details']['question'] == 'How much does a report cost?'
    assert detail['details']['answer_chars'] > 0


def test_summary_export_and_system(client):
    admin_login(client)
    summary = client.get('/api/v1/admin/logs/summary', params={'window': '24h'}).json()
    assert len(summary['timeline']) == 24 and summary['requests'] > 0
    assert set(summary['by_level']) == {'info', 'warning', 'error'}

    export = client.get('/api/v1/admin/logs/export', params={'window': '24h'})
    assert export.status_code == 200 and export.text.startswith('created_at,level,category')

    system = client.get('/api/v1/admin/system').json()
    assert system['email']['mode'] == 'simulated' and system['payments']['price_inr'] == 49


def test_logs_require_super_admin(client):
    # check signed-out access without disturbing the shared session other test files rely on
    saved = dict(client.cookies)
    client.cookies.clear()
    try:
        assert client.get('/api/v1/admin/logs').status_code == 401
    finally:
        client.cookies.update(saved)
