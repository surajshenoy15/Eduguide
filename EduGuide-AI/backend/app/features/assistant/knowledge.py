"""Instant, offline answers for the floating assistant.

Used when no Claude API key is configured, or when the live model does not
start answering inside the latency budget. Answers are general guidance about
Namma College and Karnataka engineering admissions; they never quote cutoffs.
"""
import re

PLATFORM_FACTS = """\
Namma College helps Indian engineering aspirants with KCET and COMEDK admission guidance and free career exploration.
- College Intelligence: enter exam (KCET or COMEDK), exact rank, category and preferred branches. Exploring is free and needs no login. A personalised historical-cutoff report costs {price}; email OTP sign-in happens only at checkout, then payment through Cashfree.
- Reports: show Safer / Target / Reach historical fits against past closing ranks, can be downloaded as PDF, and can be reopened free from "My reports". Each new prediction request is a new {price} report.
- Report assistant: paid reports have a chat page that explains the report using only that report's sourced data.
- Career Intelligence (free): branch discovery, career roadmaps, technology research, industry/hiring signals, jobs, internships and tech news.
- Guide page (/guide) explains how to use the site; legal pages cover terms, privacy and the admission disclaimer.
- Namma College gives independent historical guidance, never guaranteed admission or official seat allotment. Always verify with KEA (KCET) or COMEDK.
"""

_KB = [
    (("price", "cost", "fee", "pay", "rs", "rupee", "50", "charge", "paid", "free"),
     "**Pricing:** exploring Namma College is free and needs no login. A personalised "
     "College Intelligence report costs **{price}** per prediction request. Reopening a "
     "report you already bought from **My reports** is free. Career Intelligence "
     "is completely free."),
    (("predict", "prediction", "start", "begin", "college", "which college", "get", "rank", "how do i", "use"),
     "**Getting a college prediction:**\n1. Open **Find my colleges**.\n"
     "2. Choose KCET or COMEDK and enter your exact rank.\n3. Pick your category and preferred branches.\n"
     "4. Review, then verify your email with a one-time code and pay {price}.\n"
     "5. Your report lists Safer, Target and Reach options you can compare and download as PDF."),
    (("safer", "target", "reach", "fit", "safe", "chance", "probability", "guarantee"),
     "**Safer / Target / Reach** compare your rank with past closing ranks:\n"
     "- **Safer** – your rank was at or better than a matching historical closing rank.\n"
     "- **Target** – your rank was close to it.\n- **Reach** – your rank was beyond it; a more ambitious option.\n"
     "These are planning signals from history, not admission probabilities or guarantees."),
    (("otp", "login", "sign", "account", "email", "password", "verify"),
     "**Sign-in:** there are no passwords. You only verify your email with a 6-digit one-time code "
     "when you check out a report, and your account is created automatically."),
    (("report", "pdf", "download", "my predictions", "reopen", "history"),
     "**Your reports** live under **My reports**. Open any paid report to compare options, "
     "chat with the report assistant, or download the PDF — reopening is always free."),
    (("refund", "failed", "payment failed", "deducted", "cashfree", "transaction"),
     "**Payments** are processed securely by Cashfree. If money was deducted but your report did not "
     "unlock, wait a few minutes and reopen **My reports** — the backend verifies the payment. "
     "If it still doesn't show, contact support with your order details."),
    (("career", "job", "internship", "salary", "future", "roadmap", "skills", "news", "industry"),
     "**Career Intelligence** (free) helps you explore engineering branches, career roadmaps, "
     "technology research, hiring signals, jobs, internships and tech news. Open it from the top menu."),
    (("branch", "cse", "ece", "eee", "mech", "civil", "aiml", "ise", "ai", "computer", "electronics", "choose"),
     "**Choosing a branch:** match it to what you enjoy — software and problem solving (CSE, ISE, AI/ML), "
     "circuits and communication (ECE), power and machines (EEE), design and manufacturing (Mechanical), "
     "or infrastructure (Civil). Career Intelligence has branch discovery and roadmaps; "
     "college fit for each branch is in your College Intelligence report."),
    (("kcet", "kea", "cet", "karnataka"),
     "**KCET** is conducted by the Karnataka Examinations Authority (KEA). Engineering seats are "
     "allotted through KEA counselling rounds using your rank, category and option entry. "
     "Always confirm dates, eligibility and documents on the official KEA website."),
    (("comedk", "uget", "private"),
     "**COMEDK UGET** fills seats in Karnataka's private (consortium) engineering colleges through "
     "COMEDK counselling rounds. Check the official COMEDK website for schedules, eligibility and fees."),
    (("category", "reservation", "gm", "sc", "st", "obc", "2a", "2b", "3a", "3b", "quota", "hk", "rural", "kannada"),
     "**Categories:** cutoffs differ by category (e.g. GM, SC, ST, 1, 2A, 2B, 3A, 3B and special quotas). "
     "Select your exact category in the prediction form. Eligibility for any reservation is decided "
     "by the official authority — verify your certificates with KEA or COMEDK."),
    (("document", "certificate", "verification", "counselling", "counseling", "round", "option entry", "allotment", "seat"),
     "**Counselling basics:** register, complete document verification, fill option entry in priority "
     "order, then accept/choose after each round's allotment. Exact rounds, documents and deadlines are "
     "published by KEA (KCET) and COMEDK — follow their official notifications."),
    (("accurate", "data", "source", "cutoff", "reliable", "trust", "how does", "method"),
     "**Our method:** Namma College compares your rank with source-linked historical closing ranks for the "
     "same exam, category and branch. It's transparent historical guidance — not ML forecasting, "
     "not official allotment, and never a guarantee."),
    (("hi", "hello", "hey", "help", "who are you", "what can you"),
     "Hi! I'm the **Namma College assistant**. Ask me about college predictions, KCET/COMEDK counselling, "
     "choosing a branch, careers, pricing or how to use the site."),
]

_STOP = {"the", "a", "an", "is", "are", "to", "of", "for", "in", "on", "my", "me", "i", "and", "or",
         "it", "can", "what", "with", "be", "do", "does", "you", "your", "this", "that", "how"}


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in _STOP}


def platform_facts() -> str:
    """PLATFORM_FACTS with today's price."""
    from app.core.pricing import current_price_label
    return PLATFORM_FACTS.replace("{price}", current_price_label())


def instant_answer(question: str) -> str:
    from app.core.pricing import current_price_label
    return _instant_answer(question).replace("{price}", current_price_label())


def _instant_answer(question: str) -> str:
    q = question.lower()
    words = _tokens(question)
    best, best_score = None, 0.0
    for keys, answer in _KB:
        score = 0.0
        for key in keys:
            if " " in key:
                score += 2.0 if key in q else 0.0
            elif key in words:
                score += 1.0
        if score > best_score:
            best, best_score = answer, score
    if best:
        return best
    return ("I can help with KCET/COMEDK college predictions, counselling steps, branch choice, careers "
            "and using Namma College. Could you rephrase your question with a bit more detail?")
