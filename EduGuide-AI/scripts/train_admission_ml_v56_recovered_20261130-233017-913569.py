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
    # 8. Exact-scope adaptive model selection
    # ======================================

    for scope in sorted({
        scope for scope, target in folds
    }):

        train = folds[(scope, 2024)]
        validation = folds[(scope, 2025)]
        test = folds[(scope, 2026)]

        bucket = aggregate[
            (mode,) + scope[:3]
        ]

        if test:

            bucket[0].extend(
                row[3] for row in test
            )

        # Engineering thresholds chosen before
        # the 2026 evaluation.

        if (
            len(train) < 60
            or len(validation) < 30
            or len({row[0] for row in train}) < 10
            or len({row[0] for row in validation}) < 5
        ):
            continue

        models = fit_models(train)

        y, predictions = predict(
            validation, models
        )

        scores = {
            method: metrics(
                y, predictions[method]
            )
            for method in METHODS
        }

        def score(method):

            return (
                scores[method]["median_ape_pct"],
                scores[method]["mean_ape_pct"]
            )

        baseline = min(
            METHODS[:3],
            key=score
        )

        selected = baseline

        # Select ML only when it improves validation
        # median error by at least 2% relatively and
        # does not materially increase optimism.

        for method in sorted(
            METHODS[3:],
            key=score
        ):

            if (
                scores[method]["median_ape_pct"]
                < 0.98 * scores[baseline]["median_ape_pct"]

                and scores[method]["optimistic_pct"]
                <= scores[baseline]["optimistic_pct"] + 5
            ):

                selected = method
                break

        # Refit only after model selection.
        # 2026 outcomes are never used for fitting.

        final = (
            fit_models(train + validation)
            if selected in METHODS[3:]
            else {}
        )

        tag = "|".join(
            map(str, (mode,) + scope)
        )

        artifacts[tag] = {
            "method": selected,
            "model": final.get(selected),
            "training_through": 2025
        }

        evaluation = None

        if test:

            y, predictions = predict(
                test, final
            )

            evaluation = {
                "median": metrics(
                    y, predictions["median"]
                ),

                "selected": metrics(
                    y, predictions[selected]
                )
            }

            bucket[1].extend(
                zip(y, predictions["median"])
            )

            bucket[2].extend(
                zip(y, predictions[selected])
            )

        results.append({
            "mode": mode,
            "scope": list(scope),
            "train_n": len(train),
            "validation_n": len(validation),
            "selected": selected,
            "validation": scores,
            "evaluation_2026": evaluation
        })

    print(
        "MODEL_SELECTION_COMPLETE:",
        mode,
        flush=True
    )

# ==========================================
# 9. Aggregate same-observation comparisons
# ==========================================

summary = []

for k, eligible in sorted(coverage.items()):

    mode, year, *group = k

    if year != 2026:
        continue

    total, baseline, advanced = aggregate[
        (mode, *group)
    ]

    def pair_metrics(pairs):

        return metrics(
            [actual for actual, pred in pairs],
            [pred for actual, pred in pairs]
        )

    row = {
        "scope": [mode, *group],
        "eligible": eligible,
        "history_available": len(total),
        "evaluated": len(baseline),
        "median_baseline": pair_metrics(baseline),
        "selected_model": pair_metrics(advanced)
    }

    summary.append(row)

    print(
        "EVALUATION:",
        json.dumps(row),
        flush=True
    )

# ==========================================
# 10. Save reusable candidate model evidence
# ==========================================

report = {
    "version": "admission-ml-v56",

    "sklearn_version": sklearn.__version__,

    "records_reconciled": sum(counts.values()),

    "trained_scopes": len(artifacts),

    "model_counts": dict(
        Counter(
            row["method"]
            for row in artifacts.values()
        )
    ),

    "training_year": 2024,
    "selection_year": 2025,
    "retrospective_evaluation_year": 2026,

    "production_approved": False,
    "application_modified": False,

    "identity_review_required": True,
    "source_finality_review_required": True,

    "groups": summary,

    "conflicts": [
        {
            "mode": k[0],
            "year": k[1],
            "count": value
        }
        for k, value in sorted(conflicts.items())
    ]
}

(out / "summary.json").write_text(
    json.dumps(
        report, indent=2, allow_nan=False
    ),
    encoding="utf-8"
)

(out / "scope-evaluation.json").write_text(
    json.dumps(
        results, indent=2, allow_nan=False
    ),
    encoding="utf-8"
)

joblib.dump(
    {
        "version": "admission-ml-v56",
        "production_approved": False,
        "models": artifacts
    },
    out / "candidate-models.joblib",
    compress=3
)

print("MODEL_COUNTS:", report["model_counts"])
print("CATEGORY_FALLBACK: DISABLED")
print("ROUND_FALLBACK: DISABLED")
print("DATABASE_MODIFIED: NO")
print("PRODUCTION_APPROVED: NO")
print("ADMISSION_ML_V56: COMPLETE")
