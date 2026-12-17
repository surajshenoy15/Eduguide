"""Put an uploaded cutoff PDF into the data predictions use, or take it back out.

One list per exam, year, round and quota. Publishing a newer copy keeps the older one aside (not used),
so "Stop using" brings it back exactly. Reports students already bought never change; new reports and
the prediction model pick the new cutoffs up straight away.
"""
import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException
from sqlalchemy import delete, func, select, update

from app.core.models import (AdmissionSource, AuditLog, CandidateAdmissionRecord as Record,
                             CandidateAdmissionSource as Source, DataImport)

IN_USE = "in_predictions"
# An upload is added on its own only when it is about as complete as the list it replaces.
SAFE_SHARE = 0.6


def slot_for(exam, year, round_no, quota):
    return f"KCET-{year}-R{round_no}-{quota}" if exam == "KCET" else f"COMEDK-{year}-R{round_no}"


def _round(source):
    return int(str(source.round).removeprefix("Round "))


def _records(rows, slot):
    """Rows extracted from the PDF -> candidate records; one per programme and category (the lowest rank)."""
    best = {}
    for row in rows:
        try:
            rank = Decimal(str(row["closing_rank"]))
        except (InvalidOperation, KeyError, TypeError):
            continue
        if not rank.is_finite() or not Decimal(1) <= rank <= Decimal(5000000):
            continue
        identity = {"college_code": str(row.get("college_code") or "").strip().upper(), "college": " ".join(str(row.get("college") or "").split()),
                    "branch": " ".join(str(row.get("branch") or "").split()), "source_branch_code": row.get("branch_code") or None}
        category = str(row.get("category") or "").strip().upper()
        if not (identity["college_code"] and identity["branch"] and category):
            continue
        programme = hashlib.sha256(json.dumps([row.get("exam"), row.get("quota"), *identity.values()], ensure_ascii=False).encode()).hexdigest()
        key = (programme, category)
        if key not in best or rank < best[key][0]:
            best[key] = (rank, identity, row)
    return [{"slot": slot, "programme_id": programme, "category": category, "closing_rank": rank, "csv_record_number": n,
             "payload": {"identity": identity, "reference": {k: row[k] for k in ("source_page", "table_index") if row.get(k) is not None}}}
            for n, ((programme, category), (rank, identity, row)) in enumerate(sorted(best.items()), 1)]


def status(db, source):
    """Whether this upload is the list predictions use now."""
    current = db.get(Source, slot_for(source.exam, source.year, _round(source), source.quota))
    return bool(current and (current.manifest_data or {}).get("published_from") == source.id)


def publish(db, source_id, staff_id, *, automatic=False):
    source = db.get(AdmissionSource, source_id)
    if not source:
        raise HTTPException(404, "Upload not found")
    batch = db.get(DataImport, source.import_id)
    if not batch or batch.status in ("processing", "failed") or not batch.rows:
        raise HTTPException(409, "This upload has no extracted cutoffs to use.")
    slot = slot_for(source.exam, source.year, _round(source), source.quota)
    records = _records(batch.rows, slot)
    if not records:
        raise HTTPException(409, "No usable cutoffs were found in this upload.")
    current = db.get(Source, slot)
    if current and (current.manifest_data or {}).get("published_from") == source.id:
        return {"slot": slot, "records": len(records), "replaced": None, "already": True}
    existing = db.scalar(select(func.count()).select_from(Record).where(Record.slot == slot)) if current else 0
    if automatic and existing and len(records) < SAFE_SHARE * existing:
        raise HTTPException(409, f"This upload has {len(records):,} cutoffs; the list in use has {existing:,}. Check it, then add it by hand.")

    stage = Counter(str(r.get("document_stage") or "PUBLISHED_PDF") for r in batch.rows).most_common(1)[0][0]
    backup = None
    if current:
        backup = f"{slot}~{datetime.now(timezone.utc):%Y%m%d%H%M%S}"[:80]
        db.add(Source(slot=backup, exam=current.exam, year=current.year, round_no=current.round_no, quota=current.quota,
                      csv_sha256=current.csv_sha256, document_stage="REPLACED " + str(current.document_stage)[:60],
                      manifest_data={**(current.manifest_data or {}), "replaced_by": source.id, "original_slot": slot}))
        db.flush()
        db.execute(update(Record).where(Record.slot == slot).values(slot=backup))
        db.delete(current)
        db.flush()
    db.add(Source(slot=slot, exam=source.exam, year=source.year, round_no=_round(source), quota=source.quota,
                  csv_sha256=source.document_sha256 or source.upload_sha256, document_stage=stage[:80],
                  manifest_data={"published_from": source.id, "filename": batch.filename, "records": len(records),
                                 "published_by": staff_id, "published_at": datetime.now(timezone.utc).isoformat(), "kept_aside": backup}))
    db.flush()
    _insert(db, records)
    db.add(AuditLog(actor_id=staff_id, action="cutoffs_published", resource=source.id,
                    details={"slot": slot, "records": len(records), "replaced": backup, "automatic": automatic}))
    db.commit()
    _refresh(source.exam, source.quota)
    return {"slot": slot, "records": len(records), "replaced": backup}


def unpublish(db, source_id, staff_id):
    source = db.get(AdmissionSource, source_id)
    if not source or not status(db, source):
        raise HTTPException(409, "This upload is not the list predictions use.")
    slot = slot_for(source.exam, source.year, _round(source), source.quota)
    current = db.get(Source, slot)
    backup = (current.manifest_data or {}).get("kept_aside")
    db.execute(delete(Record).where(Record.slot == slot))
    db.delete(current)
    db.flush()
    restored = None
    old = db.get(Source, backup) if backup else None
    if old:
        meta = {k: v for k, v in (old.manifest_data or {}).items() if k not in ("replaced_by", "original_slot")}
        db.add(Source(slot=slot, exam=old.exam, year=old.year, round_no=old.round_no, quota=old.quota, csv_sha256=old.csv_sha256,
                      document_stage=str(old.document_stage).removeprefix("REPLACED "), manifest_data=meta))
        db.flush()
        db.execute(update(Record).where(Record.slot == backup).values(slot=slot))
        db.delete(old)
        restored = slot
    db.add(AuditLog(actor_id=staff_id, action="cutoffs_unpublished", resource=source.id, details={"slot": slot, "restored": restored}))
    db.commit()
    _refresh(source.exam, source.quota)
    return {"slot": slot, "restored_previous": bool(restored)}


def _insert(db, records):
    if db.bind.dialect.name == "postgresql":
        from psycopg.types.json import Json
        connection = db.connection()
        with connection.connection.driver_connection.cursor() as cursor:
            with cursor.copy("COPY candidate_admission_records (slot, programme_id, category, closing_rank, "
                             "csv_record_number, payload) FROM STDIN") as copy:
                for r in records:
                    copy.write_row((r["slot"], r["programme_id"], r["category"], r["closing_rank"], r["csv_record_number"], Json(r["payload"])))
    else:
        for start in range(0, len(records), 2000):
            db.execute(Record.__table__.insert(), records[start:start + 2000])


def _refresh(exam, quota):
    """New cutoffs change the form's lists and what the model has learnt."""
    from app.features.predictions import routes
    from app.features.predictions.round_model import start_training
    routes._options_cache.clear()
    from app.features.predictions import data_cache; data_cache.clear()
    start_training(exam, quota)
