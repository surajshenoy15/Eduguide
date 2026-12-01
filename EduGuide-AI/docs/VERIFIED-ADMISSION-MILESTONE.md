# EduGuide AI: Verified Admission Data — milestone 1

## What changed

- New **additive** Alembic revision `0002_verified_admission` creates independent `admission_sources` and `admission_cutoffs` tables. No legacy cutoff, payment or report table is dropped, rewritten or reset.
- Existing unreviewed or synthetic `cutoffs` are **not trusted** as official data, even if their older `data_imports.status` is `published`.
- Stage → independently review source PDF and metadata → publish. A published source version is retained even when replaced by a new current version. Current-version lookups do not mix HK and General quota records.
- Decimal ranks (for example, 53340.5) are stored in PostgreSQL `NUMERIC(12,1)` without rounding to an integer.
- In production, checkout is refused for exam/categories lacking any current reviewed General-quota rows. HK student preference is not yet implemented; HK sources are kept but excluded from paid predictions.
- Results reference source URL and year/round. Old purchased reports remain readable as stored.

## Human review requirements (cannot be done by software alone)

1. Open the exact original PDF on an official KEA / COMEDK website. Do not trust the ZIP filename or URL domain alone.
2. Confirm exam, year, round, quota and category columns; compare a representative set of source rows including blank cells and decimal closing ranks.
3. Get the SHA-256 of the original PDF (not the converted CSV): `Get-FileHash -Algorithm SHA256 'C:\path\to\original.pdf'`.
4. In **Admin → Cutoff datasets**, upload CSV/XLSX for exactly one exam/year/round with quota selected. Fix all validation errors before review.
5. A different super admin must attest the source in production; a local demo can test using its single admin. Record exact official PDF URL, publication date, document hash and review notes.
6. Publish, check a test report against the original document, and confirm source link. Never approve a CSV on the basis of its filename.

## Test and migration sequence

1. Back up PostgreSQL to a safe location **before** running any upgrade. Do not run `docker compose down -v`, drop tables or delete Docker volumes.
2. From the project root: `docker compose config --quiet`.
3. Review pending revisions with `docker compose run --rm --no-deps migrate alembic current` if the migrate container is configured to run alembic. Alternatively from backend environment: `alembic current` and `alembic upgrade head`.
4. Apply `0002_verified_admission` with `docker compose run --rm migrate` (this image already runs Alembic upgrade head). Run once after backup.
5. Build/restart changed API and web services with `docker compose up -d --build api web` (the normal Compose migrate dependency may run automatically).
6. Run isolated backend tests only in the test environment: `cd backend; python -m pytest -q`.
7. Verify `http://localhost:8002/docs` lists `/api/v1/admin/data/imports` and view the new admin interface at `http://localhost:5173/admin/login`.

## Remaining release blockers

- A human has not verified the provided PDF archive against its original KEA/COMEDK URLs or examined all conflicting/mislabeled files. These PDFs have **not** been imported into the new tables.
- For a production-grade source workflow, independently verify uploaded PDF bytes against stored hashes and retain the originals in private R2; the current review endpoint records a human attestation and checks source domain, not the PDF content.
- Mentor workflows, legal consent, guide, chatbot, and shortlist/comparison are still missing from this particular source archive.
- Need student quota selection to support HK cases; further canonical institution/branch aliases and fee/location enrichment remain pending.
- Need Cashfree and Brevo real sandbox/production verification, admin MFA, PDF disclaimer on every page, stronger CSRF, test evidence, monitoring, storage/backup restore drills.
