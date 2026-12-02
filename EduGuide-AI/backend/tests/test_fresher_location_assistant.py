import pytest

from app.features.assistant.college_context import college_rows, display_block
from app.features.assistant.routes import _offline_answer
from app.features.career.fresher_sources import engineering_role, fresher_stage, min_years
from app.features.predictions.college_location import requested_cities

ORIGIN = {'Origin': 'http://localhost:5173'}


# ---------- fresher job classification ----------

@pytest.mark.parametrize('title,kind,text,expected', [
    ('Software Engineering Intern', 'internship', '', 'internship'),
    ('Graduate Engineer Trainee', 'job', '', 'entry_level'),
    ('Associate Software Engineer', 'job', '', 'entry_level'),
    ('Software Engineer', 'job', 'Open to freshers and 2025 batch graduates', 'entry_level'),
    ('Software Engineer', 'job', 'We need 3+ years of experience in Java', 'experienced'),
    ('Senior Software Engineer', 'job', '', 'experienced'),
    ('IN_RBAI_Senior Engineer', 'job', '', 'experienced'),
    ('Engineering Manager', 'job', '', 'experienced'),
    ('Diploma Apprentice - Mechanical', 'job', '', 'apprenticeship'),
    ('Software Engineer', 'job', '', 'unspecified'),
])
def test_fresher_stage(title, kind, text, expected):
    assert fresher_stage(title, kind, text) == expected


def test_min_years_reads_experience_near_word():
    assert min_years('Requires 0-1 years of experience') == 0
    assert min_years('5 years of experience preferred') == 5
    assert min_years('Founded 20 years ago') is None


def test_engineering_role_filter():
    assert engineering_role('Backend Developer')
    assert engineering_role('VLSI Verification Intern')
    assert not engineering_role('Account Executive')
    assert not engineering_role('HR Business Partner')


def test_fresher_browse_never_returns_experienced(client):
    r = client.get('/api/v1/career/opportunities', params={'kind': 'job', 'stage': 'fresher'})
    assert r.status_code == 200
    for row in r.json().get('items', []):
        assert row.get('career_stage') != 'experienced'


# ---------- optional location preference ----------

def test_requested_cities_is_optional():
    assert requested_cities('Any') is None
    assert requested_cities('') is None


def test_requested_cities_parses_list_and_aliases():
    cities = requested_cities('Bangalore, Mysore, Bengaluru')
    assert cities and len(cities) == 2


def test_requested_cities_caps_at_five():
    with pytest.raises(ValueError):
        requested_cities('Bengaluru, Mysuru, Mangaluru, Belagavi, Hubballi, Udupi')


def test_location_options_endpoint(client):
    r = client.get('/api/v1/predictions/simple/locations')
    assert r.status_code == 200


# ---------- assistant college comparisons ----------

def test_college_pairs_follow_the_question():
    rows = college_rows('RVCE EC branch is better or MSRIT cse is better?')
    assert [(r['college'], r['branch']) for r in rows] == [
        ('RVCE', 'Electronics & Communication (ECE)'), ('MSRIT', 'Computer Science (CSE)')]
    assert all(r['kcet'] for r in rows)


def test_grounded_comparison_names_lower_closing_rank():
    rows = college_rows('compare bmsce and pes cse')
    top = min((r for r in rows if r['kcet']), key=lambda r: r['kcet'])
    answer = _offline_answer('compare bmsce and pes cse', rows)
    assert answer.startswith(f"**{top['college']} CSE** was in higher demand")
    assert 'Most competitive' not in display_block(rows, verdict=False)


def test_assistant_streams_college_data_without_model(client):
    r = client.post('/api/v1/assistant/chat', headers=ORIGIN,
                    json={'messages': [{'role': 'user', 'content': 'RVCE CSE vs MSRIT CSE which is better'}]})
    assert r.status_code == 200
    assert '2025 closing ranks' in r.text and 'RVCE CSE' in r.text


# ---------- stricter fresher checks (descriptions decide) ----------

@pytest.mark.parametrize('title,text,label,expected', [
    ('Graduate Design Engineer', 'A minimum of 3 to 5 year of experience in design work is required', '', 'experienced'),
    ('HiL Test Engineer', 'Experience :1-3 years Mandatory/required', 'Entry Level', 'experienced'),
    ('MES Application Engineer', 'Proven knowledge and hands-on experience with MES', 'Entry Level', 'experienced'),
    ('Assistant Designer - BIM', 'Candidates must have B.Tech. with 0- 2 years of experience', '', 'entry_level'),
    ('Trainee - BIM', 'For a Civil Engineering graduate, working alongside experienced engineers', '', 'entry_level'),
    ('Software Engineer', 'A 4 year degree in engineering; experience with Python is a plus', '', 'unspecified'),
])
def test_fresher_stage_reads_descriptions(title, text, label, expected):
    assert fresher_stage(title, 'job', text, '', label) == expected


def test_non_engineering_titles_filtered():
    assert not engineering_role('Technical content writer')
    assert engineering_role('IT Test Automation Engineer')


# ---------- assistant remembers context and finds any college ----------

from app.features.assistant.college_context import analyse


def test_rank_and_college_carry_across_messages():
    prior = ['i got 46000 rank in 2023 .so can i get into GAT']
    gat = analyse(prior[0])
    assert gat.mode == 'eligibility' and gat.rank == 46000 and gat.colleges[0].name == 'GAT'
    cse = next(b for b in gat.rows[0]['branches'] if b['branch'] == 'CSE')
    assert cse['verdict'] == 'Unlikely'          # GAT CSE closed far before 46,000

    rrit = analyse('can i get into RRIT', prior)
    assert rrit.rank == 46000 and [c.name for c in rrit.colleges] == ['RRIT']

    by_address = analyse('can i get into rajareddy', prior)
    assert [c.name for c in by_address.colleges] == ['RRIT']


def test_follow_up_reuses_college_but_unknown_name_does_not():
    prior = ['46000 rank, can i get into RRIT']
    follow = analyse('what about ECE there', prior)
    assert [c.name for c in follow.colleges] == ['RRIT']
    assert [b['branch'] for b in follow.rows[0]['branches']] == ['ECE']
    unknown = analyse('can i get into xyzabc college', prior)
    assert unknown.mode == 'unknown' and not unknown.colleges


def test_category_and_ambiguous_names():
    ctx = analyse('i am 2AG category, can i get into rajarajeswari with 46000 rank')
    assert ctx.category == '2AG' and ctx.rows[0]['category'] == '2AG'
    assert analyse('can i get into dayanand sagar').mode == 'ambiguous'


def test_comparison_stays_comparison_with_rank():
    ctx = analyse('RVCE EC branch is better or MSRIT cse is better', ['my rank is 46000'])
    assert ctx.mode == 'compare' and ctx.rank == 46000


def test_assistant_answers_eligibility_in_chat(client):
    r = client.post('/api/v1/assistant/chat', headers=ORIGIN, json={'messages': [
        {'role': 'user', 'content': 'i got 46000 rank. can i get into GAT'},
        {'role': 'assistant', 'content': 'Here are the cutoffs.'},
        {'role': 'user', 'content': 'can i get into RRIT'}]})
    assert r.status_code == 200
    assert 'RRIT' in r.text and '46,000' in r.text and 'GAT ·' not in r.text


def test_unknown_college_never_reuses_previous_one():
    prior = ['my rank is 46000 can i get rrit', 'can i get rvce']
    dbit = analyse('can i get dbit', prior)
    assert [c.name for c in dbit.colleges] == ['DBIT']
    unknown = analyse('can i get qwertyuniv', prior)
    assert unknown.mode == 'unknown' and not unknown.colleges


def test_everyday_words_are_not_colleges_mid_admission_chat():
    prior = ['my rank is 46000 can i get rrit']
    for question in ('explain git rebase', 'can you explain a bit more',
                     'which is better for coding, java or python', 'is it good for placements'):
        assert analyse(question, prior).mode == 'none', question
    assert [c.name for c in analyse('what about sit', prior).colleges] == ['SIT Tumakuru']


def test_email_delivery_setting():
    from app.core.config import Settings
    assert Settings(environment='demo', brevo_api_key='', email_delivery='auto').email_simulated
    assert not Settings(environment='demo', brevo_api_key='x', email_delivery='auto').email_simulated
    assert Settings(environment='demo', brevo_api_key='x', email_delivery='simulated').email_simulated
