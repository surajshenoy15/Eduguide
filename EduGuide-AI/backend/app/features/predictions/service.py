"""Strict, explainable historical fit: no data other than current reviewed datasets."""
from collections import defaultdict
from decimal import Decimal
from app.core.ranks import rank_text, validate_student_rank
import re
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.config import get_settings
from app.core.models import AdmissionCutoff, AdmissionSource, Cutoff
from app.features.career.service import branch_relevance
from app.core.production_release import (
    production_release_blocked, unavailable_result
)

from .scoped_engine import has_explicit_scope, scoped_result

settings=get_settings()

def _round_order(value):
    label=str(value).upper()
    matches=re.findall(r'\d+',label)
    number=int(matches[0]) if matches else 0
    return (number, int('EXT' in label), label)


def has_verified_coverage(db:Session, exam:str, category:str)->bool:
    if production_release_blocked(settings):
        return False
    return db.scalar(select(AdmissionCutoff.id).join(AdmissionSource,AdmissionSource.id==AdmissionCutoff.source_id)
        .where(AdmissionSource.status=='published',AdmissionSource.is_current.is_(True),
               AdmissionSource.exam==exam,AdmissionSource.quota=='GENERAL',
               AdmissionCutoff.category==category).limit(1)) is not None


def generate_result(db:Session,prediction):
    """Only versioned and independently reviewed datasets qualify as verified."""
    if settings.real_staging:

        from .automatic_scope import selected_branch
        from .student_intelligence import build_student_report

        if selected_branch(prediction) is None:
            return unavailable_result()

        return build_student_report(db, prediction)

    if production_release_blocked(settings):
        return unavailable_result()
    from .student_intelligence import (
        enabled, build_student_report
    )

    from .automatic_scope import selected_branch

    if selected_branch(prediction) is not None and not enabled():
        return unavailable_result()

    if enabled() and has_explicit_scope(prediction):

        return build_student_report(db,prediction)

    if has_explicit_scope(prediction):
        return scoped_result(db, prediction)
    records=db.execute(select(AdmissionCutoff,AdmissionSource)
        .join(AdmissionSource,AdmissionSource.id==AdmissionCutoff.source_id)
        .where(AdmissionSource.status=='published',AdmissionSource.is_current.is_(True),
               AdmissionSource.exam==prediction.exam,AdmissionSource.quota=='GENERAL',
               AdmissionCutoff.category==prediction.category)).all()
    student_rank = validate_student_rank(
        prediction.rank, prediction.exam
    )
    entries=[]
    for cut,src in records:
        entries.append({'college':cut.college,'college_code':cut.college_code,'branch':cut.branch,
            'branch_code':cut.branch_code,'category':cut.category,'closing_rank':rank_text(cut.closing_rank),
            'year':src.year,'round':src.round,'source_type':'REVIEWED HISTORICAL DOCUMENT',
            'source_url':src.official_url,'source_id':src.id,'quota':src.quota,'is_demo':False})
    # Demo samples are only available in demo mode and never treated as reviewed data.
    if not entries and settings.demo:
        demo=db.scalars(select(Cutoff).where(Cutoff.exam==prediction.exam,Cutoff.category==prediction.category,
             Cutoff.is_demo.is_(True))).all()
        for cut in demo:
            entries.append({'college':cut.college,'college_code':cut.college_code,'branch':cut.branch,
                'branch_code':cut.branch_code,'category':cut.category,'closing_rank':rank_text(cut.closing_rank),
                'year':cut.year,'round':cut.round,'source_type':'SYNTHETIC DEMONSTRATION ONLY',
                'source_url':None,'source_id':None,'quota':'GENERAL','is_demo':True})
    if not entries:
        return {'version':'historical-verified-v2','is_demo':False,'source_years':[],
                'recommendations':[],'notice':'No reviewed matching official historical cutoff records are available. No result has been fabricated.',
                'methodology':'Only manually reviewed, versioned KEA/COMEDK records may appear.'}
    by_programme=defaultdict(list)
    for entry in entries:
        by_programme[(entry['college_code'],entry['branch_code'],entry['quota'])].append(entry)
    matches=[]
    for (_college,_branch,_quota),history in by_programme.items():
        recent=max(history,key=lambda h:(h['year'],_round_order(h['round'])))
        cutoff = Decimal(recent['closing_rank'])
        fit = (
            'historically_within'
            if student_rank <= cutoff
            else 'near_historical_cutoff'
            if student_rank <= cutoff * Decimal('1.15')
            else 'historically_above'
        )
        note,score=branch_relevance(recent['branch_code'],prediction.interests or [])
        matches.append({**recent,'fit':fit,'interest_note':note,'interest_score':score,
            'history':[{'year':h['year'],'round':h['round'],'closing_rank':h['closing_rank'],
                        'source_url':h['source_url']} for h in sorted(history,
                        key=lambda h:(h['year'],_round_order(h['round'])),reverse=True)[:8]]})
    priorities={'historically_within':0,'near_historical_cutoff':1,'historically_above':2}
    matches.sort(key=lambda r:(priorities[r['fit']],-r['interest_score'],abs(Decimal(r['closing_rank'])-student_rank)))
    is_demo=all(e['is_demo'] for e in entries)
    return {'version':'historical-verified-v2','is_demo':is_demo,
        'source_years':sorted({e['year'] for e in entries},reverse=True),
        'recommendations':matches[:40],
        'notice':('SYNTHETIC DEMONSTRATION DATA - NOT REAL COLLEGES OR CUTOFFS. ' if is_demo else '')+
                 'Historical comparison is not an admission guarantee or an admission probability. Verify current KEA/COMEDK counselling rules and seat availability.',
        'methodology':'Only matching exact exam and category records from reviewed current-version source documents are compared. GENERAL quota only in this release; HK quota needs its own student preference field. Location and fees are not verified filters. Previous closing ranks are not future guarantees.'}
