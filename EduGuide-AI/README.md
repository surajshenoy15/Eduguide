# Namma College — Green SaaS Starter

A **from-scratch, feature-based** Namma College SaaS starter for KCET/COMEDK student guidance. The focus is a polished student experience, protected admin operations, a ₹50 paid report flow, Dockerized FastAPI, Brevo OTP, Cloudflare R2 object storage, PostgreSQL, and Postman tests.

> **Important:** This is a functional *starter*, **not a launch-ready admission-forecasting model**. The included cutoff records are **synthetic demonstration data**. The report uses transparent *historical closing-rank comparison*, not ML, verified 2026 cutoffs, admission percentages, verified counselling rules, or future salary predictions. A daily OpenAlex ingestion scaffold exists, but Qwen analysis and verified job-market scoring are **not implemented**. Do not publish actual student-facing predictions until data validation, security, gateway tests and model evaluation are complete.

## Quick start (Docker)

Prerequisites: Docker Engine + Docker Compose plugin, or Docker Desktop on Windows.

```bash
cp .env.example .env
# Windows PowerShell: Copy-Item .env.example .env
docker compose up --build -d
```

- **Student website:** http://localhost:5173
- **Admin login:** http://localhost:5173/admin/login
- **UI/UX kit:** http://localhost:5173/ui-kit
- **FastAPI interactive docs:** set `API_DOCS=true`, then http://localhost:8002/docs
- **Health check:** http://localhost:8002/health
- **Admin demo credentials:** `admin@eduguide.example.com` / `ChangeMe123!` (**change before any public deployment**).
- **Student OTP demo:** enter any valid non-admin email; the local demo OTP is `123456` and shown in the interface.
- **Cashfree demo:** checkout is simulated until Cashfree keys are added; **no money is collected**.
- **Database:** PostgreSQL 16 inside Docker; persistent named volume.
- **Original uploads:** local named Docker volume in demo or Cloudflare R2 if configured.

To inspect logs:

```bash
docker compose logs -f api
```

To shut down **without deleting data**:

```bash
docker compose down
```

**Never run `docker compose down -v` on a database you want to preserve.**

Optional scheduled research worker:

```bash
docker compose --profile research up --build -d
```

## Student UX

1. One form, on the home page and at `/predict`: exam, round, rank, category, one or two branches and optional cities. No sign-in.
2. One payment screen (`/unlock`): email code, one consent box, pay.
3. The report (`/report/:id`): Colleges (Safer, Target, Reach, Long shots), My list (ordered, saved to the account, PDF) and Compare (chances, NIRF band, placements, demand and COMEDK fees, each with its year and source) with **Ask AI**.

The signup form never asks for a password. A mobile number is requested only for a real Cashfree checkout, because the gateway requires it.

## Admin console (`/admin`)

- **Super admin** opens everything and manages **Team and roles**: add a person, choose Super admin or Admin, switch each control on or off, deactivate an account (signs them out at once), send a new password link, sign out everywhere. One active super admin always remains.
- **Admin** opens only the controls that are switched on: Payments, Refunds, Students, Price, Audit logs, Admission data, Career research, System health. The server enforces this on every request.
- **Pricing** changes the report price immediately on the site, in checkout, in Cashfree orders and in chatbot answers. `PREDICTION_PRICE_PAISE` is only the starting price.
- **Payments** shows every order with its full history (who, when, device, location, IP, gateway data), CSV export, and **Refund**, full or partial, back to the original payment source through Cashfree.
- **Activity logs** record every request and event with device and location. Location comes from `ipwho.is` for staff and payment activity (`GEOIP_LOOKUP`), or from Cloudflare headers when present.

## Accounts, sessions and access

- **Two separate sign-ins.** Students use an email code on the website; staff use a password at `/admin/login`. They have separate accounts, cookies and sessions, so one person can be both with the same email, and signing in to one never signs in to the other. Blocking a student does not touch their staff access.
- **Sessions live on the server** (`user_sessions`). The browser holds a random token in an `HttpOnly` cookie (`Secure` and `__Host-` on https; `SameSite=Strict` for staff) and the database holds only its hash. Staff are signed out after `STAFF_IDLE_MINUTES` (60) without activity and always after `STAFF_SESSION_HOURS` (12); students after 14 idle days or 30 days.
- **No report without payment.** Every route that reads a report checks for a confirmed payment by that student. Prices are set on the server only, and Cashfree payments are confirmed by signed webhook or by asking Cashfree. Simulated checkout and on-screen test codes work only when `FRONTEND_URL` is this computer or local network.
- **Endpoints.** `/docs` and the API schema are off unless `API_DOCS=true`, and console addresses answer 404 to anyone without a staff session. A browser's developer tools can always show the calls its own page makes; the checks above are what protect them.

The first super admin is created from `ADMIN_EMAIL` and `ADMIN_PASSWORD`. New staff choose their own password from a one-time link.

## Folder layout

```text
frontend/                  React + Vite, JavaScript and CSS (student, admin, UI kit)
  src/pages/              Home, Predict, Checkout, Reports, Admin, UIKit
  src/components/         Reusable buttons, fields, modals, stepper, toasts
  src/styles/             Complete green UI/UX token and component stylesheet
backend/app/
  core/                   Settings, SQLAlchemy models, OTP storage, security, bootstrap
  features/
    auth/                 Passwordless student OTP, staff sign-in, sessions
    predictions/          Request handling and explainable historical matching
    payments/             Cashfree create-order, HMAC webhook, backend verification
    admin/                Import staging/validation/publication, payments, audit
    career/               Curated interest mappings, research approval API
    reports/              Paid PDF report download
  integrations/           Cashfree, Brevo, Cloudflare R2
  workers/                Celery + scheduled OpenAlex draft scan
backend/alembic/          Schema migrations
backend/tests/            API integration tests
postman/                  Postman collection + local environment
docs/                     UI kit, feature specifications, architecture and launch checklist
infrastructure/nginx/     SPA fallback and FastAPI reverse proxy
```

## Testing with Postman

Import both files in `postman/` into Postman. Set **EduGuide Local Demo** environment. Run the **Student full flow** first, then **Admin data management**. Postman automatically preserves HttpOnly cookies via its cookie jar; if your Postman session doesn't, use the same tab/host and check the localhost cookie jar. The `04 - Upload cutoff template CSV` admin request requires selecting `frontend/public/cutoff-template.csv` manually. The admin example file is **synthetic**. See `docs/POSTMAN.md`.

Backend automated tests (from `backend/`):

```bash
python -m pip install -r requirements-dev.txt
pytest -q
```

These tests run on an isolated demo SQLite file to avoid needing Docker. The deployed Compose setup uses PostgreSQL.

## Configure real services

Copy `.env.example` to `.env`; **never commit `.env`**.

- **Brevo:** `BREVO_API_KEY`, verified `BREVO_SENDER_EMAIL`, sender name. When `ENVIRONMENT=production`, OTPs are emailed using the Brevo API. Rate limiting requires Redis.
- **Cashfree:** set `CASHFREE_CLIENT_ID` and `CASHFREE_CLIENT_SECRET`, with `CASHFREE_ENVIRONMENT=sandbox` while testing. In demo mode, sandbox keys switch on the real Cashfree sandbox checkout and refunds; production keys are ignored in demo mode, so no real money can move. In the Cashfree dashboard add the webhook `https://YOUR-API-DOMAIN/api/v1/payments/webhook` for payment and refund events. Without a public webhook address, use **Update from Cashfree** and **Check status** in the console.
- **Cloudflare R2:** private bucket and S3-compatible API credentials: `R2_ENDPOINT`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET`. Used to archive uploaded raw cutoff files. Paid PDFs are generated on demand; R2 report archiving is not implemented yet.
- **PostgreSQL:** the DB URL points to the `postgres` container on Compose. For production use managed PostgreSQL or a separately backed-up server.
- **Admission data (required for College Intelligence):** a new database has no cutoff records, so the branch list stays empty. After `alembic upgrade head`, load the verified KCET/COMEDK dataset once (about 260k records; checksums are verified; safe to re-run):
  `cd backend && python -m app.seed_admission_data` (add `--replace` to reload).
  With Docker: `docker compose run --rm --no-deps -v ./data:/data:ro api python -m app.seed_admission_data`.
  The source files live in `data/verification/`, which is git-ignored: copy that folder when you clone the project.
- **Docker:** the local Nginx web container proxies `/api` to the internal FastAPI container; for Cloudflare Pages, configure equivalent same-origin API routing. HttpOnly cookies assume a same-site architecture.

### Production configuration requirements

Before any public deployment, set `ENVIRONMENT=production`, unique strong `SECRET_KEY` and `OTP_PEPPER`, a new staff password, `COOKIE_SECURE=true`, `FRONTEND_URL=https://...`, `PUBLIC_API_URL=https://...`, Postgres, Redis, Brevo API key and Cashfree keys. The backend refuses to start with selected unsafe production defaults. Add HTTPS at the edge, regular backups, MFA, operational monitoring and an audited dataset before accepting real payments. **Demo mode must never be publicly exposed.**

## Real features vs future modules

| Area | Included now | Still required before production |
|---|---|---|
| UI/UX | Responsive student journey, admin, green tokens, toast feedback, modal, focus, loading/skeleton and empty states | Browser usability/accessibility test pass |
| Login | Brevo-email OTP, login at final conversion step, HttpOnly cookie, admin password | Staff MFA, user session revocation, stronger abuse controls |
| Payment | Cashfree order creation + signature-checked webhook + server-side order status verification | Live merchant account testing, reconciliation, invoice/tax workflow |
| Admission guidance | Admin CSV/XLSX import, historical closing-rank fit, explainable report | Verified KEA/COMEDK sources, normalization, actual forecasting models, backtesting, seat matrices |
| AI careers | Curated interest-branch mappings, research library with source metadata, scheduled OpenAlex draft acquisition | Self-hosted Qwen inference, automated GDELT ingestion, evidence scoring, validated occupational mapping |
| Storage | PostgreSQL and R2 import archive; optional demo local storage | Private PDF archival, backups and retention rules |

## Important official docs

- Cashfree web checkout: https://www.cashfree.com/docs/payments/online/web/checkout
- Cashfree webhook verification: https://www.cashfree.com/devstudio/preview/pg/tools/webhookVerification
- Brevo transactional email: https://developers.brevo.com/docs/send-a-transactional-email
- Cloudflare R2 signed URLs: https://developers.cloudflare.com/r2/api/s3/presigned-urls/

This project is written from scratch; it does not reuse the uploaded legacy predictors' code.
