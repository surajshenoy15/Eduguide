# Validation status (15 November 2026)

## Verified in this environment

- `python -m compileall backend/app`: passed.
- `cd backend && PYTHONPATH=. pytest -q`: **6 passed** (demo SQLite + FastAPI TestClient).
- Student OTP → draft → locked report → simulated paid order → report PDF → history → logout.
- Admin credential login → CSV stage → approve/publish → overview → audit log.
- Reject invalid cutoff data; forbid admin use of student OTP; enforce report ownership; reuse pending demo payment order.
- React/JS source files pass TypeScript's JSX/JavaScript parser (`transpileModule` syntax diagnostics).
- Postman JSON collection and environment parse successfully.

## Not verified here

- `npm install` / `npm run build` could not complete: network DNS resolution to the npm registry is blocked in this environment. React dependencies are listed, but a full dependency install and browser run on your PC remain required.
- Docker Compose startup could not be executed because Docker Engine is not installed in the authoring environment.
- PostgreSQL migrations were not exercised against a live PostgreSQL instance (backend automated tests use SQLite).
- Real Brevo sending, Cloudflare R2 credentials, Cashfree sandbox/production checkout and HMAC webhook delivery have not been tested against live accounts.
- Actual Qwen model inference and the live research acquisition pipeline require configured infrastructure and external data access.
- Full mobile browser, keyboard accessibility and automated end-to-end browser tests remain required.

Please follow `README.md` and `docs/GO-LIVE-CHECKLIST.md` before production deployment. The included dummy data and demo payment are intentionally unsuitable for real students.
