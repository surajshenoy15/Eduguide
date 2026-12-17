"""Grounds college questions in Namma College's 2025 Round 1 closing-rank records.

`analyse(question, prior_user_messages)` works out what the visitor is asking:

* which colleges they mean - curated short names (RVCE, MSRIT...), any of the
  366 colleges in the data by acronym (GAT, RRIT), name or address words
  ("raja reddy"), or a close spelling - plus branches;
* their rank, exam and category, remembered from earlier messages;
* whether it's an eligibility question ("46000 rank, can I get into GAT?")
  or a comparison ("RVCE ECE vs MSRIT CSE").

Earlier colleges are reused only for genuine follow-ups ("what about ECE
there?"). A name we can't find is reported as unknown rather than silently
answered with the previous college. A lower closing rank means the seat
filled with better-ranked students (higher demand).
"""
import difflib
import gzip
import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "predictions" / "historical_preview_data_v1.json.gz"
DATA_YEAR = 2025

# Curated short names -> (question regex, official label regex).
COLLEGES = {
    "RVCE": (r"\brvce\b|\br\.?\s?v\.?\s?(college|ce)\b|rv college", r"r\.?\s?v\.? college of engineering"),
    "MSRIT": (r"\bms\s?rit\b|\bm\.?\s?s\.?\s?r\.?\s?i\.?\s?t\b|\bramaiah\b(?!\s*univ)|\bmsr\s?it\b",
              r"ramaiah institute of technology"),
    "BMSCE": (r"\bbms\s?ce\b|\bbmsce\b|bms college of engineering|\bbms\b(?!\s?it)", r"b\.?\s?m\.?\s?s\.? college of engineering"),
    "BMSIT": (r"\bbms\s?it\b|\bbmsit(m)?\b", r"b\.?\s?m\.?\s?s\.? institute of technology"),
    "PES University": (r"\bpes\s?(u|university)\b|\bpesu\b|\bpes\b(?!\s?(ce|college|itm))", r"^pes university"),
    "UVCE": (r"\buvce\b|visvesvaraya college of engineering", r"visvesvaraya college of engineering"),
    "DSCE": (r"\bdsce\b|dayananda? sagar college", r"dayananda sagar college of engineering"),
    "DSATM": (r"\bdsatm\b|dayananda? sagar academy", r"dayananda sagar academy"),
    "BIT": (r"\bbit\b(?! mesra)|bangalore institute of technology", r"bangalore institute of technology"),
    "SIT Tumakuru": (r"\bsit\b|siddaganga", r"siddaganga institute"),
    "NIE Mysuru": (r"\bnie\b|national institute of engineering", r"national institute of engineering"),
    "SJCE / JSS STU": (r"\bsjce\b|\bjss\s?stu\b|jss science|jayachamarajendra", r"jayachamarajendra|jss science and technology university"),
    "JSSATE": (r"\bjssate\b|jss academy", r"j\.?\s?s\.?\s?s\.? academy"),
    "Sir MVIT": (r"\bsir\s?mvit\b|\bmvit\b|m\.?\s?visvesvaraya institute", r"m\.?\s?visvesvaraya institute of technology"),
    "RNSIT": (r"\brns\s?it\b|\brnsit\b|rns institute", r"rns institute of technology"),
    "NMIT": (r"\bnmit\b|nitte meenakshi", r"nitte meenakshi"),
    "NHCE": (r"\bnhce\b|new horizon", r"new horizon college"),
    "CMRIT": (r"\bcmrit\b|cmr institute", r"cmr institute of technology"),
    "SJBIT": (r"\bsjbit\b|sjb institute|s\.?j\s?b\.? institute", r"s\.?\s?j\s?b\.? institute"),
    "GAT": (r"\bgat\b|global academy", r"global academy of technology"),
    "BNMIT": (r"\bbnmit\b|bnm institute", r"bnm institute|b\.?\s?n\.?\s?m\.? institute"),
    "RRIT": (r"\brrit\b|\br\.?\s?r\.? institute|raja\s?reddy", r"r\.?\s?r\.? institute of technology"),
    "RRCE": (r"\brrce\b|rajarajeswari", r"rajarajeswari college"),
    "RVITM": (r"\brvitm\b|rv institute of technology", r"r\.?\s?v\.? institute of technology"),
    "RV University": (r"\brv university\b|\brvu\b", r"^rv university"),
    "MSRUAS": (r"\bmsruas\b|ramaiah university", r"ramaiah university of applied sciences"),
    "REVA University": (r"\breva\b", r"reva university"),
    "KLE Tech": (r"\bkle\b|\bbvb\b", r"kle technological"),
    "KLS GIT": (r"\bgit\b|\bgogte\b|\bkls\s?git\b", r"gogte institute"),
    "SDMCET": (r"\bsdm\s?cet\b|sdm college of engineering", r"sdm college of engineering"),
    "Malnad CE": (r"\bmce\b|malnad college", r"malnad college of engineering"),
    "PESCE Mandya": (r"\bpesce\b|pes college of engineering", r"p\.?\s?e\.?\s?s\.?\s?college of engineering"),
    "Sahyadri": (r"\bsahyadri\b", r"sahyadri college"),
    "NMAMIT": (r"\bnmamit\b|nitte mahalinga", r"nitte mahalinga"),
    "Acharya IT": (r"\bacharya\b|\bait\b", r"acharya institute of technology"),
    "Dr AIT": (r"\bdr\.?\s?ait\b|ambedkar institute", r"ambedkar institute of technology"),
    "Christ University": (r"\bchrist\b", r"christ"),
    "Alliance University": (r"\balliance\b", r"alliance"),
    # Popular nicknames the official names don't reveal.
    "DBIT": (r"\bdbit\b|don\s?bosco", r"don\s?bosco"),
    "CIT (Cambridge)": (r"\bcit\b|\bcitech\b|cambridge", r"cambridge institute"),
    "BGSIT": (r"\bbgsit\b|\bbgs\b|bgs institute", r"b\.?\s?g\.?\s?s\.? institute|bgs institute"),
    "AMC Engineering College": (r"\bamc\b|\bamcec\b|amc engineering", r"amc engineering"),
    "HKBK": (r"\bhkbk\b|h\.?\s?k\.?\s?b\.?\s?k\b", r"h\.?\s?k\.?\s?b\.?\s?k"),
    "MVJCE": (r"\bmvj\b|\bmvjce\b", r"m\.?\s?v\.?\s?j\b"),
    "ACSCE": (r"\bacs\b|\bacsce\b", r"a\.?\s?c\.?\s?s\.? college"),
    "JIT": (r"\bjit\b|jyothy", r"jyothy institute"),
    "SaIT": (r"\bsait\b|sambhram", r"sambhram institute"),
    "DSU": (r"\bdsu\b|dayananda? sagar univ", r"dayananda sagar university"),
    "City Engineering College": (r"city engineering", r"city engineering college"),
    "TJIT": (r"\btjit\b|\bt\.?\s?john\b", r"t\.?\s?john"),
    "APSCE": (r"\bapsce\b|\baps\b", r"a\.?\s?p\.?\s?s\.? college"),
    "BEC Bagalkot": (r"\bbec\b|basaveshwar", r"basaveshwar engineering"),
}

BRANCHES = {
    "Computer Science (CSE)": (r"\bcse\b|\bcs\b|computer science(?!.*(?:ai|data|cyber))|\bcomputers?\b",
                               "COMPUTER SCIENCE AND ENGINEERING"),
    "Electronics & Communication (ECE)": (r"\bec\b|\bece\b|electronics and communication|electronics & communication|\bentc\b",
                                          "ELECTRONICS AND COMMUNICATION ENGINEERING"),
    "Information Science (ISE)": (r"\bis\b(?= branch| engg| engineering)|\bise\b|information science",
                                  "INFORMATION SCIENCE AND ENGINEERING"),
    "AI & ML": (r"\baiml\b|\bai\s?&\s?ml\b|\bai ml\b|\bai and ml\b|artificial intelligence and machine learning",
                "ARTIFICIAL INTELLIGENCE AND MACHINE LEARNING|COMPUTER SCIENCE AND ENGINEERING \\(AI AND ML\\)"),
    "AI & Data Science": (r"\baids\b|\bai\s?&\s?ds\b|data science",
                          "ARTIFICIAL INTELLIGENCE AND DATA SCIENCE|COMPUTER SCIENCE AND ENGINEERING \\(DATA SCIENCE\\)"),
    "Electrical & Electronics (EEE)": (r"\beee\b|\bee\b|electrical", "ELECTRICAL AND ELECTRONICS ENGINEERING"),
    "Mechanical": (r"\bmech\b|mechanical", "MECHANICAL ENGINEERING"),
    "Civil": (r"\bcivil\b", "CIVIL ENGINEERING"),
    "Aerospace / Aeronautical": (r"\baero", "AEROSPACE ENGINEERING|AERONAUTICAL ENGINEERING"),
    "Biotechnology": (r"\bbiotech", "BIOTECHNOLOGY"),
    "Cyber Security": (r"\bcyber", "COMPUTER SCIENCE AND ENGINEERING \\(CYBERSECURITY\\)"),
}
DEFAULT_BRANCHES = ("Computer Science (CSE)", "Electronics & Communication (ECE)",
                    "Information Science (ISE)", "AI & ML")

# Words that are never part of a college name the visitor is asking about.
STOP = set("""
a an the i im me my we our you your he she it its is am are was were be been do does did can could will
would should shall may might must get got getting gets into in at on of for to from with about and or vs versus
than then which what whats how why when where who whom this that these those there here any some all best better
good great chance chances possible possibility admission admissions seat seats rank ranks ranking cutoff cutoffs
cut off closing kcet comedk cet round rounds category quota gm general year years college colleges branch branches
course courses engineering institute university technology tech management science sciences academy school
bangalore bengaluru mysore mysuru karnataka india city join joining take taking apply applying please tell know
want need like give suggest compare comparison between difference same also still only just very much more less
yes no not okay ok hi hello thanks thank sir madam bro dude placement placements fees fee hostel campus life
score marks percentile percentage scored option options list top one eligible eligibility so if
""".split())

GENERIC = {"college", "colleges", "institute", "university", "technology", "engineering", "academy", "school"}

# College short names that are also everyday or tech words.
WORD_LIKE = {"bit", "sit", "git", "jit", "aps", "acs", "amc", "cit", "bec", "mce", "ait", "nie", "gat", "kle",
             "reva", "christ", "alliance", "impact", "city engineering", "jain", "atria", "oxford", "bgs"}

# The message is about getting into / choosing a college.
COLLEGE_INTENT = re.compile(
    r"\b(get|got|getting|join|joining|admission|admissions|seat|seats|cutoffs?|cut off|rank|kcet|comedk|"
    r"college|colleges|campus|placements?|fees|branch|cse|ece|ise|eee|better|vs|versus|compare|"
    r"chances?|eligible|counselling|counseling|option entry|allot\w*)\b")

# Asking whether they can get a seat (as opposed to opinions like "is it good for placements").
ADMISSION_ASK = re.compile(
    r"\b(get|got|getting|join|joining|admission|seat|seats|cutoffs?|cut off|chances?|eligible|into|possible)\b")

# A word-like short name counts as a college only right after one of these ("what about sit").
POINTER = r"\b(?:about|get|into|join|at|vs|versus|or|and|than|between|in|for|is|of)\s+$"


@dataclass(frozen=True)
class College:
    name: str
    labels: frozenset


@dataclass
class Context:
    mode: str = "none"                 # eligibility | compare | unknown | none
    colleges: list = field(default_factory=list)
    rows: list = field(default_factory=list)
    rank: int | None = None
    exam: str = "KCET"
    exam_stated: bool = False
    category: str = "GM"
    category_stated: bool = False
    category_fallback: bool = False
    unknown: str = ""
    options: list = field(default_factory=list)
    other_year: int | None = None
    follow_up: bool = False            # rank came from an earlier message (reminders already given)


# ---------- data ----------

def _norm(text):
    return re.sub(r"[^a-z0-9]", "", str(text or "").lower())


@lru_cache(maxsize=1)
def _records():
    from app.features.predictions.branch_normalization import canonical_branch
    data = json.load(gzip.open(DATA, "rt", encoding="utf-8"))
    out = []
    for exam in ("KCET", "COMEDK"):
        for r in data.get(exam, []):
            if r.get("round") != 1:
                continue
            try:
                rank = float(r["closing_rank"])
            except (TypeError, ValueError, KeyError):
                continue
            out.append((exam, r.get("category"), r["college"],
                        canonical_branch(r["branch"]) or r["branch"].upper(), rank))
    return out


@lru_cache(maxsize=1)
def _categories():
    return frozenset(cat for _, cat, *_ in _records())


@lru_cache(maxsize=1)
def _index():
    """Every college in the data: display name, labels, acronyms and name words."""
    from app.features.reports.priority_report import split_campus

    groups = {}
    for _, _, label, _, _ in _records():
        name = split_campus(label)[0]
        groups.setdefault(_norm(name), {"name": name, "labels": set()})["labels"].add(label)

    colleges, acronyms, words = [], {}, {}
    for entry in groups.values():
        college = College(entry["name"], frozenset(entry["labels"]))
        colleges.append(college)
        tokens = [t for t in re.findall(r"[A-Za-z]+", college.name)
                  if t.lower() not in {"of", "and", "the", "for", "in", "at"}]
        for drop_title in (False, True):
            parts = [t for t in tokens if not (drop_title and t.lower() in {"dr", "sir", "sri", "shri", "smt"})]
            acronym = "".join(t[0] for t in parts).lower()
            if len(acronym) >= 3:
                acronyms.setdefault(acronym, set()).add(college)
        for token in tokens:
            if len(token) >= 5 and token.lower() not in GENERIC:
                words.setdefault(token.lower(), set()).add(college)
    return colleges, acronyms, words


@lru_cache(maxsize=None)
def _curated(key):
    label_re = re.compile(COLLEGES[key][1], re.I)
    labels = frozenset(l for c in _index()[0] for l in c.labels if label_re.search(l))
    return College(key, labels) if labels else None


# ---------- understanding the question ----------

def _is_branch_word(word):
    return any(re.fullmatch(spec[0], word) for spec in BRANCHES.values())


def has_college_intent(text):
    return bool(COLLEGE_INTENT.search(text.lower()))


def find_colleges(text, ambiguous=None, intent=None):
    """[(position, College)] for colleges named in the text, in order of mention.

    Names matching several colleges ("dayanand sagar") are added to `ambiguous`.
    Short names that are also ordinary words (bit, sit, git...) only count when the
    conversation is about admissions (`intent`), so "explain git" stays a coding question.
    """
    lowered = text.lower()
    found, taken = [], []
    if intent is None:
        intent = has_college_intent(text)

    def add(pos, end, college):
        if college and college.labels and all(college.labels != c.labels for _, c in found):
            found.append((pos, college))
            taken.append((pos, end))

    for key, (pattern, _) in COLLEGES.items():
        m = re.search(pattern, lowered)
        if not m:
            continue
        if m.group(0).strip() in WORD_LIKE and not (
                has_college_intent(text) or (intent and re.search(POINTER, lowered[:m.start()]))):
            continue
        add(m.start(), m.end(), _curated(key))

    colleges, acronyms, words = _index()
    tokens = [(m.start(), m.end(), m.group()) for m in re.finditer(r"[a-z][a-z.&']*", lowered)]
    for i, (start, end, raw) in enumerate(tokens):
        if any(a <= start < b for a, b in taken):
            continue
        token = _norm(raw)
        if token in STOP or len(token) < 3 or _is_branch_word(raw):
            continue
        speaks_of_college = has_college_intent(text) or (intent and re.search(POINTER, lowered[:start]))
        if len(token) <= 4 and not speaks_of_college:
            continue   # short words like "git", "bit", "set" are only names in an admission context
        matches = acronyms.get(token, set()) if len(token) <= 6 else set()
        if not matches and len(token) >= 5:
            # name / address words, also joined with the next word ("raja reddy")
            nxt = _norm(tokens[i + 1][2]) if i + 1 < len(tokens) else ""
            for probe in ((token + nxt) if nxt and nxt not in STOP else "", token):
                if len(probe) < 6:
                    continue
                by_name = {c for c in colleges if probe in _norm(c.name)}
                by_address = {c for c in colleges if any(probe in _norm(l) for l in c.labels)}
                matches = by_name or (by_address if len(by_address) <= 2 else set())
                if matches:
                    break
            if not matches:
                close = difflib.get_close_matches(token, list(words), n=1, cutoff=0.85)
                matches = words.get(close[0], set()) if close else set()
                if len(matches) > 2 and nxt:
                    close_next = difflib.get_close_matches(nxt, list(words), n=1, cutoff=0.85)
                    if close_next:
                        matches = (matches & words.get(close_next[0], set())) or matches
        if 2 < len(matches) <= 6 and ambiguous is not None:
            ambiguous.extend(sorted(matches, key=lambda c: c.name))
        if 1 <= len(matches) <= 2:
            for college in sorted(matches, key=lambda c: c.name):
                add(start, end, college)
    return sorted(found, key=lambda item: item[0])


def find_branches(text):
    lowered = text.lower()
    hits = [(m.start(), name) for name, spec in BRANCHES.items() if (m := re.search(spec[0], lowered))]
    return [name for _, name in sorted(hits)]


def find_rank(text):
    lowered = text.lower().replace(",", "")
    for pattern in (r"rank\D{0,12}?(\d{1,6}(?:\.\d+)?)\s*(k)?\b",
                    r"(\d{1,6}(?:\.\d+)?)\s*(k)?\s*(?:th|st|nd|rd)?\s*(?:kcet\s*|comedk\s*)?rank",
                    r"\b(?:got|scored|have)\s+(\d{1,6}(?:\.\d+)?)\s*(k)?\b"):
        m = re.search(pattern, lowered)
        if m:
            value = float(m.group(1)) * (1000 if m.group(2) else 1)
            if 1 <= value <= 300000 and not (2015 <= value <= 2030 and not m.group(2)):
                return int(value)
    return None


def find_category(text):
    for token in re.findall(r"\b([0-9]?[a-z]{1,3})\b", text.lower()):
        code = token.upper()
        if code in ("SC", "ST"):
            code += "G"
        if code in _categories() and code not in {"KKR"}:
            return code
    if re.search(r"\bgeneral merit\b|\bgeneral category\b", text.lower()):
        return "GM"
    return None


def find_exam(text):
    lowered = text.lower()
    if "comedk" in lowered:
        return "COMEDK"
    if re.search(r"\bkcet\b|\bcet\b|\bkea\b", lowered):
        return "KCET"
    return None


def name_candidates(text):
    """Words left after removing everyday words, branches, ranks and categories: likely a college name."""
    words = []
    for raw in re.findall(r"[a-z][a-z.&']*", text.lower()):
        token = _norm(raw)
        if len(token) < 3 or token in STOP or _is_branch_word(raw) or token.upper() in _categories():
            continue
        if token in {"rank", "ranks", "th", "st", "nd", "rd", "k", "about", "what", "there"}:
            continue
        words.append(raw.strip(".'"))
    return words


def unknown_target(text):
    """Name after 'get into / join / about ...' that may be a college we didn't recognise."""
    m = re.search(r"\b(?:into|join|joining|at|about|for|in)\s+([a-z][a-z.&' ]{1,40})", text.lower())
    if not m:
        return ""
    words = re.findall(r"[a-z][a-z.&']*", m.group(1))[:3]
    words = [w for w in words if _norm(w) not in STOP and not _is_branch_word(w)]
    return " ".join(words[:2])


# ---------- building the answer data ----------

def _branch_rows(college, exam, category):
    best = {}
    for ex, cat, label, branch, rank in _records():
        if ex == exam and cat == category and label in college.labels:
            if branch not in best or rank < best[branch]:
                best[branch] = rank
    return best


def branch_short(canonical):
    for name, spec in BRANCHES.items():
        if re.fullmatch(spec[1], canonical):
            return _short(name)
    from app.features.reports.priority_report import title_case
    text = re.sub(r"^COMPUTER SCIENCE AND ENGINEERING\s*\(", "CSE (", canonical)
    text = re.sub(r"^ELECTRONICS AND COMMUNICATION ENGINEERING\s*\(", "ECE (", text)
    text = re.sub(r"\s+ENGINEERING$", "", text).strip()
    return title_case(text)


def verdict(rank, cutoff):
    margin = (cutoff - rank) / max(rank, 1)
    if margin >= 0.05:
        return "Good chance"
    if margin >= -0.10:
        return "Borderline"
    return "Unlikely"


def _pairs(question, found):
    """'RVCE EC vs MSRIT CSE' -> {RVCE: ECE, MSRIT: CSE} when every college is followed by its own branch."""
    t = question.lower()
    branches = sorted((m.start(), name) for name, spec in BRANCHES.items() if (m := re.search(spec[0], t)))
    if len(found) < 2 or len(branches) != len(found):
        return {}
    out = {}
    for i, (pos, college) in enumerate(found):
        end = found[i + 1][0] if i + 1 < len(found) else len(t)
        inside = [name for bpos, name in branches if pos < bpos < end]
        if len(inside) != 1:
            return {}
        out[college.name] = inside[0]
    return out


def _latest(prior, finder):
    for message in reversed(prior):
        value = finder(message)
        if value:
            return value
    return None


def analyse(question: str, prior: list[str] | None = None) -> Context:
    prior = [p for p in (prior or []) if p]
    ctx = Context()

    ctx.rank = find_rank(question) or _latest(prior, find_rank)
    ctx.follow_up = bool(prior) and find_rank(question) is None
    exam = find_exam(question) or _latest(prior, find_exam)
    ctx.exam_stated, ctx.exam = exam is not None, exam or "KCET"
    category = find_category(question) or _latest(prior, find_category)
    ctx.category_stated, ctx.category = category is not None, category or "GM"

    years = [int(y) for y in re.findall(r"\b(20[12]\d)\b", " ".join(prior + [question]))]
    ctx.other_year = next((y for y in years if y != DATA_YEAR), None)

    in_admission_chat = has_college_intent(question) or any(has_college_intent(p) for p in prior[-3:])
    ambiguous = []
    found = find_colleges(question, ambiguous, intent=in_admission_chat)
    branches = find_branches(question)
    if not found and ambiguous and (has_college_intent(question) or in_admission_chat):
        ctx.mode = "ambiguous"
        ctx.options = list(dict.fromkeys(c.name for c in ambiguous))[:6]
        return ctx
    if not found:
        names = name_candidates(question)
        asks_for_seat = bool(ADMISSION_ASK.search(question.lower()))
        if names and asks_for_seat:
            # "can i get dbit": a college we don't know - never answer with the previous one
            ctx.mode, ctx.unknown = "unknown", " ".join(names[:3])
            return ctx
        # "what about ECE there?" / "and civil?" / "can i get there?": same college, new branch or ask.
        # Opinions ("is it good for placements?") go to the model, which sees the conversation.
        if not names and (branches or asks_for_seat):
            # "what about ECE there?": reuse the most recently discussed colleges
            for message in reversed(prior):
                found = find_colleges(message, intent=True)
                if found:
                    branches = branches or find_branches(message)
                    break
    if not found:
        return ctx
    colleges = [college for _, college in found][:3]
    ctx.colleges = colleges

    comparing = len(colleges) >= 2 and re.search(
        r"\bbetter\b|\bvs\.?\b|\bversus\b|compare|\bor\b|difference", question.lower())
    if ctx.rank is not None and not comparing:
        ctx.mode = "eligibility"
        wanted = [BRANCHES[b][1] for b in branches]
        for college in colleges:
            entry = {"college": college.name, "exam": ctx.exam, "category": ctx.category, "branches": []}
            for exam_name in ([ctx.exam] if ctx.exam_stated else ["KCET", "COMEDK"]):
                cat = ctx.category if exam_name == "KCET" else "GM"
                rows = _branch_rows(college, exam_name, cat)
                if not rows and cat != "GM":
                    cat = "GM"
                    rows = _branch_rows(college, exam_name, cat)
                    ctx.category_fallback = bool(rows)
                if rows:
                    items = sorted(rows.items(), key=lambda kv: kv[1])
                    if wanted:
                        items = [kv for kv in items if any(re.fullmatch(w, kv[0]) for w in wanted)] or items
                    merged = {}
                    for canon, cutoff in items:           # one line per visible branch name
                        merged.setdefault(branch_short(canon), cutoff)
                    entry = {"college": college.name, "exam": exam_name, "category": cat,
                             "branches": [{"branch": b, "cutoff": r, "verdict": verdict(ctx.rank, r)}
                                          for b, r in merged.items()]}
                    break
            ctx.rows.append(entry)
        return ctx

    ctx.mode = "compare"
    pairs = _pairs(question, found)
    chosen = branches or list(DEFAULT_BRANCHES)
    for college in colleges:
        for branch in ([pairs[college.name]] if college.name in pairs else chosen[:4]):
            branch_re = re.compile(rf"^(?:{BRANCHES[branch][1]})$")
            best = {}
            for ex, cat, label, canon, rank_value in _records():
                if cat == "GM" and label in college.labels and branch_re.search(canon):
                    if ex not in best or rank_value < best[ex]:
                        best[ex] = rank_value
            ctx.rows.append({"college": college.name, "branch": branch,
                             "kcet": best.get("KCET"), "comedk": best.get("COMEDK")})
    return ctx


def warm_up():
    """Load the data and build the college index ahead of the first question."""
    try:
        _index()
        for key in COLLEGES:
            _curated(key)
    except Exception:
        pass


def college_rows(question: str, history: str = "") -> list[dict]:
    """Comparison rows (kept for callers that only need the table)."""
    ctx = analyse(question, [history] if history else [])
    return ctx.rows if ctx.mode == "compare" else []


# ---------- formatting ----------

def _fmt_rank(value):
    try:
        return f"{float(value):,.0f}"
    except (TypeError, ValueError):
        return str(value)


def _short(branch):
    m = re.search(r"\(([^)]+)\)", branch)
    return m.group(1) if m else branch


def display_block(rows, verdict: bool = True) -> str:
    """Comparison table shown to the student instantly, before any model text."""
    lines = [f"**{DATA_YEAR} closing ranks · Round 1 · General Merit**"]
    for r in rows:
        parts = [f"{exam} {_fmt_rank(r[key])}" for exam, key in (("KCET", "kcet"), ("COMEDK", "comedk")) if r[key]]
        lines.append(f"- {r['college']} {_short(r['branch'])}: " + (" · ".join(parts) if parts else "no record"))
    for exam, key in (("KCET", "kcet"), ("COMEDK", "comedk")) if verdict else ():
        ranked = sorted((r for r in rows if r[key]), key=lambda r: r[key])
        if len(ranked) >= 2:
            top = ranked[0]
            lines.append(f"\nMost competitive in {exam} {DATA_YEAR}: **{top['college']} {_short(top['branch'])}** "
                         "(lowest closing rank = most in-demand seat).")
            break
    return "\n".join(lines)


def eligibility_block(ctx: Context) -> str:
    """Branch-by-branch verdict for the visitor's rank."""
    out = []
    for entry in ctx.rows:
        if not entry["branches"]:
            out.append(f"I couldn't find {DATA_YEAR} Round 1 cutoffs for **{entry['college']}** "
                       f"in {entry['exam']} {entry['category']}.\n")
            continue
        out.append(f"**{entry['college']} · {entry['exam']} {DATA_YEAR} Round 1 · {entry['category']}** "
                   f"vs your rank **{ctx.rank:,}**")
        ranked = entry["branches"]
        fits = [b for b in ranked if b["verdict"] != "Unlikely"]
        misses = [b for b in ranked if b["verdict"] == "Unlikely"]
        shown = (misses[-3:] + fits[:6]) if len(ranked) > 9 else ranked
        hidden = [b for b in misses if b not in shown]
        if hidden:
            out.append("- Out of reach: " + ", ".join(
                f"{b['branch']} ({_fmt_rank(b['cutoff'])})" for b in hidden[:5]) + ("…" if len(hidden) > 5 else ""))
        for b in sorted(shown, key=lambda b: b["cutoff"]):
            out.append(f"- {b['branch']}: closed at {_fmt_rank(b['cutoff'])} — **{b['verdict']}**")
        if fits:
            good = [b["branch"] for b in fits if b["verdict"] == "Good chance"]
            border = [b["branch"] for b in fits if b["verdict"] == "Borderline"]
            summary = (["good chance for " + ", ".join(good[:5])] if good else []) + \
                      (["borderline for " + ", ".join(border[:4])] if border else [])
            out.append(f"\n**Yes, possible at {entry['college']}:** {'; '.join(summary)}.\n")
        else:
            closest = max(ranked, key=lambda b: b["cutoff"])
            out.append(f"\n**Unlikely at {entry['college']} in Round 1:** every branch closed before "
                       f"{ctx.rank:,} (the last to close was {closest['branch']} at "
                       f"{_fmt_rank(closest['cutoff'])}).\n")
    return "\n".join(out).strip()


def eligibility_notes(ctx: Context) -> str:
    notes = []
    if ctx.category_fallback:
        notes.append(f"No {ctx.category} cutoffs were published for some of these, so General Merit is shown.")
    elif not ctx.category_stated and not ctx.follow_up and any(r["exam"] == "KCET" for r in ctx.rows):
        notes.append("These are **General Merit** cutoffs. Tell me your category (e.g. 2AG, 3BG, SCG) "
                     "for exact numbers. Reserved categories often close later.")
    if ctx.other_year and not ctx.follow_up:
        notes.append(f"Cutoffs are from {DATA_YEAR} counselling. Compare them with your rank for the year "
                     f"you're applying in ({ctx.other_year} was mentioned).")
    if ctx.follow_up:
        notes.append(f"Using your rank {ctx.rank:,} ({ctx.category}) from earlier. Send a new rank or "
                     "category any time to change it.")
    else:
        notes.append("Later rounds usually go further down the ranks, so a borderline branch can open up in "
                     "Round 2 or 3. Use **College Intelligence** for your full list.")
    return "\n".join(f"- {n}" for n in notes)


def unknown_answer(ctx: Context) -> str:
    rank = f" for rank {ctx.rank:,}" if ctx.rank else ""
    return (f"I couldn't find **{ctx.unknown}** in the {DATA_YEAR} KCET/COMEDK cutoff records{rank}. "
            "Try the college's full name or its short form (for example *R.R. Institute of Technology* "
            "or *RRIT*), or use **College Intelligence** to see every college that fits your rank.")


def ambiguous_answer(ctx: Context) -> str:
    options = "\n".join(f"- {name}" for name in ctx.options)
    return f"That name matches more than one college. Which one do you mean?\n{options}"


def compare_rank_note(ctx: Context) -> str:
    """'With your KCET rank 46,000 ...' line for comparisons when the rank is known."""
    if not ctx.rank:
        return ""
    key = "comedk" if ctx.exam == "COMEDK" else "kcet"
    parts = [f"{r['college']} {_short(r['branch'])}: **{verdict(ctx.rank, r[key])}**"
             for r in ctx.rows if r.get(key)]
    if not parts:
        return ""
    return f"With your {ctx.exam} rank **{ctx.rank:,}** (General Merit, Round 1): " + "; ".join(parts) + "."


def college_context(question: str, history: str = "") -> str:
    rows = college_rows(question, history)
    return display_block(rows) if rows else ""
