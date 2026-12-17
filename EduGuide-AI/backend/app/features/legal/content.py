"""Review-only sample policies; they are never automatically approved for production."""
TERMS_DRAFT = """DRAFT — FOR LEGAL REVIEW ONLY. NOT AN APPROVED TERMS OF SERVICE.

Namma College is an independent educational guidance service for engineering applicants. It provides information drawn from available historical entrance-exam and counselling cutoff records. It is not KEA, COMEDK, a college, or a seat-allotment authority.

A purchase provides access to one identified digital guidance report. The same purchased report can be reopened without another charge. It is not payment for college admission, seat allocation, or a particular outcome. Fees and refund eligibility must be described in a separately approved Payment and Refund Policy before live checkout is enabled.

Student-submitted exam, rank, counselling category, interests and contact information are used to deliver requested guidance. Do not submit data belonging to another person without permission. Information may be imperfect or out of date. Independently verify counselling eligibility, reservations, quotas, closing ranks and college availability with official authorities.

Students should use the contact route listed in the approved policy to request help or to raise grievances. Final production terms must set governing entity details, support contacts, dispute resolution and applicable consumer rights. Nothing in a future policy may exclude mandatory legal rights.

This draft cannot be treated as an executed contract or published legal advice."""

PRIVACY_DRAFT = """DRAFT — FOR LEGAL REVIEW ONLY. NOT AN APPROVED PRIVACY NOTICE.

Namma College collects the email address used for OTP sign-in; rank, exam, category, interests, budget and preferred location submitted for report generation; necessary payment order status and transaction references; and the timestamp and version of your legal acknowledgments.

Namma College processes this information to provide the requested admission report, customer support, fraud prevention, operational security and legally required records. The payment gateway handles card and UPI payment credentials; Namma College must not collect card numbers or UPI PINs.

Access to reports is restricted to the authenticated account that purchased them. Service providers such as email delivery, storage and payment processing receive only data necessary for their functions under applicable agreements. No sale of student data is intended. Optional educational emails require a separate unchecked opt-in.

Production notice must specify the responsible legal entity, contact/grievance officer, accurate data retention periods, children's-data safeguards, rights-request process, processors, security measures and applicable law, with legal review and verified deployment settings.

This sample is for development and testing only. Do not treat it as a published privacy policy."""

DISCLAIMER = """Namma College provides informational admission and career guidance only. It is not the Karnataka Examinations Authority (KEA), COMEDK, or any participating college and cannot allocate seats. Historical cutoff comparisons and recommendations do not guarantee admission, college, branch, or seat allotment. Official counselling rules, eligibility, category and quota criteria, available seats, college requirements, and final allotment decisions determine the actual result. Data may be incomplete or change between counselling rounds. Verify critical information directly with KEA, COMEDK and the relevant college before making decisions. Payment provides access to a digital guidance report, not a promised admission outcome."""


# ---------------------------------------------------------------------------
# Production policies. Lines starting with "## " are section headings.
# {support_email} is filled in from SUPPORT_EMAIL when the page is served.
# Changing the text needs a new POLICY_VERSION so earlier acceptances stay traceable.
# ---------------------------------------------------------------------------
POLICY_VERSION = '2026-12-17'

TERMS = """Effective 17 December 2026. Please read these terms before using Namma College. By using the website or buying a report you agree to them. If you do not agree, please do not use the service.

## 1. What Namma College is
Namma College is an independent online guidance service for students taking KCET and COMEDK engineering counselling in Karnataka. We estimate which colleges and branches a rank may reach, based on closing ranks published in earlier years and rounds, and we offer free career information.
Namma College is not the Karnataka Examinations Authority (KEA), COMEDK, any college, or any government body. We are not connected with them and we cannot allot, reserve or promise a seat.

## 2. Predictions are estimates, not guarantees
Every prediction, range, chance label (such as Safer, Target or Reach), ranking, list order and comparison is an estimate made by a statistical model from past data. Past cutoffs do not decide future cutoffs. Seat matrices, the number of applicants, reservation rules, fees and counselling rules change every year and even between rounds, sometimes by a large amount.
We do not guarantee that you will get any college, branch, seat, category benefit or result shown on the website, in a report, in a PDF or by the assistant. The final allotment is decided only by KEA, COMEDK or the college concerned.
You must check eligibility, category and quota rules, documents, deadlines, fees and seat availability on the official KEA and COMEDK websites and with the college before you enter options, pay any fee or make any decision.

## 3. Your responsibility
You decide which colleges to choose, in what order, and whether to accept, keep or give up a seat. You are responsible for entering correct details (exam, rank, category, round and branches). A wrong detail gives a wrong result. Use Namma College as one input among others, together with official information and advice from parents, teachers and counsellors.

## 4. Careers, jobs, research and the assistant
Job and internship listings, research papers and news are collected automatically from employers' career pages and other public sources. We do not verify, endorse or recruit for any employer and we are not responsible for any listing, its accuracy, or what happens when you apply. Never pay anyone to get a job. Roadmaps are general guidance, not a promise of employment.
Answers from the assistant are generated automatically and can be wrong or incomplete. Do not rely on them alone.

## 5. Accounts
You sign in with a one-time code sent to your email. Keep access to your email secure and do not share codes. One person should use one account. We may suspend or close an account that is misused, used to copy our data in bulk, or used to break these terms or the law.

## 6. Payment and what you buy
The price is shown before you pay and is charged once for one college report for the details you entered. Payments are processed by our payment partner (Cashfree Payments). We never see or store your card number, UPI PIN or bank password.
What you buy is access to a digital report and its PDF for the details you entered. You are not paying for admission, a seat, counselling, or any outcome. Opening the same report again is free.

## 7. Refunds
Because the report is digital and is available as soon as payment succeeds, payments are generally not refundable once the report has been opened.
We will refund the full amount, to the original payment method, if you were charged more than once for the same report, if money was taken but the report was never made available to you, or where the law requires a refund. Write to us within 7 days of payment with your registered email and payment reference. Approved refunds are usually credited by the bank within 5 to 7 working days.
A refund is not given because a prediction did not match the final allotment, because cutoffs moved, or because you entered wrong details.

## 8. Acceptable use
Do not copy, scrape, resell or republish reports, data or content from the website; do not try to get around payment, sign-in or security; do not overload or attack the service; and do not use it for anything unlawful. Reports are for your personal use.

## 9. Our content
The website, software, design, reports and text belong to Namma College. Official cutoff documents remain the property of the authorities that publish them. You may keep and print your own report for your personal use.

## 10. No warranties
The service is provided "as is" and "as available". Data may be incomplete, delayed or contain errors, including errors in official documents we rely on. We do not promise that the service will always be available, error-free or suitable for your purpose.

## 11. Limitation of liability
To the fullest extent allowed by law, Namma College and the people who run it are not responsible for any loss or harm arising from your use of, or reliance on, the website, predictions, reports, listings or the assistant. This includes not getting a seat or branch, choices you made in counselling, fees paid to colleges or authorities, lost opportunities, or any indirect or consequential loss.
If we are found liable for anything, our total liability is limited to the amount you paid us for the report concerned. Nothing in these terms limits any right you have that cannot be limited under Indian law.

## 12. Changes
We may update the service, its price and these terms. The version and date at the top show what applies. If we make an important change, the new terms apply from the date shown; continuing to use the service means you accept them.

## 13. Law and disputes
These terms are governed by the laws of India. Please contact us first so we can try to resolve any concern. Subject to that, the courts at Bengaluru, Karnataka have jurisdiction.

## 14. Contact and grievances
For help, refunds or complaints, email {support_email}. We aim to reply within 2 working days and to resolve complaints within 30 days."""

PRIVACY = """Effective 17 December 2026. This policy explains what personal data Namma College collects, why, and the choices you have. It is written to follow the Digital Personal Data Protection Act, 2023 and the Information Technology Act, 2000.

## 1. What we collect
- Account: your email address, and the time you sign in and sign out.
- Report details: exam, rank, category, counselling round, branches and preferred cities that you enter.
- Payments: the order amount, status and reference numbers from our payment partner. We never receive your card number, UPI PIN or bank login.
- Usage and security: IP address, approximate location derived from it (city and country), device and browser type, pages and links you open on Namma College (including job, internship and research links), and error logs.
- Messages: questions you ask the assistant and anything you send us by email.
You do not need to give us your name, phone number, marks card or any identity document, and please do not.

## 2. Why we use it
- To create, save and show your college report and send it to your email.
- To sign you in and keep your account secure, including detecting fraud and misuse.
- To process payments and refunds and keep the records the law requires.
- To understand which features and links are used so we can improve the service.
- To answer your questions and complaints.
We use your data only for these purposes, on the basis of your consent and our legitimate need to provide the service you asked for and to meet legal duties.

## 3. What we never do
We do not sell or rent your personal data. We do not share your rank or report with colleges, coaching centres or agents. We do not send marketing email unless you ask for it.

## 4. Who processes data for us
We use trusted service providers, only for what they need to do for us: hosting and database (Supabase), file storage (Cloudflare R2), email delivery (Brevo), and payments (Cashfree Payments). Some of them may store data on servers outside India, with safeguards required by their agreements and Indian law. We may also share data if a court, regulator or law requires it.

## 5. How long we keep it
- Your account and reports: while your account is open, so you can reopen them. We delete them within 30 days after you ask us to close your account.
- Payment and refund records: for 8 years, as required by tax and accounting law.
- Security and activity logs: up to 1 year.

## 6. Cookies
We use only the cookies needed to keep you signed in and secure. They are not used for advertising and we do not use third-party ad trackers.

## 7. Security
Sign-in uses one-time email codes. Sessions are stored securely and end on sign-out. Data is encrypted in transit (HTTPS), and access by our team is limited and logged. No system is perfectly secure; if a breach affects you, we will inform you and the authorities as the law requires.

## 8. Children
Many students using Namma College are under 18. If you are under 18, please use the service with the knowledge of a parent or guardian, who may also pay for the report. We do not track children for advertising or build behavioural profiles of them.

## 9. Your rights
You can ask us to show you the personal data we hold about you, correct it, delete it or close your account, and you can withdraw consent at any time (this may mean you can no longer use the service). You can also nominate someone to exercise these rights on your behalf. Email {support_email} from your registered email address; we reply within 30 days. If you are not satisfied, you may complain to the Data Protection Board of India.

## 10. Changes
We may update this policy. The date at the top shows the current version, and important changes will be shown on the website.

## 11. Contact and grievance officer
Namma College, Bengaluru, Karnataka, India. Email: {support_email}."""
