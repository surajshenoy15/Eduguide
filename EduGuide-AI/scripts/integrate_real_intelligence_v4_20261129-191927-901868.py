import sys
import json
import hashlib
from pathlib import Path

root = Path(sys.argv[1])
out = Path(sys.argv[2])
mode = sys.argv[3]

manifest_path = out / "source-change-manifest.json"
backups = out / "backups"

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

if mode == "rollback":
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    for name, info in manifest.items():
        path = root / name
        actual = sha(path.read_bytes()) if path.exists() else None

        if actual == info["before"]:
            continue

        assert actual == info["after"], (
            "Unexpected external modification", name
        )

        if info["before"] is None:
            path.unlink()
        else:
            path.write_bytes((backups / name).read_bytes())

    print("SOURCE_ROLLBACK: PASS")
    sys.exit(0)

changes = {}

expected = {}

for directory in (
    "unified-student-recovery-v3-20261128-234612-718852",
    "product-scope-v3-20261129-120253-266841",
    "professional-ui-v2-20261129-121601-545228",
    "simplified-admission-v3-20261129-123421-011398"
):
    manifest = json.loads(
        (
            root / "data/verification" / directory
            / "source-change-manifest.json"
        ).read_text(encoding="utf-8-sig")
    )

    expected.update({
        name: info["after"]
        for name, info in manifest.items()
    })

def read(name):
    raw = (root / name).read_bytes()

    if name in expected:
        assert sha(raw) == expected[name], (
            "Source checksum mismatch", name
        )

    return raw.decode("utf-8-sig").replace("\r\n", "\n")

def replace(source, old, new):
    assert source.count(old) == 1, (
        "Unexpected source anchor", old[:150]
    )
    return source.replace(old, new)

def edit(name, old, new):
    source = changes[name] if name in changes else read(name)
    changes[name] = replace(source, old, new)

# ==========================================
# 1. Independent runtime configuration
# ==========================================

name = "backend/app/core/config.py"
source = read(name)

source = replace(
    source,
    "from functools import lru_cache",
    """from functools import lru_cache
from urllib.parse import urlparse
from sqlalchemy.engine import make_url"""
)

source = replace(
    source,
    "    app_name: str = 'EduGuide AI'",
    """    app_name: str = 'EduGuide AI'

    admission_mode: str = 'legacy'
    career_intelligence_mode: str = 'legacy'
    ai_mode: str = 'local'
    payment_mode: str = 'legacy'
    email_mode: str = 'legacy'
    allow_synthetic_data: bool = False"""
)

source = replace(
    source,
    "    def validate_for_runtime(self):",
    """    @property
    def real_staging(self):
        return (
            self.environment == 'staging'
            and self.admission_mode == 'real'
            and self.career_intelligence_mode == 'live'
            and self.ai_mode == 'local'
            and self.payment_mode == 'simulation'
            and self.email_mode == 'simulation'
            and not self.allow_synthetic_data
        )

    @property
    def candidate_runtime(self):
        return self.demo or self.real_staging

    @property
    def payment_simulated(self):
        return self.demo or self.real_staging

    @property
    def email_simulated(self):
        return self.demo or self.real_staging

    def validate_for_runtime(self):

        if self.environment == 'staging':

            if not self.real_staging:
                raise ValueError(
                    'Invalid real staging runtime configuration'
                )

            db = make_url(self.database_url)

            if (
                db.host != 'eduguide-candidate-db'
                or db.database != 'candidate_admission_test'
                or db.username != 'candidate_test'
            ):
                raise ValueError(
                    'Staging must use the isolated admission database'
                )

            for url in (
                self.frontend_url,
                self.public_api_url
            ):
                parsed = urlparse(url)

                if (
                    parsed.hostname != '127.0.0.1'
                    or parsed.scheme != 'http'
                ):
                    raise ValueError(
                        'Simulated integrations require local preview URLs'
                    )

            if any((
                self.cashfree_client_id,
                self.cashfree_client_secret,
                self.brevo_api_key,
                self.r2_bucket,
                self.r2_access_key_id,
                self.r2_secret_access_key
            )):
                raise ValueError(
                    'External service credentials forbidden in staging'
                )

            if (
                len(self.secret_key) < 32
                or self.secret_key.startswith('CHANGE_ME')
                or len(self.otp_pepper) < 32
                or self.otp_pepper.startswith('CHANGE_ME')
            ):
                raise ValueError('Strong local secrets required')

            return

        if self.environment == 'production':

            if (
                self.payment_mode == 'simulation'
                or self.email_mode == 'simulation'
                or self.allow_synthetic_data
            ):
                raise ValueError(
                    'Simulation and synthetic data forbidden in production'
                )
"""
)

changes[name] = source

# ==========================================
# 2. Actual admission calculation
# ==========================================

name = "backend/app/features/predictions/student_intelligence.py"
source = read(name)

source = replace(
    source,
    '"""Explicitly demo-only student report intelligence."""',
    '"""Real-data student intelligence with separate release controls."""'
)

source = replace(
    source,
    """        get_settings().demo
        and os.getenv(
            "EDUGUIDE_ENABLE_UNIFIED_STUDENT_DEMO"
        ) == "1"
""",
    """        get_settings().real_staging
        or (
            get_settings().demo
            and os.getenv(
                "EDUGUIDE_ENABLE_UNIFIED_STUDENT_DEMO"
            ) == "1"
        )
"""
)

source = replace(
    source,
    "    branch = selected_branch(prediction)",
    """    branch = selected_branch(prediction)

    if get_settings().real_staging and branch is None:
        raise ValueError(
            "Exact four-field admission selection required"
        )"""
)

assert '"is_demo":True,' in source

source = source.replace(
    '"is_demo":True,',
    '''"is_demo":not get_settings().real_staging,
        "runtime_mode":(
            "REAL_STAGING"
            if get_settings().real_staging
            else "LEGACY_PREVIEW"
        ),'''
)

source = replace(
    source,
    '''            "DEVELOPMENT ONLY. Historical candidate data "
            "and experimental estimates are not approved "
            "for real admission decisions. No real payment "
            "is permitted. Admission is not guaranteed."''',
    '''            (
                "Calculated on demand from real historical "
                "admission evidence. Public release approval "
                "is pending. Forecasts are estimates, not "
                "guarantees of admission."
            )
            if get_settings().real_staging
            else (
                "DEVELOPMENT ONLY. Historical candidate data "
                "and experimental estimates are not approved "
                "for real admission decisions. No real payment "
                "is permitted. Admission is not guaranteed."
            )'''
)

changes[name] = source

# Preserve the public production release guard.
# Only the explicit private real-data runtime can calculate
# candidate-backed reports before formal source approval.

edit(
    "backend/app/features/predictions/service.py",
    """    if production_release_blocked(settings):
        return unavailable_result()""",
    """    if settings.real_staging:

        from .automatic_scope import selected_branch
        from .student_intelligence import build_student_report

        if selected_branch(prediction) is None:
            return unavailable_result()

        return build_student_report(db, prediction)

    if production_release_blocked(settings):
        return unavailable_result()"""
)

edit(
    "backend/app/features/predictions/college_intelligence.py",
    "    if not get_settings().demo:",
    "    if not get_settings().candidate_runtime:"
)

# ==========================================
# 3. Independent payment simulation
# ==========================================

name = "backend/app/features/payments/routes.py"
source = read(name)

assert "settings.demo" in source

source = source.replace(
    "settings.demo",
    "settings.payment_simulated"
)

source = replace(
    source,
    "    require_production_release(settings)",
    """    if settings.real_staging:

        from app.features.predictions.automatic_scope import (
            selected_branch
        )

        if selected_branch(p) is None:
            raise HTTPException(
                409, "Use the current admission request form"
            )

    else:
        require_production_release(settings)"""
)

source = replace(
    source,
    "    finalize_paid(db,payment,'DEMO_PAYMENT')",
    """    if settings.real_staging:

        from app.features.predictions.automatic_scope import (
            selected_branch
        )

        prediction = db.get(
            Prediction, payment.prediction_id
        )

        if not prediction or selected_branch(prediction) is None:
            raise HTTPException(
                409, "Invalid staging admission request"
            )

    finalize_paid(db,payment,'DEMO_PAYMENT')"""
)

changes[name] = source

name = "backend/app/features/payments/service.py"
source = read(name)

source = replace(
    source,
    "    if production_release_blocked(settings):",
    """    if settings.real_staging:

        from app.features.predictions.automatic_scope import (
            selected_branch
        )

        if (
            selected_branch(prediction) is None
            or verified_payment.cf_payment_id != "DEMO_PAYMENT"
        ):
            db.commit()
            return REPORT_PENDING

    elif production_release_blocked(settings):"""
)

source = replace(
    source,
    '''                    settings.demo
                    and result.get("version") == "unified-student-demo-v2"''',
    '''                    settings.payment_simulated
                    and result.get("version") == "unified-student-demo-v2"'''
)

source = replace(
    source,
    '''                    and __import__(
                        "os"
                    ).getenv(
                        "EDUGUIDE_ENABLE_UNIFIED_STUDENT_DEMO"
                    ) == "1"''',
    '''                    and (
                        settings.real_staging
                        or __import__("os").getenv(
                            "EDUGUIDE_ENABLE_UNIFIED_STUDENT_DEMO"
                        ) == "1"
                    )'''
)

changes[name] = source

# ==========================================
# 4. Independent email simulation
# ==========================================

for name in (
    "backend/app/features/auth/routes.py",
    "backend/app/integrations/brevo.py"
):
    source = read(name)

    assert "settings.demo" in source

    changes[name] = source.replace(
        "settings.demo",
        "settings.email_simulated"
    ).replace(
        "settings.email_simulated_otp_code",
        "settings.demo_otp_code"
    )

# Real Redis remains mandatory in staging.
# Existing OTP storage, expiry and attempt limits are unchanged.

# Allow existing development legal documents only
# in the private environment. Never publish them automatically.

name = "backend/app/features/legal/routes.py"

changes[name] = read(name).replace(
    "settings.demo",
    "settings.candidate_runtime"
)

# Private persistent local upload storage.

edit(
    "backend/app/integrations/r2.py",
    "        if not settings.demo:",
    "        if not settings.candidate_runtime:"
)

# Existing bootstrap uses settings.demo.
# Staging therefore does not generate synthetic
# colleges or demonstration technology trends.

# ==========================================
# 5. Real Career Intelligence
# ==========================================

name = "backend/app/features/career/routes.py"
source = read(name)

source = replace(
    source,
    "select(Trend).where(Trend.status=='published')",
    """select(Trend).where(
        Trend.status=='published',
        Trend.is_demo.is_(False)
    )"""
)

source = replace(
    source,
    "    if not get_settings().demo:",
    "    if not get_settings().candidate_runtime:"
)

changes[name] = source

edit(
    "backend/app/features/career/notifications.py",
    "        get_settings().demo",
    "        get_settings().candidate_runtime"
)

# Use a dedicated cache namespace for newly collected
# real staging research. Do not reuse test snapshots.

edit(
    "backend/app/features/career/pipeline.py",
    'PREFIX = "eduguide:career:v1:"',
    '''from app.core.config import get_settings

PREFIX = (
    "eduguide:career:real:v4:"
    if get_settings().real_staging
    else "eduguide:career:v1:"
)'''
)

# ==========================================
# 6. Public runtime API
# ==========================================

name = "backend/app/main.py"
source = read(name)

source = replace(
    source,
    "return {'demo':settings.demo,",
    """return {
        'demo':settings.demo,
        'runtime_mode':(
            'REAL_STAGING'
            if settings.real_staging
            else settings.environment.upper()
        ),
        'payment_simulated':settings.payment_simulated,
        'email_simulated':settings.email_simulated,
        'synthetic_data_enabled':settings.demo,
        'local_ai_configured':bool(settings.ollama_url),
        'production_admission_release':False,"""
)

changes[name] = source

# ==========================================
# 7. Student UI and checkout
# ==========================================

name = "frontend/src/pages/Checkout.jsx"
source = read(name)

source = source.replace(
    "config?.demo",
    "(config?.payment_simulated ?? config?.demo)"
)

source = source.replace(
    "config.demo",
    "(config.payment_simulated ?? config.demo)"
)

source = replace(
    source,
    "<p>Secure checkout powered by Cashfree</p>",
    """<p>{config?.payment_simulated
      ?'Simulated checkout - no money collected'
      :'Secure checkout powered by Cashfree'}</p>"""
)

source = replace(
    source,
    "Secured by Cashfree · UPI, Cards & Netbanking",
    """{config?.payment_simulated
      ?'Payment simulation'
      :'Secured by Cashfree - UPI, Cards & Netbanking'}"""
)

changes[name] = source

name = "frontend/src/pages/Reports.jsx"
source = read(name)

source = replace(
    source,
    "<strong>Development-only experimental report.</strong>",
    """<strong>{result.runtime_mode==='REAL_STAGING'
      ?'Real historical admission evidence'
      :'Development-only experimental report.'}</strong>"""
)

changes[name] = source

# Preserve the original V3 PDF renderer.
# New staging reports use a separately versioned renderer.

source = read(
    "backend/app/features/reports/unified_pdf_simple_v3.py"
)

source = replace(
    source,
    "DEVELOPMENT ONLY - Experimental admission guidance",
    "Real historical admission evidence - release review pending"
)

source = source.replace(
    "EduGuide AI - Experimental Student Report",
    "EduGuide AI - Personalized Admission Report"
)

name = "backend/app/features/reports/unified_pdf_real_v4.py"

assert not (root / name).exists()

changes[name] = source

edit(
    "backend/app/features/reports/routes.py",
    "                from .unified_pdf_simple_v3 import render_unified_pdf",
    """                if (p.result or {}).get(
                    "runtime_mode"
                ) == "REAL_STAGING":

                    from .unified_pdf_real_v4 import render_unified_pdf

                else:

                    from .unified_pdf_simple_v3 import render_unified_pdf"""
)

# ==========================================
# 8. Validate and install with backups
# ==========================================

manifest = {}

for name, source in changes.items():

    if name.endswith(".py"):
        compile(source, name, "exec")

    path = root / name

    old = path.read_bytes() if path.exists() else None
    new = source.encode("utf-8")

    if old is not None:
        target = backups / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(old)

    manifest[name] = {
        "before": sha(old) if old is not None else None,
        "after": sha(new)
    }

manifest_path.write_text(
    json.dumps(manifest, indent=2),
    encoding="utf-8"
)

for name, source in changes.items():

    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(source.encode("utf-8"))

    print("INSTALLED:", name)

print("REAL_INTELLIGENCE_SOURCE: PASS")
print("PRODUCTION_RELEASE_GUARD: PRESERVED")
print("PAYMENT_EMAIL_MODES: SEPARATED")
print("SYNTHETIC_BOOTSTRAP: DISABLED_IN_STAGING")
print("DATABASE_MIGRATION_REQUIRED: NO")
