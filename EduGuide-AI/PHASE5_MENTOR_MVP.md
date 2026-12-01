# EduGuide AI — Phase 5: verified mentor MVP

## Delivery scope

This phase introduces a **separate, independent mentorship service**. A ₹50 admission-report purchase does **not** pay for mentor sessions, and this release does not charge for mentorship. Do not promise paid-session entitlements until the product owner has approved mentor pricing, cancellation/refund policies, and consent language.

- Public `/mentors` directory lists **only active, admin-approved** real mentors. Empty directory is intentional if none have been vetted. No fictitious profiles are seeded.
- An existing email-OTP-verified student account may be invited as a mentor. Its student role and paid report entitlements remain unchanged. Profile status starts **pending**, invisible to the public.
- Only the **super admin** may upload identity/affiliation evidence (private object storage) and attest independent verification before enabling a mentor. A profile without reviewed evidence cannot be approved.
- Approved mentor may offer bounded time slots; student may request an open time. A database row lock serializes booking requests, so no double-reservation of the same slot in PostgreSQL.
- Student can cancel, request a new time, and submit private feedback or a complaint after completion. Mentor and super admin can confirm/decline/complete, and administrative exceptions are audit logged.
- Student reports are only associated with a mentor request when explicitly selected; a separate checkbox records consent to share context. Mentor APIs **do not expose report contents** in this version.
- Email outbox persists student/mentor status notifications and retries through Redis/Celery. Emails contain neither purchased reports nor meeting URLs. The authenticated owner sees a private meeting URL once the booking is confirmed.

## Routes

- `GET /api/v1/mentors`, `/mentors/{id}` (public)
- `GET /api/v1/mentors/me`, `/mentors/me/slots`; `POST /mentors/me/slots`, `/mentors/me/slots/{id}/close` (approved mentor)
- `POST /api/v1/mentor-requests`; `GET /mentor-requests/mine`, `/mentor-requests/assigned`; `POST /mentor-requests/{id}/cancel`, `/reschedule`, `/decision`, `/feedback`
- `GET /api/v1/admin/mentors`, `/admin/mentor-requests`, `/admin/mentor-requests/feedback`; `POST /admin/mentors`, `/admin/mentors/{id}/evidence`, `/approve`, `/disable`, `/admin/mentor-requests/{id}/decision`, `/admin/mentor-requests/feedback/{id}/moderate`

## Deployment / verification

1. Apply Phase 5 patch **on top of Phase 4**. Back up PostgreSQL and verify the backup BEFORE migration.
2. `docker compose build migrate api web`
3. `docker compose run --rm migrate` (expected revision `0005_mentor_mvp`; additive)
4. `docker compose up -d api web`
5. Visit `http://localhost:5173/mentors`, `http://localhost:5173/mentor/dashboard`, and the admin portal's Mentors tab.
6. For email dispatch in a configured environment, start the existing worker and beat services:
   `docker compose --profile research up -d worker beat`.
   This profile also enables the previously configured daily research scan. In demo mode, email delivery is simulated; pending outbox items will only be attempted by the worker when running.
7. Review the `/api/v1/mentors` OpenAPI endpoint and use the Phase 5 Postman folder. The mentor must create/verify their EduGuide student account before admin creates a pending mentor profile.

## Acceptance gates / deferred features

- Do **not** approve real mentors without an internal process for securely receiving and independently checking a true affiliation document. File signature checks are not malware scanning. Add malware detection, file retention controls, verified institutional affiliation procedures and local legal approval before a public launch.
- Live Brevo notifications, rate-limit behavior under concurrency, PostgreSQL slot contention, all browser/mobile flows, and separate mentor privacy/complaint policies must be acceptance-tested. Only the local Python test suite and JSX syntax/migration tests have been executed in this development environment.
- **Not included:** native video calls, WhatsApp/SMS, automatic calendar sync, mentor payouts, automatic placement/admission verification, or mentor access to other students' reports. Manual verified-meeting URLs only.
- If no real mentors are approved, keep the directory empty and show the built-in launching message.
- Never run `docker compose down -v`, `alembic downgrade`, or delete local volumes.
