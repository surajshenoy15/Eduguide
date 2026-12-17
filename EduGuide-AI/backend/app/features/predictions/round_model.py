"""Round-aware cutoff forecasts that learn from their own past mistakes.

Why: closing ranks change differently in every round. Round 1 is fairly stable from year to year; later
rounds drift later as students leave for other seats, and Round 3 can jump (KCET 2026: General Merit
cutoffs closed 40-97% later than Round 2 suggested). So the model:

1. Links a programme across years by college code and standard branch name. Official lists spell
   branches differently every year ("Computers", "COMPUTER SCIENCE AND ENGINEERING"), and exact names
   linked as few as 40 of 1,578 KCET programmes between 2024 and 2025.
2. Before a season: blends the programme's recent results for the same round (recent years count more)
   with its Round 1 result moved forward by a learnt round factor (its own history, shrunk toward
   programmes of similar rank).
3. During a season, once an earlier round of that year is published: moves that round forward by the
   learnt round-to-round factor. Back-tests show this halves the error.
4. Replays itself on past seasons, measures how far off it was, corrects its typical bias and gives a
   range that held about 80% of the time. The calibration is rebuilt whenever cutoff data changes, so
   each new season's surprises widen or narrow future ranges.

Estimates are planning aids, never admission probabilities.
"""
import hashlib
import json
import logging
import math
import threading
from collections import defaultdict
from statistics import median

from sqlalchemy import select

from .branch_normalization import canonical_branch

log = logging.getLogger("namma.forecast")

VERSION = "round-aware-v2"
RECENCY = 0.6            # a year counts 0.6x as much as the year after it
SHRINK = 2.0             # pseudo-years pulling a programme's own round factor toward similar programmes
EDGES = (3000, 10000, 25000, 50000, 90000, 150000)
BACKTEST_YEARS = 3
# Until the first calibration has run: offsets and 80% ranges measured on 2024-2026 back-tests.
DEFAULTS = {
    "KCET": {"pre": {1: (0.07, -0.27, 0.35), 2: (0.17, -0.31, 0.35), 3: (0.16, -0.38, 0.52)},
             "in": {2: (0.11, -0.22, 0.28), 3: (-0.01, -0.17, 0.47)}},
    "COMEDK": {"pre": {1: (0.11, -0.39, 0.42), 2: (0.17, -0.36, 0.40), 3: (0.09, -0.48, 0.58), 4: (0.09, -0.48, 0.58)},
               "in": {2: (0.09, -0.36, 0.34), 3: (0.35, -0.35, 0.51), 4: (0.35, -0.35, 0.51)}},
}


def band(rank):
    return next((i for i, edge in enumerate(EDGES) if rank < edge), len(EDGES))


def link_key(key):
    """(college code, standard branch name) from an identity tuple (code, college, branch, branch code)."""
    return (key[0], canonical_branch(key[2]))


def wmedian(pairs):
    pairs = sorted(pairs)
    total, acc = sum(w for _, w in pairs), 0.0
    for value, weight in pairs:
        acc += weight
        if acc >= total / 2:
            return value


def index_periods(resolved):
    """{(year, round): {link: rank}}. A link two programmes share in one list is left out, never guessed."""
    out = {}
    for period, item in resolved.items():
        ranks, clash = {}, set()
        for key, rank in item["records"].items():
            link = link_key(key)
            if link in ranks:
                clash.add(link)
            ranks[link] = float(rank)
        out[period] = {k: v for k, v in ranks.items() if k not in clash}
    return out


def history(periods, link):
    return {period: ranks[link] for period, ranks in periods.items() if link in ranks}


# ---------- pooled round factors ----------

def pooled_factors(histories, before_year, rounds):
    """{(round, base round): {band: log ratio}} from years before `before_year`, recent years weighted most."""
    raw = defaultdict(lambda: defaultdict(list))
    for h in histories:
        for (year, rnd), rank in h.items():
            if year >= before_year:
                continue
            for base in {1, rnd - 1}:
                if 1 <= base < rnd and (year, base) in h:
                    b = h[(year, base)]
                    raw[(rnd, base)][band(b)].append((math.log(rank) - math.log(b), RECENCY ** (before_year - 1 - year)))
    out = {}
    for pair, bands in raw.items():
        everything = [x for v in bands.values() for x in v]
        overall = wmedian(everything) if len(everything) >= 20 else None
        out[pair] = {b: (wmedian(v) if len(v) >= 20 else overall) for b, v in bands.items()}
        out[pair]["all"] = overall
    return out


def _factor(h, target_year, rnd, base, pooled):
    table = pooled.get((rnd, base)) or {}
    anchor = h.get((target_year, base)) if base == rnd - 1 and (target_year, base) in h else None
    if anchor is None:
        years = sorted(y for (y, r) in h if r == base and y < target_year)
        if not years:
            return None
        anchor = h[(years[-1], base)]
    prior = table.get(band(anchor), table.get("all"))
    if prior is None:
        return None
    own = [math.log(h[(y, rnd)]) - math.log(h[(y, base)])
           for y in range(target_year - 4, target_year) if (y, rnd) in h and (y, base) in h]
    return (sum(own) + SHRINK * prior) / (len(own) + SHRINK)


def raw_forecast(h, target_year, rnd, pooled):
    """(log estimate, mode) before bias correction, or None without usable history."""
    if rnd > 1 and (target_year, rnd - 1) in h:
        factor = _factor(h, target_year, rnd, rnd - 1, pooled)
        if factor is not None:
            return math.log(h[(target_year, rnd - 1)]) + factor, "in"
    past = {(y, r): v for (y, r), v in h.items() if y < target_year}
    votes = [(math.log(v), RECENCY ** (target_year - 1 - y)) for (y, r), v in past.items() if r == rnd]
    if rnd > 1:
        firsts = sorted(y for (y, r) in past if r == 1)
        factor = _factor(past, target_year, rnd, 1, pooled)
        if firsts and factor is not None:
            y = firsts[-1]
            votes.append((math.log(past[(y, 1)]) + factor, 0.8 * RECENCY ** (target_year - 1 - y)))
    if not votes:
        return None
    return wmedian(votes), "pre"


# ---------- calibration: replay past seasons ----------

def _quantile(values, p):
    values = sorted(values)
    return values[min(len(values) - 1, int(p * len(values)))]


def calibrate(histories, exam):
    """Learn bias and 80% ranges by forecasting each recent season from the seasons before it."""
    rounds = range(1, 5 if exam == "COMEDK" else 4)
    years = sorted({y for h in histories for (y, _) in h})
    errors = defaultdict(list)
    scores = []
    for target in years[-BACKTEST_YEARS:]:
        pooled = pooled_factors(histories, target, rounds)
        for h in histories:
            for rnd in rounds:
                if (target, rnd) not in h:
                    continue
                seen = {p: v for p, v in h.items() if p[0] < target or (p[0] == target and p[1] < rnd)}
                got = raw_forecast(seen, target, rnd, pooled)
                if got:
                    errors[(got[1], rnd)].append(math.log(h[(target, rnd)]) - got[0])
    table = {"pre": {}, "in": {}}
    for (mode, rnd), errs in errors.items():
        if len(errs) < 30:
            continue
        offset = median(errs)
        centred = [e - offset for e in errs]
        table[mode][rnd] = (offset, _quantile(centred, 0.10), _quantile(centred, 0.90))
        scores.append({"mode": mode, "round": rnd, "checked": len(errs),
                       "typical_error_percent": round(100 * (math.exp(median(abs(e - offset) for e in errs)) - 1)),
                       "before_correction_percent": round(100 * (math.exp(median(abs(e) for e in errs)) - 1))})
    return {"version": VERSION, "exam": exam, "years": years, "backtest_years": years[-BACKTEST_YEARS:],
            "table": {m: {str(r): list(v) for r, v in t.items()} for m, t in table.items()},
            "factors": _serialise(pooled_factors(histories, (years[-1] + 1) if years else 0, rounds)),
            "scores": sorted(scores, key=lambda s: (s["mode"], s["round"]))}


def _serialise(pooled):
    return {f"{r}-{b}": {str(k): v for k, v in table.items()} for (r, b), table in pooled.items()}


def _deserialise(stored):
    out = {}
    for pair, table in (stored or {}).items():
        r, b = map(int, pair.split("-"))
        out[(r, b)] = {(k if k == "all" else int(k)): v for k, v in table.items()}
    return out


def forecast(h, target_year, rnd, exam, model):
    """Corrected estimate with an 80% range, or None. `model` comes from current_model()."""
    got = raw_forecast(h, target_year, rnd, model["factors"])
    if got is None:
        return None
    value, mode = got
    stored = (model.get("table") or {}).get(mode, {}).get(str(rnd))
    offset, low, high = stored or DEFAULTS[exam][mode].get(rnd) or DEFAULTS[exam][mode][max(DEFAULTS[exam][mode])]
    centre = value + offset
    clamp = lambda v: max(1.0, min(5000000.0, math.exp(v)))
    return {"estimate": round(clamp(centre)), "low": round(clamp(centre + low)), "high": round(clamp(centre + high)),
            "mode": mode, "years": sorted({y for (y, r) in h if r == rnd and y < target_year})}


# ---------- storage: one calibration per exam and quota, rebuilt when data changes ----------

_LOCK = threading.Lock()
_BUILDING: set = set()
_MEMORY: dict = {}


def _fingerprint(db, exam, quota):
    from app.core.models import CandidateAdmissionSource as S
    rows = db.execute(select(S.slot, S.csv_sha256, S.document_stage).where(S.exam == exam, S.quota == quota)
                      .order_by(S.slot)).all()
    return hashlib.sha256(json.dumps([list(r) for r in rows] + [VERSION]).encode()).hexdigest()


def current_model(db, exam, quota):
    """The stored calibration; rebuilt in the background when the cutoff data has changed."""
    from app.core.models import AppSetting
    key = f"forecast_{exam}_{quota}".lower()
    fingerprint = _fingerprint(db, exam, quota)
    cached = _MEMORY.get(key)
    if cached and cached.get("fingerprint") == fingerprint:
        return cached
    row = db.get(AppSetting, key)
    stored = row.value if row else None
    if stored and stored.get("fingerprint") == fingerprint:
        model = {**stored, "factors": _deserialise(stored["factors"])}
        _MEMORY[key] = model
        return model
    start_training(exam, quota)
    if stored:      # last season's lessons are better than none while the new ones are learnt
        return {**stored, "factors": _deserialise(stored["factors"]), "stale": True}
    return {"factors": {}, "table": {}, "stale": True}


def start_training(exam, quota):
    with _LOCK:
        if (exam, quota) in _BUILDING:
            return
        _BUILDING.add((exam, quota))
    threading.Thread(target=_train, args=(exam, quota), daemon=True, name=f"train-{exam}-{quota}").start()


def training_now():
    return sorted(f"{e} {q}" for e, q in _BUILDING)


def all_histories(db, exam, quota):
    """Every programme's history in every category, linked across years."""
    from app.core.models import CandidateAdmissionRecord as R, CandidateAdmissionSource as S
    sources = {s.slot: (s.year, s.round_no) for s in db.scalars(select(S).where(S.exam == exam, S.quota == quota))
               if not _excluded(s.document_stage)}
    per = defaultdict(lambda: defaultdict(dict))
    clash = set()
    for slot, category, rank, payload in db.execute(select(R.slot, R.category, R.closing_rank, R.payload)
                                                    .where(R.slot.in_(list(sources)))).yield_per(5000):
        info = payload.get("identity") or {}
        link = (str(info.get("college_code") or "").upper(), canonical_branch(info.get("branch")))
        period = sources[slot]
        bucket = per[(category, link)]
        if period in bucket:
            clash.add((category, link, period))
        bucket[period] = float(rank)
    for category, link, period in clash:
        per[(category, link)].pop(period, None)
    return [h for h in per.values() if h]


def _excluded(stage):
    stage = str(stage or "").upper()
    return "MOCK" in stage or stage.startswith("REPLACED")


def _train(exam, quota):
    from app.core.database import SessionLocal
    from app.core.models import AppSetting
    from app.core.activity import log_event
    try:
        with SessionLocal() as db:
            fingerprint = _fingerprint(db, exam, quota)
            model = calibrate(all_histories(db, exam, quota), exam)
            model.update(fingerprint=fingerprint, quota=quota)
            key = f"forecast_{exam}_{quota}".lower()
            row = db.get(AppSetting, key) or AppSetting(key=key, value={})
            row.value = model
            db.merge(row)
            db.commit()
            _MEMORY[key] = {**model, "factors": _deserialise(model["factors"])}
            log_event("system", "forecast_trained", f"Prediction model updated for {exam} {quota.lower()}",
                      details={"scores": model["scores"], "years": model["years"]})
    except Exception as exc:
        log.exception("forecast training failed")
        try:
            from app.core.activity import log_event
            log_event("system", "forecast_training_failed", f"Prediction model update failed for {exam}", level="error",
                      details={"error": type(exc).__name__})
        except Exception:
            pass
    finally:
        with _LOCK:
            _BUILDING.discard((exam, quota))
