from types import SimpleNamespace

from app.features.reports.priority_report import nice_branch, priority_plan, render_priority_pdf, split_campus
from app.integrations.email_templates import report_ready_email


def rec(code, college, estimate, closing=None, branch='COMPUTER SCIENCE AND ENGINEERING'):
    return {'college_code': code, 'college': college, 'branch': branch, 'city': 'Bengaluru',
            'experimental_estimate': str(estimate) if estimate else None,
            'closing_rank': closing or estimate, 'year': 2026, 'historical_year_count': 2}


def prediction(recs, rank=10000, exam='KCET'):
    return SimpleNamespace(id='abc12345def', exam=exam, rank=rank, category='GM', round_no=1,
                           location='Any', result={'recommendations': recs, 'target_year': 2027})


CUTOFFS = [8500, 9000, 9500, 9800,          # reach (rank 10,000)
           10100, 10300, 10500, 10700,     # target (within 8%)
           11500, 12000, 13000, 14000]     # safer
RECS = [rec(f'E{i:03d}', f'COLLEGE {i}, BANGALORE', cutoff) for i, cutoff in enumerate(CUTOFFS)]


def test_plan_is_balanced_and_ordered_most_competitive_first():
    plan = priority_plan(prediction(RECS))
    top = plan['top']
    assert len(top) == 10
    assert [o['priority'] for o in top] == list(range(1, 11))
    assert [o['cutoff'] for o in top] == sorted(o['cutoff'] for o in top)
    bands = [o['band'] for o in top]
    assert bands.count('Reach') == 3 and bands.count('Target') == 4 and bands.count('Safer') == 3
    # ambitious first, backups last
    assert bands[0] == 'Reach' and bands[-1] == 'Safer'


def test_plan_drops_unrealistic_options_and_limits_per_college():
    recs = [rec('E001', 'DREAM COLLEGE', 2000)] + [rec('E002', 'SAME COLLEGE', 10500 + i) for i in range(5)]
    plan = priority_plan(prediction(recs))
    assert all(o['college'] != 'Dream College' for o in plan['top'] + plan['rest'])
    assert sum(o['code'] == 'E002' for o in plan['top']) == 2


def test_names_are_cleaned():
    assert split_campus('BMS INSTITUTE OF TECHNOLOGY AND MANAGEMENT-YELAHANKA') == (
        'BMS Institute of Technology and Management', 'Yelahanka')
    assert nice_branch('COMPUTER SCIENCE AND ENGG(ARTIFICIAL INTELLIGENCE AND MACHINE LEARNING)') == \
        'Computer Science and Engineering (AI & ML)'


def test_pdf_renders_for_kcet_and_comedk():
    for exam in ('KCET', 'COMEDK'):
        raw = render_priority_pdf(prediction(RECS, exam=exam)).read()
        assert raw.startswith(b'%PDF') and len(raw) > 3000
    assert render_priority_pdf(prediction([])).read().startswith(b'%PDF')


def test_report_email_lists_top_picks_and_portal():
    p = prediction(RECS)
    subject, html, text = report_ready_email('https://eduguide.example/report/1', p, priority_plan(p)['top'])
    assert 'KCET' in subject
    assert 'meta charset="utf-8"' in html
    assert 'KEA option-entry' in html and 'Reach' in html
    assert '1. ' in text and 'https://eduguide.example/report/1' in text


def test_email_endpoint_requires_paid_owner(client):
    r = client.post('/api/v1/reports/does-not-exist/email', headers={'Origin': 'http://localhost:5173'})
    assert r.status_code in (401, 404)
