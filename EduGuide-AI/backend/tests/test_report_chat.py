"""Report AI must remain owned, paid, quota-limited and source-grounded."""
import json
from datetime import datetime, timedelta, timezone

from app.core.database import SessionLocal
from app.core.models import ChatMessage
from app.features.chat import routes as chat_routes
from app.features.chat.service import safe_segment, prompt_messages
from app.features.predictions.shortlist import DISCLAIMER as SHORTLIST_DISCLAIMER
from test_shortlist_compare import login, new_draft, pay_demo


class FakeResponse:
    def raise_for_status(self):
        pass
    def iter_lines(self):
        yield json.dumps({'message': {'content': 'Your report shows historical comparisons. '}, 'done': False})
        yield json.dumps({'message': {'content': 'Please confirm details with official KEA notices.'}, 'done': True})
    def __enter__(self):
        return self
    def __exit__(self, *args):
        pass


class FakeClient:
    def __init__(self, *args, **kwargs):
        pass
    def __enter__(self):
        return self
    def __exit__(self, *args):
        pass
    def stream(self, *args, **kwargs):
        assert kwargs['json']['stream'] is True
        assert kwargs['json']['think'] is False
        assert kwargs['json']['messages'][0]['role'] == 'system'
        return FakeResponse()


def test_chat_requires_payment_and_is_private(client, monkeypatch):
    login(client, 'chat-owner@example.org')
    draft = new_draft(client)
    assert client.post('/api/v1/chat/sessions', json={'prediction_id': draft}).status_code == 402
    pay_demo(client, draft)
    created = client.post('/api/v1/chat/sessions', json={'prediction_id': draft})
    assert created.status_code == 201, created.text
    sid = created.json()['id']
    assert client.post('/api/v1/chat/sessions', json={'prediction_id': draft}).json()['id'] == sid
    h = client.get('/api/v1/chat/'+sid+'/history')
    assert h.status_code == 200
    assert h.json()['report_context']['is_demo'] is True
    assert h.json()['report_context']['sources']
    assert 'not guaranteed' in h.json()['report_context']['disclaimer']
    monkeypatch.setattr(chat_routes.settings, 'ollama_url', '')
    assert client.post('/api/v1/chat/'+sid+'/messages/stream', json={'question': 'What about branches?'}).status_code == 503
    client.post('/api/v1/auth/logout', json={})

    login(client, 'chat-intruder@example.org')
    assert client.get('/api/v1/chat/'+sid+'/history').status_code == 404
    assert client.post('/api/v1/chat/sessions', json={'prediction_id': draft}).status_code == 404
    monkeypatch.setattr(chat_routes.settings, 'ollama_url', 'http://ollama:11434')
    assert client.post('/api/v1/chat/'+sid+'/messages/stream', json={'question': 'Steal report details'}).status_code == 404
    client.post('/api/v1/auth/logout', json={})
    monkeypatch.setattr(chat_routes.settings, 'ollama_url', '')


def test_stream_saves_history_and_uses_report_only(client, monkeypatch):
    monkeypatch.setattr(chat_routes.settings, 'ollama_url', 'http://ollama:11434')
    monkeypatch.setattr(chat_routes.httpx, 'Client', FakeClient)
    login(client, 'chat-stream@example.org')
    pid = new_draft(client)
    pay_demo(client, pid)
    sid = client.post('/api/v1/chat/sessions',json={'prediction_id':pid}).json()['id']
    url = '/api/v1/chat/'+sid+'/messages/stream'
    response = client.post(url, json={'question':'Can you explain my report?'})
    assert response.status_code == 200, response.text
    assert response.headers['content-type'].startswith('text/event-stream')
    assert 'event: meta' in response.text
    assert 'event: delta' in response.text
    assert 'event: done' in response.text
    assert 'Your report shows historical comparisons.' in response.text
    history = client.get('/api/v1/chat/'+sid+'/history').json()
    assert [m['role'] for m in history['messages']] == ['user', 'assistant']
    assert history['used_today'] == 1
    assert len(history['report_context']['sources']) > 0
    assert client.post(url, json={'question': 'x'}).status_code == 422
    assert client.post(url, json={'question': 'a'*1001}).status_code == 422
    client.post('/api/v1/auth/logout',json={})


def test_daily_limit_and_busy_prevents_new_stream(client, monkeypatch):
    monkeypatch.setattr(chat_routes.settings, 'ollama_url', 'http://ollama:11434')
    login(client, 'chat-quota@example.org')
    pid = new_draft(client)
    pay_demo(client, pid)
    sid = client.post('/api/v1/chat/sessions',json={'prediction_id':pid}).json()['id']
    url = '/api/v1/chat/'+sid+'/messages/stream'
    with SessionLocal() as db:
        db.add(ChatMessage(session_id=sid, role='user', status='pending', content='still processing'))
        db.commit()
    assert client.post(url, json={'question': 'New question'}).status_code == 409
    with SessionLocal() as db:
        msg=db.query(ChatMessage).filter_by(session_id=sid,status='pending').first()
        msg.status='completed';msg.created_at=datetime.now(timezone.utc)-timedelta(minutes=10)
        for i in range(19):
            db.add(ChatMessage(session_id=sid,role='user',status='completed',content=f'Question {i}',
                               created_at=datetime.now(timezone.utc)-timedelta(minutes=10)))
        db.commit()
    assert client.post(url, json={'question': 'New question'}).status_code == 429
    assert client.get('/api/v1/chat/'+sid+'/history').json()['used_today'] == 20
    assert client.get('/api/v1/predictions/'+pid).status_code == 200
    client.post('/api/v1/auth/logout',json={})


def test_strips_invented_numbers_and_guarantees():
    assert safe_segment('You will definitely get a seat.') != 'You will definitely get a seat.'
    assert '53340' not in safe_segment('Closing rank is 53340.')
    assert 'Closing rank is' in safe_segment('Closing rank is 53340.')
    assert safe_segment('Admission is not guaranteed.') == 'Admission is not guaranteed.'
    assert safe_segment('Please consult the official document.') == 'Please consult the official document.'


def test_no_cross_user_context_in_prompt():
    class Report:
        exam='KCET';rank=1200;category='GM';interests=['Robotics']
        result={'recommendations':[{'college':'Example', 'branch':'ECE', 'closing_rank':1200,
                                      'year':2025, 'round':'Round 2', 'source_type':'REVIEWED HISTORICAL DOCUMENT'}],
                'is_demo':False}
    prompt=prompt_messages(Report(), [], 'What is my fit?')
    assert 'user_id' not in prompt[0]['content']
    assert 'payment' not in prompt[0]['content']
    assert '123456@example.com' not in prompt[0]['content']
    assert prompt[0]['role']=='system' and prompt[-1]['role']=='user'


def test_ollama_offline_fallback(client, monkeypatch):
    import httpx
    class Offline:
        def __init__(self,*args,**kwargs):pass
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def stream(self,*args,**kwargs):raise httpx.ConnectError('offline')
    monkeypatch.setattr(chat_routes.settings, 'ollama_url','http://ollama:11434')
    monkeypatch.setattr(chat_routes.httpx, 'Client', Offline)
    login(client, 'chat-offline@example.org')
    pid=new_draft(client)
    pay_demo(client,pid)
    sid=client.post('/api/v1/chat/sessions',json={'prediction_id':pid}).json()['id']
    response=client.post('/api/v1/chat/'+sid+'/messages/stream',json={'question':'Explain the result'})
    assert response.status_code==200
    assert 'event: error' in response.text
    assert client.get('/api/v1/chat/'+sid+'/history').json()['used_today']==0
    assert client.get('/api/v1/predictions/'+pid).status_code==200
    client.post('/api/v1/auth/logout',json={})

def test_chat_prompt_uses_canonical_fit_names():
    from types import SimpleNamespace
    from app.features.chat.service import prompt_messages

    prediction = SimpleNamespace(
        exam='KCET',
        rank=1000,
        category='GM',
        interests=[],
        result={
            'is_demo': True,
            'recommendations': [],
            'methodology': 'Historical comparison only.',
        },
    )

    system = prompt_messages(
        prediction,
        [],
        'Explain the fit labels.',
    )[0]['content']

    assert 'Safer' in system
    assert 'Target' in system
    assert 'Reach' in system
    assert 'synthetic demonstration' in system
    assert 'under 140 words' in system

def test_chat_output_quality_guard():
    from app.features.chat.service import safe_segment

    result = safe_segment(
        'Historically Within in KCET 2026 Round 1 has a high probability of selection.'
    )

    assert 'Safer' in result
    assert 'Historically Within' not in result
    assert '2026' not in result
    assert 'high probability' not in result.lower()
    assert 'sourced value shown in your report' not in result
    assert 'relevant counselling round' in result


def test_fit_prompt_has_final_response_contract():
    from types import SimpleNamespace
    from app.features.chat.service import prompt_messages

    prediction = SimpleNamespace(
        exam='KCET',
        rank=1000,
        category='GM',
        interests=[],
        result={
            'is_demo': True,
            'recommendations': [],
            'methodology': 'Historical comparison only.',
        },
    )

    system = prompt_messages(
        prediction,
        [],
        'Explain Safer Target and Reach.',
    )[0]['content']

    assert 'FINAL_FIT_RESPONSE_CONTRACT' in system
    assert 'no more than 90 words' in system
    assert 'Admission is not guaranteed.' in system

def test_fit_label_explainer_is_deterministic():
    from app.features.chat.routes import (
        _fit_label_answer,
        _is_fit_label_explainer,
    )

    assert _is_fit_label_explainer(
        'What do Safer, Target and Reach mean?'
    )

    assert _is_fit_label_explainer(
        'How should I interpret my historical cutoff fit?'
    )

    assert not _is_fit_label_explainer(
        'Compare CSE and ECE for my interests.'
    )

    answer = _fit_label_answer({'is_demo': True})

    assert 'Safer:' in answer
    assert 'Target:' in answer
    assert 'Reach:' in answer

    assert 'Historically Within' not in answer
    assert 'Near Historical Cutoff' not in answer
    assert 'Historically Above' not in answer

    assert 'probability' not in answer.lower()
    assert 'chance' not in answer.lower()

    assert 'genuine preference' in answer
    assert 'official KEA or COMEDK' in answer

    assert answer.endswith(
        'Admission is not guaranteed.'
    )


def test_fit_explainer_does_not_require_ollama(
    client,
    monkeypatch,
):
    from app.features.chat import routes as chat_routes

    login(
        client,
        'fit-explainer@example.org',
    )

    draft = new_draft(client)
    pay_demo(client, draft)

    created = client.post(
        '/api/v1/chat/sessions',
        json={'prediction_id': draft},
    )

    assert created.status_code == 201

    sid = created.json()['id']

    monkeypatch.setattr(
        chat_routes.settings,
        'ollama_url',
        '',
    )

    response = client.post(
        '/api/v1/chat/' + sid + '/messages/stream',
        json={
            'question':
                'What do Safer, Target and Reach mean?'
        },
    )

    assert response.status_code == 200

    body = response.text

    assert 'event: done' in body
    assert 'Safer:' in body
    assert 'Target:' in body
    assert 'Reach:' in body

    assert (
        'Admission is not guaranteed.'
        in body
    )

    assert (
        'I cannot verify that claim'
        not in body
    )

    history = client.get(
        '/api/v1/chat/' + sid + '/history'
    )

    assert history.status_code == 200

    messages = history.json()['messages']

    assert any(
        m['role'] == 'assistant'
        and 'Safer:' in m['content']
        for m in messages
    )
