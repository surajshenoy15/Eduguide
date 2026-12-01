import sys
import json
import hashlib

from pathlib import Path

parent, previous, destination = map(
    Path, sys.argv[1:4]
)

summary = json.loads(
    (previous / "summary.json").read_text(
        encoding="utf-8-sig"
    )
)

assert summary["version"] == "admission-ml-v56"
assert summary["records_reconciled"] == 261778
assert summary["production_approved"] is False

source = parent.read_text(
    encoding="utf-8-sig"
)

source_hash = hashlib.sha256(
    parent.read_bytes()
).hexdigest()

# Reuse the verified inventory, feature engineering
# and chronological fold construction.

anchor = "    # 8. Exact-scope adaptive model selection"

assert source.count(anchor) == 1

source = source.split(anchor, 1)[0]

prelude = r'''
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

'''

loop = 'for mode in ("strict", "candidate"):'

assert source.count(loop) == 1

source = source.replace(
    loop,
    prelude + "\n" + loop,
    1
)

source += r'''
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
'''

compile(
    source,
    str(destination),
    "exec"
)

assert not destination.exists()

destination.write_text(
    source,
    encoding="utf-8"
)

print("PARENT_SCRIPT_SHA256:", source_hash)
print("CALIBRATION_ENGINE_CREATED: PASS")
