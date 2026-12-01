# Phase 2 — Legal consent and student guide

## What changed
- Additive migration `0003_legal_consent` creates versioned policy documents and immutable acceptance receipts.
- `GET /api/v1/legal/documents` exposes current terms/privacy and the disclaimer.
- `POST /api/v1/legal/acceptances` requires authenticated ownership of a prediction, explicit terms and no-guarantee flags, and the exact current document versions.
- Cashfree `create-order` checks the versioned consent record on the backend, even in demo mode.
- The review screen shows two unchecked mandatory acknowledgments and a separate optional email opt-in.
- `GET /api/v1/guide` and `/guide/faqs` serve a publicly accessible 10-step guide.
- Public `/guide`, `/legal/terms`, `/legal/privacy`, `/legal/disclaimer` routes and accessible footer links.
- The report and checkout show an admission warning; PDFs stamp each page and have a full disclaimer page.
- Super admins can create and publish new versions of approved policies through audited endpoints.

## Release blockers / deliberately deferred
- Initial policies are **development-only DRAFTS** seeded in demo mode. They are not legal approvals or production-ready terms.
- In production, public policy endpoints and checkout refuse missing published policies. A human owner must approve legal text and upload/publish it via the admin endpoints.
- Correct legal entity, contact, grievance, minors/guardians, consumer rights, refund policy and retention periods require qualified review.
- Mentor-specific policy, policy CMS UI, guide CMS editing and age verification remain follow-on work.
- No verified admission source records have been published automatically; production payment still requires actual source-reviewed coverage.

## Deployment
1. Backup PostgreSQL (do not delete volumes).
2. `git apply --check EduGuide_AI_Phase2_Legal_Guide.patch` then `git apply EduGuide_AI_Phase2_Legal_Guide.patch` from actual nested project directory.
3. `docker compose build migrate api web`.
4. `docker compose run --rm migrate`.
5. `docker compose up -d api web`.
6. `docker compose exec -T api alembic current` (expect `0003_legal_consent`).
7. Visit `/guide` and `/predict` and test checkout with checked/unchecked consent.

## Safe rollback
Do not downgrade or delete `legal_acceptances`. Revert application code only after approval and preserve the versioned receipts in PostgreSQL.
