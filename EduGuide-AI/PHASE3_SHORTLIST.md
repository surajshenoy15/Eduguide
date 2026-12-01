# EduGuide AI — Phase 3: Paid report shortlist and comparison

## Scope

This phase builds on Alembic `0003_legal_consent` and does **not** introduce new database tables or migrations. A paid report's selected programme identifiers are saved under `predictions.result.shortlist_programme_ids` (max 20). Existing report snapshots are preserved; no cutoffs are fabricated, re-imported, or recomputed.

**New endpoints (prefix `/api/v1`)**

- `GET /predictions/{id}/shortlist` — returns saved ids, their original report programme objects, count and limit.
- `PUT /predictions/{id}/shortlist` — replaces saved ids with a validated 0–20 selection of report-owned programme ids; denies duplicates, guessed ids and unauthorized users. Requires `{"programme_ids":["id",...]}`.
- `POST /predictions/{id}/compare` — compares exactly 2–3 distinct programmes in the same owned purchased report, returning only known historical fields and a no-guarantee disclaimer.
- `GET /predictions/{id}` — now decorates each recommendation with stable `programme_id` and includes the saved ids. Original report histories remain accessible.

**Frontend:** College matches tab gets a save/unsave button; a new Shortlist tab permits selection of 2–3 saved programmes and a scrollable comparison table. All operations use existing authenticated cookie transport; no client-supplied college data is trusted.

**Authorization:** student role, owned report, `paid` status enforced in FastAPI. The database row is locked during shortlist update on PostgreSQL. Previously purchased reports do not require another charge.

## Local test

From the project root:

```powershell
# Check the source changed and no new database migration was added
Test-Path "backend\app\features\predictions\shortlist.py"
Test-Path "frontend\src\pages\ShortlistCompare.jsx"

docker compose build api web
if ($LASTEXITCODE -ne 0) { throw "Build failed" }

docker compose up -d api web
if ($LASTEXITCODE -ne 0) { throw "Startup failed" }

docker compose exec -T api alembic current
Invoke-RestMethod "http://localhost:8002/health"
```

To run tests without affecting the Docker PostgreSQL volume, run the local test suite in a separate Python environment using `backend/requirements-dev.txt` and `python -m pytest -q` from `backend`. Tests use an isolated SQLite database (path `backend/data/test_eduguide.db`). Do not run tests inside the production database container.

## Browser QA

1. Visit `/my-predictions` and reopen a paid report.
2. On **College matches**, click **Save** on 2–3 programmes; see the count change.
3. Open **Shortlist** and choose two or three entries, then **Compare selected**.
4. Check year, counselling round, category, quota, closing rank, source and historical-fit labels.
5. Reload the report and confirm saves persist, remove one, reload again.
6. Verify no shortlist/compare access without a student session or payment.
7. Narrow the browser to mobile width; the comparison table scrolls horizontally.

## Security and scope notes

- Fees, placement claims, and seat availability are explicitly marked unverified, not guessed.
- The working environment remains `demo` until real approved cutoff sources and vendor/live legal checks pass.
- Shortlists are scoped to one purchased report; cross-report collections and public sharing are not included.
- No changes to checkout, Cashfree webhooks, OTP login, or Docker volumes.
