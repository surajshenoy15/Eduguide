# EduGuide architecture and expansion points

## Initial domain boundaries

- `auth`: passwordless student email OTP, admin password login, session.
- `predictions`: input validation, persisted paid requests, result ownership, historical baseline service.
- `payments`: immutable amount determined server-side, Cashfree order, verified HMAC webhook / remote order, idempotent paid unlock.
- `admin`: role enforcement, staged CSV/XLSX import, data review and publication, payment records, audits.
- `career`: curated technology-to-branch education mappings, reviewed research library.
- `reports`: generation and authorization of private PDF responses.
- `integrations`: Brevo transactional email, Cashfree gateway, R2 object storage.
- `workers`: Celery app and a conservative daily OpenAlex metadata ingestion prototype.

## Container topology

```text
Browser -> Web (Nginx static SPA)
         -> /api/v1 FastAPI service
                   ├── PostgreSQL (core state)
                   ├── Redis (OTP, rate limits, worker broker)
                   ├── Cloudflare R2 (uploaded source archive)
                   ├── Brevo email API (real-mode OTP)
                   └── Cashfree orders/verify/webhook (real-mode payments)
Celery worker + beat (optional profile) -> OpenAlex research metadata -> draft items
```

Production uses a TLS edge, Dockerized API and workers, managed PostgreSQL with backups, Redis and private R2. The frontend is best served from the same registrable site as `/api` to simplify session cookies. Cloudflare Pages requires compatible reverse-proxy/Worker routing if serving on another hostname.

## Admission forecast upgrade

1. Import official source PDFs into a document archive; extract and verify tables (not automatic in this starter).
2. Normalize college code aliases, branch aliases, quota/category names, and valid institution-programme offerings by year.
3. Collect seat matrices and appropriate official counselling rounds.
4. Build out-of-time backtests against official subsequent year outcomes.
5. Compare previous-year and robust multi-year baselines against CatBoost/LightGBM quantile models.
6. Publish predicted rank ranges only after calibration and human approval.
7. Keep **actual cutoffs** clearly distinct from **forecast rank ranges**; never generate fake admission probabilities.

## Commercially permitted self-hosted career AI upgrade

- Assess exact Qwen model checkpoint license and trademark obligations before hosting. Candidate: Qwen3.5 Apache-2.0 checkpoints; separately verify any embedding model terms.
- Run Ollama or vLLM as a separate GPU service; not included in default compose due to memory/VRAM costs.
- Ingest GDELT news metadata and OpenAlex academic records. Use full-text content only when the source license allows it; cite links and record evidence dates.
- Use structured extraction and retrieval with embeddings, PostgreSQL pgvector and a human-approved education knowledge graph.
- Create calibrated **trend evidence indicators** (research/hiring/investment) separately, not arbitrary popularity percentages.
- Maintain a reviewed publish/rollback path for any recommendation-visible model output.

## Payment correctness and limitations

Cashfree webhook verification computes Base64(HMAC_SHA256(secret, timestamp + exact raw body)), not HMAC over parsed JSON. Access is unlocked only for matching `order_id`, amount, currency and successful verified status. Confirmed orders are idempotent. Browser callbacks never unlock a report.

The starter supports one-time payments; recurring SaaS subscription billing, refunds, reconciliation, invoice generation, chargebacks and tax collection must be added before a full institution subscription product can launch.

### Optional Qwen research draft hook

`backend/app/integrations/qwen.py` supports `OLLAMA_URL` and `QWEN_MODEL` and requests JSON from a local/self-hosted Ollama endpoint. If configured, the scheduled OpenAlex task can propose a **draft** summary and candidate branch codes, relying only on research metadata. Such output is never auto-published. Default Compose does **not** launch Ollama or download model weights. Verify the chosen checkpoint's license, obtain suitable compute, and connect an internal trusted Ollama endpoint before enabling it.
