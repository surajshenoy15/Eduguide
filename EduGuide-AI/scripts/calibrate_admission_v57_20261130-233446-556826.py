import os

os.environ.setdefault("OMP_NUM_THREADS", "2")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")

import sys
import json
import gzip
import hashlib
import runpy
import unicodedata

from pathlib import Path
from collections import Counter, defaultdict
from decimal import Decimal

import numpy as np
import sklearn
import joblib

from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.ensemble import HistGradientBoostingRegressor

root, out = map(Path, sys.argv[1:3])

out.mkdir(parents=True, exist_ok=True)

v = root / "data/verification"

identity = (
    v / "production-identity-v1-20261127-211043-356694"
)

manifest = (
    v / "production-source-preparation-v1-20261127-210704-008780"
    / "source-review-manifest.json"
)

def load(path):
    return json.loads(
        path.read_text(encoding="utf-8-sig")
    )

def norm(value):
    return " ".join(
        unicodedata.normalize(
            "NFC", str(value or "")
        ).upper().split()
    )

# ==========================================
# 1. Verified inventory and branch catalogue
# ==========================================

with gzip.open(
    identity / "programme-registry.json.gz",
    "rt",
    encoding="utf-8"
) as stream:

    registry = json.load(stream)["programmes"]

P = {
    row["identity"]["internal_programme_id"]:
        row["identity"]
    for row in registry
}

assert len(P) == len(registry) == 12851

names = sorted({
    p["branch"] for p in P.values()
})

catalogue = load(
    root / "backend/app/features/predictions/branch_aliases_v1.json"
)

fingerprint = hashlib.sha256(
    json.dumps(
        names,
        ensure_ascii=False,
        separators=(",", ":")
    ).encode()
).hexdigest()

assert catalogue["inventory_sha256"] == fingerprint

aliases = catalogue["aliases"]

assert len(set(aliases.values())) == 138

slots = {
    row["slot"]: row
    for row in load(manifest)["datasets"]
}

assert len(slots) == 44

classify = runpy.run_path(
    str(
        root / "backend/app/features/career/branch_discovery.py"
    )
)["classify_branch"]

# ==========================================
# 2. Historical admission observations
# ==========================================

counts = Counter()
records = []

with gzip.open(
    identity / "candidate-programme-references.jsonl.gz",
    "rt",
    encoding="utf-8"
) as stream:

    for line in stream:

        r = json.loads(line)
        d = slots[r["slot"]]
        p = P[r["internal_programme_id"]]

        counts[r["slot"]] += 1

        assert (
            r["csv_sha256"],
            p["exam"],
            p["year"],
            r["round"],
            r["quota"]
        ) == (
            d["csv_sha256"],
            d["exam"],
            d["year"],
            d["round"],
            d["quota"]
        )

        if r["round"] not in (1, 2, 3):
            continue

        if r["scope"] == "NON_ENGINEERING_REVIEW":
            continue

        if any(
            value in d["document_stage"].upper()
            for value in ("MOCK", "PROVISIONAL")
        ):
            continue

        if not classify(p["branch"]):
            continue

        if not all(
            norm(p[k])
            for k in (
                "college_code", "college", "branch"
            )
        ):
            continue

        rank = Decimal(r["closing_rank"])

        assert rank.is_finite() and rank > 0

        # Floating-point values are used only for ML.
        # Original exact historical ranks remain unchanged.

        records.append((p, r, float(rank)))

assert sum(counts.values()) == 261778

assert all(
    counts[key] == row["expected_records"]
    for key, row in slots.items()
)

print(
    "RECORDS_RECONCILED:",
    sum(counts.values()),
    "ELIGIBLE:",
    len(records),
    flush=True
)

# ==========================================
# 3. Separate programme matching modes
# ==========================================

def key(p, mode):

    common = (
        p["exam"],
        norm(p["college_code"])
    )

    if mode == "strict":

        return common + (
            norm(p["college"]),
            norm(p["branch"]),
            norm(p["source_branch_code"])
        )

    branch = aliases.get(
        norm(p["branch"])
    )

    if not branch:
        return None

    # Candidate identities are experimental.
    # They are NOT approved programme equivalences.

    if p["exam"] == "KCET":

        return common + (branch,)

    return common + (
        norm(p["college"]),
        branch
    )

# ==========================================
# 4. Feature engineering
# ==========================================

def feature(history, target):

    years = np.array(
        sorted(history),
        dtype=float
    )

    ranks = np.array([
        history[int(year)]
        for year in years
    ])

    logs = np.log(ranks)
    latest = logs[-1]

    weights = np.arange(
        1, len(ranks) + 1
    )

    geo = np.average(
        logs,
        weights=weights
    )

    slope = np.polyfit(
        years - years[-1],
        logs,
        1
    )[0]

    features = [
        latest,
        np.median(logs) - latest,
        geo - latest,
        slope,
        np.std(logs),
        logs[-1] - logs[-2],
        len(years),
        target - years[-1],
        years[-1] - years[-2]
    ]

    baselines = [
        float(np.median(ranks)),
        float(ranks[-1]),
        float(np.exp(geo))
    ]

    return features, baselines

METHODS = [
    "median",
    "latest",
    "geometric",
    "ridge",
    "boosting"
]

# ==========================================
# 5. Accuracy measurement
# ==========================================

def metrics(actual, predicted):

    actual = np.asarray(actual)
    predicted = np.asarray(predicted)

    if not len(actual):
        return {"n": 0}

    errors = np.abs(
        predicted / actual - 1
    )

    return {
        "n": len(actual),

        "median_ape_pct": float(
            np.median(errors) * 100
        ),

        "mean_ape_pct": float(
            np.mean(errors) * 100
        ),

        "optimistic_pct": float(
            np.mean(predicted > actual) * 100
        )
    }

def arrays(rows):

    return (
        np.array([row[1] for row in rows]),
        np.array([row[2] for row in rows]),
        np.array([row[3] for row in rows])
    )

# ==========================================
# 6. Train statistical ML models
# ==========================================

def fit_models(rows):

    X, B, y = arrays(rows)

    # Learn the log-rank change relative
    # to the most recent historical rank.

    residual = np.log(y) - X[:, 0]

    return {

        "ridge": make_pipeline(
            StandardScaler(),
            Ridge(alpha=10)
        ).fit(X, residual),

        "boosting": HistGradientBoostingRegressor(
            max_iter=80,
            max_leaf_nodes=15,
            min_samples_leaf=20,
            l2_regularization=5,
            random_state=42
        ).fit(X, residual)
    }

def predict(rows, models):

    X, B, y = arrays(rows)

    predictions = {
        method: B[:, index]
        for index, method in enumerate(
            METHODS[:3]
        )
    }

    for method, model in models.items():

        predictions[method] = np.maximum(
            1,
            np.exp(
                np.clip(
                    X[:, 0] + model.predict(X),
                    0,
                    30
                )
            )
        )

    return y, predictions

# ==========================================
# 7. Chronological training and evaluation
# ==========================================

results = []
artifacts = {}

aggregate = defaultdict(
    lambda: [[], [], []]
)

coverage = Counter()
conflicts = Counter()


policies = []
inventory = Counter()
collected = defaultdict(list)

def evaluate(rows):

    if not rows:
        return {"evaluated": 0}

    y, baseline, central, lower, upper = np.asarray(rows).T

    return {
        "evaluated": len(y),

        "median_baseline": metrics(
            y, baseline
        ),

        "central": metrics(
            y, central
        ),

        "conservative": metrics(
            y, lower
        ),

        "interval_coverage_pct": float(
            100 * np.mean(
                (lower <= y) & (y <= upper)
            )
        ),

        "below_interval_pct": float(
            100 * np.mean(y < lower)
        ),

        "above_interval_pct": float(
            100 * np.mean(y > upper)
        ),

        "median_relative_width_pct": float(
            100 * np.median(
                (upper-lower) / central
            )
        )
    }


for mode in ("strict", "candidate"):

    folds = defaultdict(list)

    for target in (2024, 2025, 2026):

        ids = defaultdict(
            lambda: defaultdict(set)
        )

        for pid, p in P.items():

            k = key(p, mode)

            if k and p["year"] <= target:

                ids[k][p["year"]].add(pid)

        # Reject ambiguous programme identities.

        safe = {
            k
            for k, years in ids.items()
            if all(
                len(values) == 1
                for values in years.values()
            )
        }

        obs = defaultdict(
            lambda: defaultdict(set)
        )

        for p, r, rank in records:

            if p["year"] > target:
                continue

            scope = (
                p["exam"],
                r["round"],
                r["quota"],
                r["category"]
            )

            k = key(p, mode)

            if p["year"] == target:

                coverage[(
                    mode,
                    target,
                    scope[0],
                    scope[1],
                    scope[2]
                )] += 1

            if k in safe:

                obs[(scope, k)][p["year"]].add(
                    rank
                )

        for (scope, k), years in obs.items():

            if target not in years:
                continue

            if any(
                len(values) != 1
                for values in years.values()
            ):

                conflicts[(mode, target)] += 1
                continue

            history = {
                year: next(iter(values))
                for year, values in years.items()
                if year < target
            }

            # Require at least two comparable years.

            if len(history) < 2:
                continue

            X, B = feature(history, target)

            folds[(scope, target)].append((
                k[1],
                X,
                B,
                next(iter(years[target]))
            ))

        print(
            "FOLD:",
            mode,
            target,
            sum(
                len(rows)
                for (scope, year), rows in folds.items()
                if year == target
            ),
            flush=True
        )

    # ======================================

    # ==========================================
    # V5.7: Separate model selection
    # and uncertainty calibration
    # ==========================================

    for scope in sorted({
        scope for scope, year in folds
    }):

        train = folds[(scope, 2024)]
        validation = folds[(scope, 2025)]
        test = folds[(scope, 2026)]

        def selection_college(row):

            token = (
                "v57-fixed|"
                + scope[0]
                + "|"
                + row[0]
            ).encode()

            return int(
                hashlib.sha256(
                    token
                ).hexdigest()[:8],
                16
            ) % 10 < 6

        selection = [
            row for row in validation
            if selection_college(row)
        ]

        calibration = [
            row for row in validation
            if not selection_college(row)
        ]

        selection_colleges = {
            row[0] for row in selection
        }

        calibration_colleges = {
            row[0] for row in calibration
        }

        assert not (
            selection_colleges
            & calibration_colleges
        )

        group = (mode,) + scope[:3]

        inventory[group] += len(test)

        # Do not create policies from insufficient
        # or heavily concentrated observations.

        if (
            len(train) < 60

            or len({
                row[0] for row in train
            }) < 10

            or len(selection) < 30
            or len(selection_colleges) < 5

            or len(calibration) < 30
            or len(calibration_colleges) < 8
        ):

            continue

        # V5.6 found no eligible ML winners.
        # Compare statistical methods rather
        # than deploying unnecessary complexity.

        def predict_baseline(rows, method):

            return np.array([
                row[2][METHODS.index(method)]
                for row in rows
            ])

        def actual(rows):

            return np.array([
                row[3] for row in rows
            ])

        # ==========================================
        # 1. Select forecasting method
        # ==========================================

        y = actual(selection)

        scores = {
            method: metrics(
                y,
                predict_baseline(
                    selection, method
                )
            )
            for method in METHODS[:3]
        }

        selected = min(
            METHODS[:3],
            key=lambda method: (
                scores[method]["median_ape_pct"],
                scores[method]["mean_ape_pct"]
            )
        )

        # ==========================================
        # 2. Estimate empirical uncertainty
        # ==========================================

        ratios = np.sort(
            actual(calibration)
            / predict_baseline(
                calibration, selected
            )
        )

        n = len(ratios)

        lower_index = max(
            0,
            int(np.floor((n+1)*0.15))-1
        )

        upper_index = min(
            n-1,
            int(np.ceil((n+1)*0.85))-1
        )

        lower_factor = min(
            1.0,
            float(ratios[lower_index])
        )

        upper_factor = max(
            1.0,
            float(ratios[upper_index])
        )

        assert (
            0 < lower_factor
            <= 1
            <= upper_factor
        )

        assert np.isfinite([
            lower_factor,
            upper_factor
        ]).all()

        policy = {
            "mode": mode,

            "scope": list(scope),

            "method": selected,

            "selection_n": len(selection),

            "selection_colleges":
                len(selection_colleges),

            "calibration_n": n,

            "calibration_colleges":
                len(calibration_colleges),

            "lower_factor": lower_factor,

            "upper_factor": upper_factor,

            "selection_metrics": scores,

            "evaluation_2026": None,

            "production_approved": False,

            "interval_release_approved": False
        }

        # ==========================================
        # 3. Evaluate against later-year cutoffs
        # ==========================================

        if test:

            y = actual(test)

            central = predict_baseline(
                test, selected
            )

            lower = np.maximum(
                1,
                central * lower_factor
            )

            upper = np.maximum(
                lower,
                central * upper_factor
            )

            baseline = predict_baseline(
                test, "median"
            )

            observations = list(zip(
                y,
                baseline,
                central,
                lower,
                upper
            ))

            collected[group].extend(
                observations
            )

            policy["evaluation_2026"] = evaluate(
                observations
            )

        policies.append(policy)

# ==========================================
# 4. Aggregate results
# ==========================================

report = {
    "version": "admission-calibration-v57",

    "records_reconciled": sum(counts.values()),

    "selection_year": 2025,

    "calibration_year": 2025,

    "evaluation_year": 2026,

    "college_split":
        "sha256-v57-fixed-60-40",

    "nominal_empirical_central_mass": 0.70,

    "policies": len(policies),

    "method_counts": dict(
        Counter(
            policy["method"]
            for policy in policies
        )
    ),

    "category_fallback": False,

    "round_fallback": False,

    "source_finality_review_required": True,

    "identity_review_required": True,

    "production_approved": False,

    "interval_release_approved": False,

    "application_modified": False,

    "database_modified": False,

    "groups": []
}

groups = set(inventory)

groups.update(
    (mode, exam, round_no, quota)
    for mode, year, exam, round_no, quota
    in coverage
    if year == 2026
)

for group in sorted(groups):

    result = evaluate(
        collected[group]
    )

    eligible = coverage.get(
        (group[0], 2026, *group[1:]),
        0
    )

    row = {
        "scope": list(group),

        "eligible_2026": eligible,

        "history_available": inventory[group],

        **result
    }

    if result["evaluated"]:

        row["empirical_coverage_check"] = (
            "MET_TARGET"
            if result["interval_coverage_pct"] >= 70
            else "BELOW_TARGET"
        )

    else:

        row["empirical_coverage_check"] = (
            "INSUFFICIENT_EVALUATION"
        )

    report["groups"].append(row)

    print(
        "CALIBRATION_EVALUATION:",
        json.dumps(row),
        flush=True
    )

# ==========================================
# 5. Preserve all experimental policies
# ==========================================

(out / "summary.json").write_text(
    json.dumps(
        report,
        indent=2,
        allow_nan=False
    ),
    encoding="utf-8"
)

(out / "calibration-policies.json").write_text(
    json.dumps(
        policies,
        indent=2,
        allow_nan=False
    ),
    encoding="utf-8"
)

print("CALIBRATION_POLICIES:", len(policies))

print("COLLEGE_SPLIT_ISOLATION: PASS")
print("CATEGORY_FALLBACK: DISABLED")
print("ROUND_FALLBACK: DISABLED")
print("INTERVAL_RELEASE_APPROVED: NO")
print("PRODUCTION_APPROVED: NO")
print("DATABASE_MODIFIED: NO")
print("ADMISSION_CALIBRATION_V57: COMPLETE")
