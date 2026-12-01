"""A limited scheduled research ingestion scaffold; no fabricated growth ratings."""
import httpx
from datetime import date
from sqlalchemy import select
from app.core.database import SessionLocal
from app.core.models import Trend
from .celery_app import celery
from app.integrations.qwen import draft_from_research_metadata

@celery.task(name='app.workers.tasks.research_scan',max_retries=2)
def research_scan():
    """Fetch OpenAlex metadata and queue drafts. Never auto-publish unverified trends."""
    keywords=['semiconductor packaging','embedded artificial intelligence','robotics automation']
    count=0
    with httpx.Client(timeout=18) as client, SessionLocal() as db:
        for topic in keywords:
            try:
                resp=client.get('https://api.openalex.org/works',params={'search':topic,'filter':'from_publication_date:'+str(date.today().year-1)+'-01-01','per-page':1})
                resp.raise_for_status()
                works=resp.json().get('results',[])
                if not works: continue
                item=works[0];doi=item.get('doi') or item.get('id')
                if not doi: continue
                name='Research: '+topic.title()
                analysis=draft_from_research_metadata(str(item.get('display_name','')),doi)
                if db.scalar(select(Trend).where(Trend.technology==name)): continue
                title=str(item.get('display_name',''))[:700]
                summary=('Model draft from title only, not verified: '+analysis['summary']) if analysis else ('Unreviewed OpenAlex metadata, no job-growth evidence. Paper: '+title)
                t=Trend(technology=name,summary=summary,
                        branches=analysis['branches'] if analysis else [],source_url=doi,evidence_date=str(item.get('publication_date') or ''),status='draft',is_demo=False)
                db.add(t);count+=1
            except (httpx.HTTPError,ValueError):
                continue
        db.commit()
    return {'drafts_created':count,'note':'Research metadata only; no autonomous career recommendation changes.'}


@celery.task(name='app.workers.tasks.flush_mentor_notifications')
def flush_mentor_notifications():
    """Retired feature: do not send mentor notifications."""
    return {"status": "FEATURE_RETIRED", "sent": 0}


from . import career_tasks
