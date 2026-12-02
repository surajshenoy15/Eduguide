import csv
from decimal import Decimal, InvalidOperation
import io
import uuid
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from pydantic import BaseModel, Field
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from openpyxl import load_workbook
from app.core.database import get_db
from app.core.models import Cutoff, DataImport, User, Payment, Prediction, Trend, AuditLog, AdmissionSource, AdmissionCutoff
from app.core.security import admin_user, super_admin
from app.integrations.r2 import store

router=APIRouter(prefix='/admin',tags=['Admin'])
REQUIRED={'exam','year','round','college_code','college','branch_code','branch','category','closing_rank'}
VALID_EXAMS={'KCET','COMEDK'}

def serialize_import(x):
    return {'id':x.id,'filename':x.filename,'status':x.status,'row_count':len(x.rows or []),'errors':x.errors or [],'created_at':x.created_at.isoformat() if x.created_at else '', 'preview':(x.rows or [])[:8]}

@router.get('/overview')
def overview(db:Session=Depends(get_db),admin:User=Depends(admin_user)):
    total=db.scalar(select(func.count(Prediction.id))) or 0
    paid=db.scalar(select(func.count(Payment.id)).where(Payment.status=='PAID')) or 0
    students=db.scalar(select(func.count(User.id)).where(User.role=='student')) or 0
    cutoffs=db.scalar(select(func.count(AdmissionCutoff.id)).join(
        AdmissionSource,AdmissionSource.id==AdmissionCutoff.source_id).where(
        AdmissionSource.status=='published',AdmissionSource.is_current.is_(True))) or 0
    published=db.scalar(select(func.count(Trend.id)).where(Trend.status=='published')) or 0
    return {'predictions':total,'paid_reports':paid,'students':students,'cutoff_records':cutoffs, 'cutoff_records_label':'current reviewed records','revenue_inr':(db.scalar(select(func.sum(Payment.amount_paise)).where(Payment.status=='PAID')) or 0)/100,'published_trends':published,'note':'Revenue is gross collections in demo; fees/taxes/refunds are not deducted.'}

@router.get('/imports')
def list_imports(db:Session=Depends(get_db),admin:User=Depends(admin_user)):
    return [serialize_import(x) for x in db.scalars(select(DataImport).order_by(DataImport.created_at.desc()).limit(50)).all()]

def parse_data(filename:str,data:bytes):
    ext=filename.lower().rsplit('.',1)[-1]
    if ext=='csv':
        try: rows=list(csv.DictReader(io.StringIO(data.decode('utf-8-sig'))))
        except UnicodeDecodeError: raise HTTPException(422,'CSV must use UTF-8')
    elif ext=='xlsx':
        try:
            wb=load_workbook(io.BytesIO(data),read_only=True,data_only=True)
            sheet=wb.active
            iterator=sheet.values
            headers=[str(h or '').strip() for h in next(iterator)]
            rows=[dict(zip(headers,vals)) for vals in iterator]
            wb.close()
        except Exception: raise HTTPException(422,'Invalid XLSX file')
    else:
        raise HTTPException(422,'Only CSV and XLSX imports are supported. Convert official PDF tables to a verified CSV before uploading.')
    if not rows: raise HTTPException(422,'File has no data rows')
    if len(rows)>25000: raise HTTPException(422,'Maximum 25,000 rows per import')
    cols=set(rows[0].keys())
    missing=REQUIRED-cols
    if missing: raise HTTPException(422,f'Missing columns: {", ".join(sorted(missing))}')
    clean,errors=[],[]
    unique=set()
    for i,row in enumerate(rows,2):
        try:
            exam=str(row['exam']).strip().upper()
            year=int(row['year'])
            try:
                exact_rank = Decimal(str(row['closing_rank']).strip())
            except InvalidOperation:
                raise ValueError('Invalid closing rank')
            if (
                not exact_rank.is_finite()
                or not Decimal(1) <= exact_rank <= Decimal(5000000)
                or exact_rank != exact_rank.to_integral_value()
            ):
                raise ValueError(
                    'Legacy imports accept integer ranks only. '
                    'Use verified admission imports for fractional ranks.'
                )
            closing_rank = int(exact_rank)
            entry={'exam':exam,'year':year,'round':str(row['round']).strip(),
                   'college_code':str(row['college_code']).strip().upper(), 'college':str(row['college']).strip(),
                   'branch_code':str(row['branch_code']).strip().upper(), 'branch':str(row['branch']).strip(),
                   'category':str(row['category']).strip().upper(), 'closing_rank':closing_rank}
            if exam not in VALID_EXAMS or not (2020<=year<=2100) or not (1<=closing_rank<=5000000):
                raise ValueError('Invalid exam, year or closing rank')
            if any(not v for k,v in entry.items() if isinstance(v,str)):
                raise ValueError('Blank required field')
            key=tuple(entry[k] for k in ('exam','year','round','college_code','branch_code','category'))
            if key in unique: raise ValueError('Duplicate combination in this file')
            unique.add(key)
            clean.append(entry)
        except (ValueError,TypeError,KeyError) as exc:
            if len(errors)<100: errors.append(f'Row {i}: {exc}')
    return clean,errors

@router.post('/imports',status_code=201)
async def upload_import(file:UploadFile=File(...),db:Session=Depends(get_db),admin:User=Depends(admin_user)):
    if not file.filename or len(file.filename)>250: raise HTTPException(422,'Invalid filename')
    raw=await file.read(5*1024*1024+1)
    if len(raw)>5*1024*1024: raise HTTPException(413,'Maximum upload size is 5 MB')
    rows,errors=parse_data(file.filename,raw)
    batch=DataImport(filename=file.filename,uploaded_by=admin.id,rows=rows,errors=errors,status='needs_review' if errors else 'staged')
    object_key=f'imports/{uuid.uuid4().hex}/{file.filename.rsplit("/",1)[-1]}'
    try: batch.object_key=store(raw,object_key,'application/octet-stream')
    except Exception: raise HTTPException(503,'Unable to save original upload')
    db.add(batch)
    db.flush()
    db.add(AuditLog(actor_id=admin.id,action='upload_import',resource=batch.id,details={'file':file.filename,'accepted_rows':len(rows),'errors':len(errors)}))
    db.commit();db.refresh(batch)
    return serialize_import(batch)

@router.post('/imports/{import_id}/publish')
def disabled_legacy_publish(import_id:str,admin:User=Depends(admin_user)):
    # This legacy endpoint has no independently verifiable source metadata.
    # Keep it blocked to avoid turning arbitrary uploaded CSVs into official-looking data.
    raise HTTPException(410,'Legacy publication disabled. Use /admin/data/imports and the review workflow.')

@router.get('/payments')
def admin_payments(db:Session=Depends(get_db),admin:User=Depends(admin_user)):
    rows=db.execute(select(Payment,User.email,User.id,Prediction.exam,Prediction.rank).join(User,Payment.user_id==User.id)
                    .join(Prediction,Payment.prediction_id==Prediction.id,isouter=True)
                    .order_by(Payment.created_at.desc()).limit(500)).all()
    return [{'order_id':p.order_id,'email':email,'user_id':uid_,'prediction_id':p.prediction_id,'exam':exam,
             'rank':str(rank) if rank is not None else None,'status':p.status,'amount_inr':p.amount_paise/100,
             'provider_payment_id':p.cf_payment_id,'date':p.created_at.isoformat()} for p,email,uid_,exam,rank in rows]

@router.get('/students')
def admin_students(db:Session=Depends(get_db),admin:User=Depends(admin_user)):
    from app.core.models import ActivityLog
    rows=db.scalars(select(User).where(User.role=='student').order_by(User.created_at.desc()).limit(500)).all()
    ids=[u.id for u in rows]
    reports=dict(db.execute(select(Prediction.user_id,func.count()).where(Prediction.user_id.in_(ids)).group_by(Prediction.user_id)).all()) if ids else {}
    paid=dict(db.execute(select(Payment.user_id,func.count()).where(Payment.user_id.in_(ids),Payment.status=='PAID').group_by(Payment.user_id)).all()) if ids else {}
    spent=dict(db.execute(select(Payment.user_id,func.sum(Payment.amount_paise)).where(Payment.user_id.in_(ids),Payment.status=='PAID').group_by(Payment.user_id)).all()) if ids else {}
    seen=dict(db.execute(select(ActivityLog.actor_id,func.max(ActivityLog.created_at)).where(ActivityLog.actor_id.in_(ids)).group_by(ActivityLog.actor_id)).all()) if ids else {}
    return [{'id':u.id,'email':u.email,'joined':u.created_at.isoformat(),'predictions':reports.get(u.id,0),
             'paid_reports':paid.get(u.id,0),'spent_inr':(spent.get(u.id) or 0)/100,
             'last_active':(seen.get(u.id) or u.created_at).isoformat()} for u in rows]

@router.get('/audit-logs')
def audit_logs(db:Session=Depends(get_db),admin:User=Depends(super_admin)):
    return [{'action':a.action,'resource':a.resource,'details':a.details,'date':a.created_at.isoformat()} for a in db.scalars(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(100)).all()]


# V6.0.1 protected admission evidence workspace.
from .admission_intelligence import (
    router as admission_intelligence_router
)

router.include_router(admission_intelligence_router)

from .logs import router as console_router
router.include_router(console_router)
