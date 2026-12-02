import time

ORIGIN = {'Origin': 'http://localhost:5173'}


def test_assistant_answers_instantly_without_api_key(client):
    start = time.monotonic()
    r = client.post('/api/v1/assistant/chat', headers=ORIGIN,
                    json={'messages': [{'role': 'user', 'content': 'How much does a report cost?'}]})
    assert r.status_code == 200
    assert '₹49' in r.text
    assert time.monotonic() - start < 3


def test_assistant_rejects_conversation_ending_with_assistant(client):
    r = client.post('/api/v1/assistant/chat', headers=ORIGIN,
                    json={'messages': [{'role': 'user', 'content': 'hi'}, {'role': 'assistant', 'content': 'hello'}]})
    assert r.status_code == 422


def test_assistant_status(client):
    r = client.get('/api/v1/assistant/status')
    assert r.status_code == 200 and 'live_model' in r.json()
