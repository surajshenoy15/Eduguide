"""Load the verified KCET/COMEDK cutoff dataset into the configured database.

College Intelligence (branch list, predictions) reads these tables. Works on
SQLite (local dev) and PostgreSQL / Supabase (production):

    cd backend
    python -m app.seed_admission_data            # uses DATABASE_URL
    python -m app.seed_admission_data --replace  # reload from scratch

With Docker (the data folder is not part of the image, so mount it):

    docker compose run --rm --no-deps -v ./data:/data:ro api python -m app.seed_admission_data

Input files are checked against the published SHA-256 checksums and record
counts before anything is written, and the whole import runs in a single
transaction, so a failed run leaves the database unchanged.
"""
import argparse
import gzip
import hashlib
import json
import sys
import time
from collections import Counter
from decimal import Decimal
from pathlib import Path

from sqlalchemy import delete, func, select, text

from app.core.database import Base, engine
from app.core.models import CandidateAdmissionRecord, CandidateAdmissionSource

ROOT = Path(__file__).resolve().parents[2]
IDENTITY_DIR = ROOT / "data/verification/production-identity-v1-20261127-211043-356694"
MANIFEST = ROOT / "data/verification/production-source-preparation-v1-20261127-210704-008780/source-review-manifest.json"
MANIFEST_SHA256 = "3af2c46021ede445d1dd5a36821b198e4413b0d517b3565f2a351b885f5eae2a"
EXPECTED_RECORDS = 261778
EXPECTED_SOURCES = 44
BATCH = 5000


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def verify_inputs(identity_dir: Path, manifest_path: Path):
    summary = _load(identity_dir / "identity-registry-summary.json")
    registry_path = identity_dir / "programme-registry.json.gz"
    references = identity_dir / "candidate-programme-references.jsonl.gz"

    if _sha(registry_path) != summary["registry_sha256"]:
        raise SystemExit("programme-registry.json.gz checksum mismatch")
    if _sha(references) != summary["references_sha256"]:
        raise SystemExit("candidate-programme-references.jsonl.gz checksum mismatch")
    if _sha(manifest_path) != MANIFEST_SHA256:
        raise SystemExit("source-review-manifest.json checksum mismatch")
    if summary["records"] != EXPECTED_RECORDS:
        raise SystemExit("Unexpected record count in summary")

    datasets = {item["slot"]: item for item in _load(manifest_path)["datasets"]}
    if len(datasets) != EXPECTED_SOURCES:
        raise SystemExit("Unexpected dataset count in manifest")

    with gzip.open(registry_path, "rt", encoding="utf-8") as handle:
        registry = {
            item["identity"]["internal_programme_id"]: item
            for item in json.load(handle)["programmes"]
        }
    return datasets, registry, references


def _rows(datasets, registry, references, counts: Counter):
    with gzip.open(references, "rt", encoding="utf-8") as handle:
        for line in handle:
            ref = json.loads(line)
            slot = ref["slot"]
            meta = datasets[slot]
            identity = registry[ref["internal_programme_id"]]["identity"]

            if ref["csv_sha256"] != meta["csv_sha256"] or identity["exam"] != meta["exam"] \
                    or identity["year"] != meta["year"] or ref["round"] != meta["round"]:
                raise SystemExit(f"Reference does not match its source dataset: {slot}")

            rank = Decimal(ref["closing_rank"])
            if not rank.is_finite() or not Decimal(1) <= rank <= Decimal(5000000):
                raise SystemExit(f"Invalid closing rank in {slot}")

            counts[slot] += 1
            yield {
                "slot": slot,
                "programme_id": ref["internal_programme_id"],
                "category": ref["category"],
                "closing_rank": rank,
                "csv_record_number": ref["csv_record_number"],
                "payload": _payload(identity, ref),
            }


def _payload(identity, ref):
    """Only the fields the app reads; everything else is already a column or on the source row.

    Storing the full source documents would take ~300 MB, most of Supabase's free 500 MB.
    """
    return {
        "identity": {key: identity.get(key) for key in ("college_code", "college", "branch", "source_branch_code")},
        "reference": {key: ref[key] for key in ("scope", "source_page", "table_index") if ref.get(key) is not None},
    }


def _copy_postgres(conn, rows, say, counts):
    """COPY is many times faster than INSERT over a network connection."""
    from psycopg.types.json import Json

    conn.execute(text("SET LOCAL statement_timeout = 0"))  # Supabase cancels statements after 2 minutes
    with conn.connection.driver_connection.cursor() as cursor:
        with cursor.copy("COPY candidate_admission_records (slot, programme_id, category, closing_rank, "
                         "csv_record_number, payload) FROM STDIN") as copy:
            for row in rows:
                copy.write_row((row["slot"], row["programme_id"], row["category"], row["closing_rank"],
                                row["csv_record_number"], Json(row["payload"])))
                total = sum(counts.values())
                if total % 50000 == 0:
                    say(f"  sent {total:,} records")


def seed(identity_dir=IDENTITY_DIR, manifest_path=MANIFEST, replace=False, quiet=False) -> int:
    say = (lambda *a: None) if quiet else (lambda *a: print(*a, flush=True))
    if engine.dialect.name == "sqlite":
        # Disposable local databases only; PostgreSQL schema comes from `alembic upgrade head`.
        Base.metadata.create_all(
            bind=engine,
            tables=[CandidateAdmissionSource.__table__, CandidateAdmissionRecord.__table__],
        )

    with engine.connect() as conn:
        existing = conn.scalar(select(func.count()).select_from(CandidateAdmissionRecord.__table__))
    if existing and not replace:
        say(f"Admission data already loaded ({existing:,} records). Use --replace to reload.")
        return existing

    datasets, registry, references = verify_inputs(Path(identity_dir), Path(manifest_path))
    say("Input checksums verified.")

    started = time.perf_counter()
    counts: Counter = Counter()
    records = CandidateAdmissionRecord.__table__

    with engine.begin() as conn:
        conn.execute(delete(records))
        conn.execute(delete(CandidateAdmissionSource.__table__))
        conn.execute(CandidateAdmissionSource.__table__.insert(), [{
            "slot": slot,
            "exam": meta["exam"],
            "year": meta["year"],
            "round_no": meta["round"],
            "quota": meta["quota"],
            "csv_sha256": meta["csv_sha256"],
            "document_stage": meta["document_stage"],
            "manifest_data": meta,
        } for slot, meta in datasets.items()])

        rows = _rows(datasets, registry, references, counts)
        if engine.dialect.name == "postgresql":
            _copy_postgres(conn, rows, say, counts)
            rows = ()

        batch = []
        for row in rows:
            batch.append(row)
            if len(batch) == BATCH:
                conn.execute(records.insert(), batch)
                batch = []
                total = sum(counts.values())
                if total % 50000 == 0:
                    say(f"  imported {total:,} records")
        if batch:
            conn.execute(records.insert(), batch)

        total = sum(counts.values())
        if total != EXPECTED_RECORDS:
            raise SystemExit(f"Imported {total} records, expected {EXPECTED_RECORDS}; rolled back")
        for slot, meta in datasets.items():
            if counts[slot] != meta["expected_records"]:
                raise SystemExit(f"Record count mismatch for {slot}; rolled back")

    say(f"Loaded {EXPECTED_SOURCES} sources and {total:,} records "
        f"in {time.perf_counter() - started:.0f}s.")
    return total


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--identity-dir", default=str(IDENTITY_DIR))
    parser.add_argument("--manifest", default=str(MANIFEST))
    parser.add_argument("--replace", action="store_true", help="delete and reload existing admission data")
    args = parser.parse_args(argv)
    seed(args.identity_dir, args.manifest, replace=args.replace)


if __name__ == "__main__":
    sys.exit(main())
