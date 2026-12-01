import sys
import json
import hashlib
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

root = Path(sys.argv[1])
out = Path(sys.argv[2])
mode = sys.argv[3]
api = sys.argv[4]

manifest_path = out / "source-change-manifest.json"
backups = out / "backups"

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

if mode == "rollback":

    manifest = json.loads(
        manifest_path.read_text(encoding="utf-8")
    )

    for name, info in manifest.items():

        path = root / name
        actual = sha(path.read_bytes())

        if actual == info["before"]:
            continue

        assert actual == info["after"], name

        path.write_bytes(
            (backups / name).read_bytes()
        )

    print("SOURCE_ROLLBACK: PASS")
    sys.exit(0)

# Verify existing private real-data environment.

info = json.loads(
    subprocess.check_output(
        ["docker", "inspect", api],
        text=True,
        encoding="utf-8"
    )
)[0]

env = dict(
    value.split("=", 1)
    for value in info["Config"]["Env"]
    if "=" in value
)

for key, value in {
    "ENVIRONMENT": "staging",
    "ADMISSION_MODE": "real",
    "PAYMENT_MODE": "simulation",
    "EMAIL_MODE": "simulation",
    "ALLOW_SYNTHETIC_DATA": "false",
    "CASHFREE_CLIENT_ID": "",
    "CASHFREE_CLIENT_SECRET": "",
    "BREVO_API_KEY": ""
}.items():
    assert env.get(key) == value, key

db = urlsplit(env["DATABASE_URL"])

assert db.hostname == "eduguide-candidate-db"
assert db.username == "candidate_test"
assert db.path == "/candidate_admission_test"

bindings = info["HostConfig"]["PortBindings"]["8000/tcp"]

assert len(bindings) == 1
assert bindings[0]["HostIp"] == "127.0.0.1"

print("REAL_STAGING_SAFETY: PASS")

changes = {}

def read(name):
    return (root / name).read_text(
        encoding="utf-8-sig"
    ).replace("\r\n", "\n")

def replace(source, old, new):
    assert source.count(old) == 1, (
        "Unexpected source anchor", old[:150]
    )
    return source.replace(old, new)


# ==========================================
# 1. Enable exact historical SC categories
# ==========================================

name = "backend/app/features/predictions/automatic_scope.py"
source = read(name)

source = replace(
    source,
    """            "This is a historical KCET category. "
            "Select the applicable category shown in your "
            "current official admission documents. "
            "Historical SC categories are not automatically "
            "mapped to S1, S2, S3 or S4." """.rstrip(),
    """            "Historical cutoff comparison is available "
            "for this exact category. Current-cycle forecasts "
            "are unavailable until the applicable category "
            "is officially established. No S1-S4 substitution." """.rstrip()
)

source = replace(
    source,
    """    if category_notice(db, exam, category):
        return {}

    scopes = category_scopes(db, exam)""",
    """    historical_only = bool(
        category_notice(db, exam, category)
    )

    scopes = category_scopes(db, exam)

    if historical_only:

        matching_quotas = [
            quota
            for quota in ("GENERAL", "HK")
            if category in allowed_categories(
                exam, 2025, quota
            )
        ]

        if len(matching_quotas) != 1:
            raise ValueError("Unresolved historical quota")

        historical_quota = matching_quotas[0]

        latest = latest_candidate_year(
            db, exam, historical_quota
        )

        if latest is None:
            return {}

        scopes[category] = (
            latest, historical_quota
        )"""
)

# Ignore empty periods, especially 2026 periods
# that contain no records for the old SC category.

source = replace(
    source,
    """            if rnd == round_no
            and year <= latest_year""",
    """            if rnd == round_no
            and year <= latest_year
            and resolved[(year, rnd)]["records"]
            and category in allowed_categories(
                exam, year, quota
            )"""
)

source = replace(
    source,
    """            "programme_count": count""",
    """            "programme_count": count,
            "historical_only": historical_only"""
)

source = replace(
    source,
    """    if notice:
        raise ValueError(notice)

    options = branch_catalogue(""",
    """    options = branch_catalogue("""
)

source = replace(
    source,
    """            "admission_scope_policy":
                "STUDENT_SELECTED_EXACT_ROUND" """.rstrip(),
    """            "admission_scope_policy": (
                "HISTORICAL_CATEGORY_ONLY"
                if scope["historical_only"]
                else "STUDENT_SELECTED_EXACT_ROUND"
            )"""
)

changes[name] = source


# ==========================================
# 2. Preserve historical-only intelligence
# ==========================================

name = "backend/app/features/predictions/student_intelligence.py"
source = read(name)

source = replace(
    source,
    "    enriched.sort(key=student_order)",
    """    if (
            (prediction.result or {}).get(
                "admission_scope_policy"
            ) == "HISTORICAL_CATEGORY_ONLY"
        ):

            for row in enriched:

                row["experimental_estimate"] = None
                row["historical_baseline"] = None
                row["forecast_fit"] = None
                row["forecast_rank_margin"] = None
                row["admission_probability"] = None
                row["method"] = "HISTORICAL_CATEGORY_ONLY"

        enriched.sort(key=student_order)"""
)

# The existing return statement belongs to
# build_student_report, which ends this module.

source = replace(
    source,
    """    return {
        "version":VERSION,""",
    """    report = {
        "version":VERSION,"""
)

assert source.rstrip().endswith("}")

source = source.rstrip() + '''

    if (
        (prediction.result or {}).get(
            "admission_scope_policy"
        ) == "HISTORICAL_CATEGORY_ONLY"
    ):

        report["historical_only"] = True

        report["notice"] = (
            "Historical category guidance only. "
            "Current-cycle admission feasibility cannot be "
            "established under this historical category. "
            "No alternative reservation category has "
            "been substituted."
        )

        report["methodology"] = (
            "Colleges are compared against actual historical "
            "closing ranks for the exact examination, "
            "reservation category, engineering branch "
            "and selected counselling round. "
            "No current-cycle cutoff forecast or admission "
            "probability is provided."
        )

        for row in report["recommendations"]:
            row["forecast_target_year"] = None

    return report
'''

changes[name] = source


# ==========================================
# 3. Return explicit historical-only coverage
# ==========================================

name = "backend/app/features/predictions/routes.py"
source = read(name)

source = replace(
    source,
    """    coverage["requested_round"] = selection.round_no

    return coverage""",
    """    coverage["requested_round"] = selection.round_no

    coverage["historical_only"] = (
        selection.result.get("admission_scope_policy")
        == "HISTORICAL_CATEGORY_ONLY"
    )

    return coverage"""
)

changes[name] = source


# ==========================================
# 4. Student form: allow SCG branch selection
# ==========================================

name = "frontend/src/pages/Predict.jsx"
source = read(name)

source = replace(
    source,
    'title="Historical reservation category"',
    'title="Historical category guidance"'
)

source = replace(
    source,
    """       form.category&&!branches.length&&
       !categoryNotice&&""",
    """       form.category&&!branches.length&&"""
)

source = replace(
    source,
    """         Round {form.round_no} guidance uses historical
         evidence through {coverageInfo.reference_year}.
         {coverageInfo.reference_year<
          coverageInfo.latest_candidate_year
          ?' Newer finalized evidence is unavailable for this round.':' '}
         Forecasts are estimates, not official allotments.""",
    """         {coverageInfo.historical_only
          ?`Historical comparison only: ${form.category}, Round ${form.round_no}, evidence through ${coverageInfo.reference_year}. Current-cycle forecasts are unavailable for this category.`
          :`Round ${form.round_no} guidance uses evidence through ${coverageInfo.reference_year}. Forecasts are estimates, not official allotments.`}"""
)

changes[name] = source


# ==========================================
# 5. Clearly label historical reports
# ==========================================

name = "frontend/src/pages/Reports.jsx"
source = read(name)

source = replace(
    source,
    """     <p>Forecast target: {result.target_year} Round {result.target_round}.
     Estimates are not official closing ranks.</p>""",
    """     {result.historical_only
       ?<p>Historical category comparison only. Evidence through {result.reference_year}, Round {result.target_round}. No current-cycle forecast.</p>
       :<p>Forecast target: {result.target_year} Round {result.target_round}.
        Estimates are not official closing ranks.</p>}"""
)

source = replace(
    source,
    """?'Insufficient comparable history'""",
    """?(result.historical_only
            ?'Unavailable for historical category'
            :'Insufficient comparable history')"""
)

changes[name] = source


# ==========================================
# 6. Historical-only PDF labelling
# ==========================================

name = "backend/app/features/reports/unified_pdf_real_v4.py"
source = read(name)

source = replace(
    source,
    """            "Forecast target: "+
            str(result["target_year"])+
            " Round "+str(result["target_round"])""",
    """            (
                "Historical comparison through: "+
                str(result["reference_year"])+
                " Round "+str(result["target_round"])
            )
            if result.get("historical_only")
            else (
                "Forecast target: "+
                str(result["target_year"])+
                " Round "+str(result["target_round"])
            )"""
)

source = replace(
    source,
    'else "Insufficient comparable history"',
    '''else (
                        "Unavailable for historical category"
                        if result.get("historical_only")
                        else "Insufficient comparable history"
                    )'''
)

changes[name] = source


# ==========================================
# 7. Backup and validate before writing
# ==========================================

manifest = {}

for name, source in changes.items():

    if name.endswith(".py"):
        compile(source, name, "exec")

    path = root / name

    old = path.read_bytes()
    new = source.encode("utf-8")

    backup = backups / name
    backup.parent.mkdir(
        parents=True, exist_ok=True
    )
    backup.write_bytes(old)

    manifest[name] = {
        "before": sha(old),
        "after": sha(new)
    }

manifest_path.write_text(
    json.dumps(manifest, indent=2),
    encoding="utf-8"
)

for name, source in changes.items():

    (root / name).write_bytes(
        source.encode("utf-8")
    )

    print("UPDATED:", name)

print("SC_CATEGORY_V42_INSTALLED")
print("CATEGORY_SUBSTITUTION: DISABLED")
print("DATABASE_MIGRATION: NOT_REQUIRED")
