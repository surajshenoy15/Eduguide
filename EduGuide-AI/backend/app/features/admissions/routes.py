"""Explicitly reviewed, immutable-version admission import workflow."""
import csv
import hashlib
import io
import uuid
import re
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from openpyxl import load_workbook
from app.core.config import get_settings
from app.core.database import get_db
from app.core.models import AdmissionCutoff, AdmissionSource, AuditLog, DataImport, User
from app.core.security import admin_user, super_admin
from app.integrations.r2 import store
from app.core.production_release import require_production_release

router = APIRouter(prefix='/admin/data', tags=['Verified admissions data'])
REQUIRED = {'exam','year','round','college_code','college','branch_code','branch','category','closing_rank'}
VALID_EXAMS = {'KCET','COMEDK'}
QUOTAS = {'GENERAL','HK'}
settings = get_settings()


def _parse_csv_xlsx(filename: str, raw: bytes):
    ext = filename.lower().rsplit('.',1)[-1]
    if ext == 'csv':
        try:
            rows = list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))))
        except (UnicodeDecodeError, csv.Error):
            raise HTTPException(422, 'Invalid UTF-8 CSV')
    elif ext == 'xlsx':
        try:
            wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
            try:
                it = wb.active.values
                headers = [str(c or '').strip() for c in next(it)]
                rows = [dict(zip(headers, row)) for row in it]
            finally:
                wb.close()
        except Exception:
            raise HTTPException(422, 'Invalid XLSX file')
    else:
        raise HTTPException(422, 'Only CSV or XLSX supported; PDF requires supervised conversion')
    if not rows or len(rows)>25000:
        raise HTTPException(422, 'File must have between 1 and 25,000 rows')
    if not REQUIRED.issubset(rows[0]):
        raise HTTPException(422, 'Missing columns: '+', '.join(sorted(REQUIRED-set(rows[0]))))
    clean, errors, seen = [], [], set()
    for line, r in enumerate(rows,2):
        try:
            exam = str(r['exam'] or '').strip().upper()
            year = int(str(r['year']).strip())
            rnd = str(r['round'] or '').strip().upper()
            category = str(r['category'] or '').strip().upper()
            code = str(r['college_code'] or '').strip().upper()
            branch_code = str(r['branch_code'] or '').strip().upper()
            college = str(r['college'] or '').strip()
            branch = str(r['branch'] or '').strip()
            number = Decimal(str(r['closing_rank'] or '').strip())
            if not number.is_finite() or number < 1 or number > 5000000:
                raise ValueError('Rank must be finite and between 1 and 5,000,000')
            if number != number.quantize(Decimal('0.000001')):
                raise ValueError('Closing rank exceeds six decimal places')
            if exam == 'COMEDK' and number != number.to_integral_value():
                raise ValueError('COMEDK closing rank must be an integer')
            if exam not in VALID_EXAMS or year < 2020 or year > 2100:
                raise ValueError('Invalid exam or year')
            if not all((rnd,category,code,branch_code,college,branch)):
                raise ValueError('Missing required data')
            if not all(len(v)<=limit for v,limit in ((rnd,40),(category,30),(code,30),(branch_code,30),(college,200),(branch,150))):
                raise ValueError('Value exceeds field length')
            if not re.fullmatch(r'[A-Z0-9_-]+', code) or not re.fullmatch(r'[A-Z0-9_-]+', branch_code):
                raise ValueError('Invalid institution or branch code')
            key=(code,branch_code,category)
            if key in seen:raise ValueError('Duplicate college/branch/category within this dataset')
            seen.add(key)
            clean.append({'exam':exam,'year':year,'round':rnd,'college_code':code,'college':college,
                          'branch_code':branch_code,'branch':branch,'category':category,'closing_rank':str(number)})
        except (ValueError,TypeError,InvalidOperation,KeyError,OverflowError) as exc:
            if len(errors)<100:errors.append(f'Row {line}: {exc}')
    if clean and len({(r['exam'],r['year'],r['round']) for r in clean})>1:
        errors.append('Each uploaded file must contain only one exam, year, and counselling round')
    return clean,errors


def _output(src:AdmissionSource,batch:DataImport):
    return {'id':src.id,'filename':batch.filename,'status':src.status,'exam':src.exam,'year':src.year,
            'round':src.round,'quota':src.quota,'row_count':len(batch.rows or []),'errors':batch.errors or [],
            'preview':(batch.rows or [])[:8],'official_url':src.official_url,
            'upload_sha256':src.upload_sha256,'document_sha256':src.document_sha256,
            'publication_date':src.publication_date,'review_notes':src.review_notes,
            'reviewed_at':src.reviewed_at.isoformat() if src.reviewed_at else None,
            'published_at':src.published_at.isoformat() if src.published_at else None,
            'is_current':src.is_current,'created_at':src.created_at.isoformat() if src.created_at else None}

@router.get('/imports')
def sources(db:Session=Depends(get_db),user:User=Depends(admin_user)):
    records=db.execute(select(AdmissionSource,DataImport).join(DataImport,DataImport.id==AdmissionSource.import_id)
                       .order_by(AdmissionSource.created_at.desc()).limit(100)).all()
    return [_output(s,b) for s,b in records]

@router.post('/imports',status_code=201)
async def stage(file:UploadFile=File(...),quota:str=Form(...),db:Session=Depends(get_db),user:User=Depends(admin_user)):
    quota=quota.strip().upper()
    if quota not in QUOTAS:raise HTTPException(422,'quota must be GENERAL or HK')
    filename=(file.filename or '').replace('\\','/').rsplit('/',1)[-1]
    if not filename or len(filename)>200 or not re.fullmatch(r'[\w. ()-]+', filename):
        raise HTTPException(422,'Invalid filename')
    raw=await file.read(5*1024*1024+1)
    if len(raw)>5*1024*1024:raise HTTPException(413,'File must not exceed 5 MB')
    rows,errors=_parse_csv_xlsx(filename,raw)
    if quota=='HK' and rows and rows[0]['exam']!='KCET':
        raise HTTPException(422,'HK is a KCET quota; COMEDK KKR is a separate category')
    example=rows[0] if rows else {'exam':'UNKNOWN','year':2020,'round':'UNKNOWN'}
    batch=DataImport(id=uuid.uuid4().hex,filename=filename,rows=rows,errors=errors,uploaded_by=user.id,
                     status='needs_review' if errors else 'staged')
    key=f'imports/verified-v2/{batch.id}/{filename}'
    try: batch.object_key=store(raw,key,'application/octet-stream')
    except Exception:raise HTTPException(503,'Could not archive uploaded file')
    source=AdmissionSource(id=uuid.uuid4().hex,import_id=batch.id,upload_sha256=hashlib.sha256(raw).hexdigest(),
                           exam=example['exam'],year=example['year'],round=example['round'],quota=quota,
                           status='needs_review' if errors else 'staged',is_current=False)
    db.add(batch);db.flush();db.add(source)
    db.add(AuditLog(actor_id=user.id,action='stage_verified_admission',resource=source.id,
                    details={'sha256':source.upload_sha256,'quota':quota,'row_count':len(rows),'error_count':len(errors)}))
    db.commit();db.refresh(source)
    return _output(source,batch)

class Attestation(BaseModel):
    official_url: str=Field(min_length=15,max_length=1000)
    document_sha256: str=Field(pattern=r'^[a-fA-F0-9]{64}$')
    publication_date: date
    review_notes: str=Field(min_length=20,max_length=2000)
    confirmed: bool

@router.post('/imports/{source_id}/review')
def review(source_id:str,body:Attestation,db:Session=Depends(get_db),user:User=Depends(super_admin)):
    src=db.get(AdmissionSource,source_id)
    if not src:raise HTTPException(404,'Import not found')
    batch=db.get(DataImport,src.import_id)
    if src.status!='staged' or batch.errors or not batch.rows:
        raise HTTPException(409,'Only validated staged imports may be reviewed')
    if settings.environment=='production' and batch.uploaded_by==user.id:
        raise HTTPException(403,'A separate super admin must verify the imported source')
    if not body.confirmed:raise HTTPException(422,'Explicit source verification attestation required')
    parsed=urlparse(body.official_url)
    host=(parsed.hostname or '').lower()
    if parsed.scheme!='https' or parsed.username or parsed.password or parsed.port or not (
        host in {'cetonline.karnataka.gov.in','kea.kar.nic.in','comedk.org'} or host.endswith('.comedk.org')):
        raise HTTPException(422,'Official KEA or COMEDK HTTPS source URL required')
    if src.exam=='KCET' and host.endswith('comedk.org') or src.exam=='COMEDK' and not host.endswith('comedk.org'):
        raise HTTPException(422,'Source domain does not match exam')
    if body.publication_date.year < src.year or body.publication_date > date.today():
        raise HTTPException(422,'Publication date must correspond to the selected year and not be future-dated')
    src.official_url=body.official_url
    src.document_sha256=body.document_sha256.lower()
    src.publication_date=body.publication_date.isoformat()
    src.review_notes=body.review_notes
    src.reviewed_by=user.id;src.reviewed_at=datetime.now(timezone.utc);src.status='reviewed'
    db.add(AuditLog(actor_id=user.id,action='review_admission_source',resource=src.id,
                    details={'document_sha256':src.document_sha256,'official_url':src.official_url,'quota':src.quota}))
    db.commit()
    return {'id':src.id,'status':src.status,'reviewed':True,'manual_verification_required':True}

@router.post('/imports/{source_id}/publish')
def publish(source_id:str,db:Session=Depends(get_db),user:User=Depends(super_admin)):
    require_production_release(settings)
    src=db.scalar(select(AdmissionSource).where(AdmissionSource.id==source_id).with_for_update())
    if not src:raise HTTPException(404,'Import not found')
    batch=db.get(DataImport,src.import_id)
    if src.status!='reviewed' or not src.reviewed_by or not src.document_sha256 or not src.official_url:
        raise HTTPException(409,'Reviewed official-source attestation required')
    if batch.errors or not batch.rows:raise HTTPException(409,'Validated rows required')
    # Each published source is immutable. Old versions remain stored for audit/paid reports.
    for row in batch.rows:
        db.add(AdmissionCutoff(source_id=src.id,college_code=row['college_code'],college=row['college'],
                               branch_code=row['branch_code'],branch=row['branch'],category=row['category'],
                               closing_rank=Decimal(row['closing_rank'])))
    db.execute(update(AdmissionSource).where(AdmissionSource.exam==src.exam,AdmissionSource.year==src.year,
        AdmissionSource.round==src.round,AdmissionSource.quota==src.quota,AdmissionSource.is_current.is_(True))
        .values(is_current=False))
    src.is_current=True;src.status='published';src.published_at=datetime.now(timezone.utc)
    batch.status='published';batch.published_at=src.published_at
    db.add(AuditLog(actor_id=user.id,action='publish_verified_admission',resource=src.id,
                    details={'rows':len(batch.rows),'exam':src.exam,'year':src.year,
                             'round':src.round,'quota':src.quota,'previous_version_retained':True}))
    db.commit()
    return {'id':src.id,'status':'published','published':True,'added':len(batch.rows),'superseded_versions_retained':True}
