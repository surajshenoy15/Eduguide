from sqlalchemy import select
from .config import get_settings
from .database import SessionLocal, Base, engine
from .models import User, Cutoff, DataImport, Trend, LegalDocument
from .security import hash_password
import hashlib
from app.features.legal.content import TERMS_DRAFT, PRIVACY_DRAFT, TERMS, PRIVACY, POLICY_VERSION
from datetime import datetime, timezone

settings=get_settings()

def bootstrap():
    if settings.demo and settings.database_url.startswith('sqlite'):
        # Only disposable local/test SQLite uses bootstrap-created tables.
        # PostgreSQL schema changes must always come from Alembic.
        Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        admin=db.scalar(select(User).where(User.email==settings.admin_email.lower(),User.role!='student'))
        if not admin:
            admin=User(email=settings.admin_email.lower(),role='super_admin',password_hash=hash_password(settings.admin_password))
            db.add(admin);db.commit();db.refresh(admin)
        publish_policies(db, admin)
        if settings.demo:
            for kind, title, content in (
                ('terms', 'Terms of Service — development draft', TERMS_DRAFT),
                ('privacy', 'Privacy Notice — development draft', PRIVACY_DRAFT)):
                if not db.scalar(select(LegalDocument).where(LegalDocument.kind == kind)):
                    db.add(LegalDocument(kind=kind, version='2026-11-21-demo', title=title,
                        content=content, content_hash=hashlib.sha256(content.encode()).hexdigest(),
                        status='draft'))
            db.commit()
        if not settings.demo:
            return
        if not db.scalar(select(Cutoff.id).limit(1)):
            batch=DataImport(filename='SYNTHETIC_DEMO_RECORDS.csv',status='published',uploaded_by=admin.id,rows=[],errors=[])
            db.add(batch);db.flush()
            demo=[
                ('KCET','GM','C01','Cedar Institute of Technology','ECE','Electronics & Communication',21400),
                ('KCET','GM','C02','Horizon Engineering College','ECE','Electronics & Communication',33200),
                ('KCET','GM','C03','Maple School of Engineering','CSE','Computer Science & Engineering',12100),
                ('KCET','GM','C04','Riverbend College of Technology','CSE','Computer Science & Engineering',26800),
                ('KCET','GM','C05','Orchard Institute of Technology','AIML','Artificial Intelligence & ML',39700),
                ('KCET','GM','C06','Peak Engineering Institute','EEE','Electrical & Electronics',48500),
                ('KCET','GM','C07','Summit Engineering College','MECH','Mechanical Engineering',61500),
                ('KCET','GM','C02','Horizon Engineering College','VLSI','Electronics (VLSI)',42100),
                ('COMEDK','GM','C01','Cedar Institute of Technology','ECE','Electronics & Communication',8900),
                ('COMEDK','GM','C03','Maple School of Engineering','CSE','Computer Science & Engineering',4100),
                ('COMEDK','GM','C04','Riverbend College of Technology','CSE','Computer Science & Engineering',17800),
                ('COMEDK','GM','C06','Peak Engineering Institute','EEE','Electrical & Electronics',24400),
            ]
            for exam,category,code,college,branch_code,branch,cutoff in demo:
                for yr,factor in [(2024,1.07),(2025,1.0)]:
                    db.add(Cutoff(import_id=batch.id,exam=exam,year=yr,round='Round 2',college_code=code,college=college,branch_code=branch_code,branch=branch,category=category,closing_rank=round(cutoff*factor),is_demo=True))
            db.commit()
        if not db.scalar(select(Trend.id).limit(1)):
            demo_trends=[
                ('Semiconductor Design & Packaging','Illustrative topic: VLSI design, chip assembly and packaging bridge electronics and manufacturing.', ['ECE','VLSI','EEE']),
                ('Embedded AI','Illustrative topic: machine learning deployed on local devices and microcontrollers.', ['ECE','CSE','AIML']),
                ('Robotics & Automation','Illustrative topic: intelligent machines integrate control, electronics, software and mechanics.', ['MECH','ECE','EEE','CSE'])]
            for tech,summary,branches in demo_trends:
                db.add(Trend(technology=tech,summary=summary,branches=branches,source_url='https://example.com/demo-not-a-source',evidence_date='DEMO',status='published',is_demo=True))
            db.commit()


def publish_policies(db, admin):
    """Publish the current Terms and Privacy Policy once; older versions are kept as 'superseded'."""
    from .models import AuditLog
    now = datetime.now(timezone.utc)
    for kind, title, content in (('terms', 'Terms of Service', TERMS), ('privacy', 'Privacy Policy', PRIVACY)):
        if db.scalar(select(LegalDocument.id).where(LegalDocument.kind == kind, LegalDocument.version == POLICY_VERSION)):
            continue
        for old in db.scalars(select(LegalDocument).where(LegalDocument.kind == kind, LegalDocument.status == 'published')).all():
            old.status = 'superseded'
        doc = LegalDocument(kind=kind, version=POLICY_VERSION, title=title, content=content,
                            content_hash=hashlib.sha256(content.encode()).hexdigest(), status='published',
                            published_at=now, effective_at=now, approved_by=admin.id)
        db.add(doc); db.flush()
        db.add(AuditLog(actor_id=admin.id, action='legal_document_published', resource=doc.id,
                        details={'kind': kind, 'version': POLICY_VERSION, 'hash': doc.content_hash, 'approval_note': 'Published at deploy'}))
    db.commit()
