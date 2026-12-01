# EduGuide UI/UX kit — v1

The UI is intentionally lightweight: admissions guidance first, no wall of charts, no pre-form login, and no fake prediction confidence percentages.

## Visual foundations

| Token | HEX | Usage |
|---|---|---|
| Primary | `#087a4c` | Main CTAs, active steps, focus details |
| Primary dark | `#075c3b` | Hover/pressed, dark-brand text |
| Ink | `#16251e` | Titles and body copy |
| Muted | `#6e7e73` | Secondary labels |
| Page | `#f8faf8` | App background |
| Surface | `#ffffff` | Forms, cards, admin panels |
| Border | `#e3eae5` | Dividers, field borders |
| Soft green | `#eaf6ef` | Selected chips, contextual info |
| Warning | `#fff3dc` | Near-cutoff and demo caution |

Typography: **Manrope** for headings; **DM Sans** for controls and body. Fonts come from Google Fonts and are subject to the fonts' open licenses; optionally self-host for strict privacy. Solid colour blocks and restrained shadows. No unnecessary gradients, animated backgrounds or distracting illustration dependencies.

## Interaction inventory (implemented)

| Element | Rest | Hover/focus | Selection/success | Loading/error |
|---|---|---|---|---|
| Primary CTA | Emerald filled | Darkens, slight lift, keyboard ring | Press feedback | Disabled and spinner |
| Input | White with soft border | Green border + soft ring | Valid user entry | Inline rank error |
| Exam segmented | Gray group | Bright card focus | Green check + white selected surface | — |
| Interest chip | Outlined | Green border, 1px lift | Green tint + check | 5 selections maximum |
| Stepper | Neutral circles | N/A | Filled green current, check for completed | — |
| OTP dialog | Modal overlay | Escape closes, background click closes | Verified toast and transition | Error toasts, submit spinner |
| Cashfree payment | One prominent CTA | Hover / disabled until valid phone | Confirmed payment, result redirect | Pending provider status / error toast |
| Reports | Collapsed 7 recommendations | Hover highlight | Show more / show less | Skeleton, empty message |
| Admin upload | File picker + stage | Highlighted dashed outline | Confirmation toast | Validation error list |
| Admin publish | Confirm action | Keyboard and hover | Published status chip | Disabled if validation errors |
| Admin tables | Search input | Focus ring | Dynamic row filtering | Empty filtered state |
| Global toasts | Bottom-right, stacked | Dismiss button | Green success, blue info | Red error, 3.5s default |

## Responsive and accessibility

- Desktop navigation collapses below 790px; sidebar becomes slide-out menu.
- Small screens use stacked form fields, report cards and 1–2 column metrics.
- Inputs have explicit labels; the focus ring is visible.
- Toasts use Sonner; modals respond to Escape. Reduced-motion users have animations disabled by CSS.
- Remaining accessibility work: detailed screen-reader testing, full focus trap and return-to-trigger focus on modal close, error announcements review, 200% zoom testing.

## Screen catalogue

1. `/` landing page: value proposition, preview, 3-step how-it-works and CTA.
2. `/predict`: form step 1 exam/rank/category; step 2 interests/location/budget; step 3 review.
3. One-time email OTP modal **only after** the user clicks to get the paid report.
4. `/checkout/:id`: Cashfree checkout or clearly labeled local demo simulator. Phone field only for real checkout.
5. `/report/:id`: college matches, career insights, methodology, PDF download.
6. `/my-predictions`: existing reports, payment pending flows and empty states.
7. `/admin/login`: separate restricted login.
8. `/admin`: overview, cutoff uploads and review, career research, payments, students and audit.
9. `/ui-kit`: live interactive styles and toast examples.

## UX principles

- **No login wall** until a student has entered their data and actively requests a prediction.
- Every payment has an explicit price label, never automatic recharging.
- Purchase grants re-access to **the same saved request** without another charge.
- Historical admissions fit is labeled as such, without unsupported admissions percentages.
- Demo data is prominently flagged on the result screen and downloadable PDF.
- Source metadata must be attached to published real career claims.
