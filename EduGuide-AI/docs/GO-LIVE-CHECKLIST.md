# Go-live checklist: do not skip

- [ ] Use verified official KEA and COMEDK datasets with exact sources, years, rounds, categories, and seat matrices. Eliminate synthetic demo records in production.
- [ ] Decide whether to launch only historical fit, or train and externally validate ML forecast models. If claiming predictions, validate calibration and prediction error by year/category/programme.
- [ ] Install production TLS, same-origin frontend/API routing and review cookie, CORS and CSRF posture.
- [ ] Change all default credentials, keys, OTP pepper and staff passwords. Add staff MFA and secure recovery.
- [ ] Enable verified Brevo sending domain and test OTP delivery, bounce handling, abuse/rate limiting and email privacy.
- [ ] Run Cashfree sandbox end-to-end: order creation, real checkout popup/redirect, correct sandbox webhook, refund test, payment reconciliation, and failure/timeout cases. Switch to production keys only after approval.
- [ ] Ensure no demo payment path or demo OTP appears in the public app (`ENVIRONMENT=production`).
- [ ] Configure Cloudflare R2 private bucket, backup, retention and access policies. Archive official raw source documents.
- [ ] Configure PostgreSQL backups, Alembic migration workflow, non-root containers, observability, secrets management and firewall rules.
- [ ] Add full money ledger: gross amount, provider fee, GST on fees, refunds, settlement IDs, transaction audits and tax invoices/receipts.
- [ ] Add model governance, age-appropriate data handling, appropriate privacy notices, data deletion and retention policies.
- [ ] Exercise end-to-end Playwright browser tests, accessibility audits and mobile device testing.
- [ ] Confirm all third-party API and open-weight model license terms for actual production versions.
