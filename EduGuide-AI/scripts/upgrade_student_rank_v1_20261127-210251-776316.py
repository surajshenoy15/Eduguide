import sys
import json
import hashlib
import shutil

from pathlib import Path

ROOT = Path(sys.argv[1])
OUT = Path(sys.argv[2])

BACKUP = OUT / "backups"
BACKUP.mkdir()

changes = {}
originals = {}

def sha(data):
    return hashlib.sha256(data).hexdigest()

def read(relative):

    if relative in changes:
        return changes[relative]

    path = ROOT / relative

    originals[relative] = path.read_bytes()

    return originals[relative].decode("utf-8-sig").replace(
        "\r\n", "\n"
    )

def replace(relative, old, new, count=1):

    source = read(relative)

    actual = source.count(old)

    assert actual == count, (
        relative,
        "Expected matches", count,
        "Actual matches", actual,
        old
    )

    changes[relative] = source.replace(old, new)

def create(relative, source):

    assert not (ROOT / relative).exists(), relative

    changes[relative] = source

def append(relative, source):

    changes[relative] = read(relative) + source

# ------------------------------------------
# 1. Confirm previous milestone
# ------------------------------------------

previous = json.loads(
    (
        ROOT / "data/verification"
        / "postgres-rank-precision-v1-20261127-205955-849206"
        / "summary.json"
    ).read_text(encoding="utf-8-sig")
)

assert previous["migration_0006"] == "PASS"
assert previous["exact_decimal_persistence"] == "PASS"
assert previous["supabase_readonly_audit"] == "PASS"
assert previous["student_decimal_rank_ready"] is False
assert previous["live_migration_applied"] is False

# ------------------------------------------
# 2. Shared exact rank utilities
# ------------------------------------------

create(
    "backend/app/core/ranks.py",
    r'''
"""Exact admission rank validation and serialization."""
import re

from decimal import Decimal

MAX_RANK = Decimal("5000000")


def validate_student_rank(value, exam):

    # JSON integer ranks remain backward compatible.
    # Fractional ranks must arrive as exact strings.

    if isinstance(value, bool):
        raise ValueError("Boolean is not a valid rank")

    if not isinstance(value, (str, int, Decimal)):
        raise ValueError(
            "Use an integer or an exact decimal rank string"
        )

    raw = str(value).strip()

    if not re.fullmatch(
        r"[0-9]{1,7}(?:\.[0-9]{1,6})?", raw
    ):
        raise ValueError(
            "Rank must be positive with at most six decimal places"
        )

    number = Decimal(raw)

    if not Decimal(1) <= number <= MAX_RANK:
        raise ValueError("Rank outside supported range")

    if exam not in {"KCET", "COMEDK"}:
        raise ValueError("Unsupported examination")

    if exam == "COMEDK" and number % 1:
        raise ValueError("COMEDK rank must be an integer")

    return number


def rank_text(value):

    number = Decimal(str(value))

    if not number.is_finite():
        raise ValueError("Non-finite rank")

    output = format(number, "f")

    if "." in output:
        output = output.rstrip("0").rstrip(".")

    return output


def formatted_rank(value):

    whole, separator, fraction = rank_text(value).partition(".")

    result = format(int(whole), ",")

    return result + separator + fraction
'''
)

# ------------------------------------------
# 3. SQLAlchemy model and migration
# ------------------------------------------

models = "backend/app/core/models.py"

replace(
    models,
    "import uuid",
    "import uuid\nfrom decimal import Decimal\n"
    "from sqlalchemy import Numeric"
)

replace(
    models,
    "\nfrom sqlalchemy import Numeric\n\nclass AdmissionSource",
    "\n\nclass AdmissionSource"
)

replace(
    models,
    "rank: Mapped[int] = mapped_column(Integer)",
    "rank: Mapped[Decimal] = mapped_column(Numeric(14, 6))",
    count=2
)

# The original substring also matches closing_rank.
# Restore the legacy cutoff column explicitly.

replace(
    models,
    "closing_rank: Mapped[Decimal] = mapped_column(Numeric(14, 6))",
    "closing_rank: Mapped[int] = mapped_column(Integer)"
)

replace(
    models,
    "closing_rank: Mapped[float] = mapped_column(Numeric(14, 6))",
    "closing_rank: Mapped[Decimal] = mapped_column(Numeric(14, 6))"
)

create(
    "backend/alembic/versions/0007_student_rank_precision.py",
    '''
"""Preserve fractional student KCET ranks."""

from alembic import op
import sqlalchemy as sa

revision = "0007_student_rank_precision"
down_revision = "0006_rank_precision"
branch_labels = None
depends_on = None


def upgrade():

    op.alter_column(
        "predictions",
        "rank",
        existing_type=sa.Integer(),
        type_=sa.Numeric(14, 6),
        existing_nullable=False
    )


def downgrade():

    raise RuntimeError(
        "Automatic downgrade could truncate fractional student ranks."
    )
'''
)

# ------------------------------------------
# 4. Prediction request and API responses
# ------------------------------------------

routes = "backend/app/features/predictions/routes.py"

replace(
    routes,
    "from pydantic import BaseModel, Field",
    "from decimal import Decimal\n"
    "from pydantic import BaseModel, Field, field_validator\n"
    "from app.core.ranks import validate_student_rank, rank_text"
)

replace(
    routes,
    "    rank: int = Field(ge=1, le=5000000)",
    "    rank: Decimal"
)

replace(
    routes,
    "    budget: str = Field(default='Any', max_length=40)",
    """    budget: str = Field(default='Any', max_length=40)

    @field_validator('rank', mode='before')
    @classmethod
    def validate_rank(cls, value, info):
        return validate_student_rank(
            value, info.data.get('exam')
        )"""
)

replace(
    routes,
    "'rank': p.rank",
    "'rank': rank_text(p.rank)",
    count=2
)

# ------------------------------------------
# 5. Exact recommendation arithmetic
# ------------------------------------------

service = "backend/app/features/predictions/service.py"

replace(
    service,
    "from collections import defaultdict",
    "from collections import defaultdict\n"
    "from decimal import Decimal\n"
    "from app.core.ranks import rank_text, validate_student_rank"
)

replace(
    service,
    "'closing_rank':float(cut.closing_rank)",
    "'closing_rank':rank_text(cut.closing_rank)"
)

replace(
    service,
    "'closing_rank':cut.closing_rank",
    "'closing_rank':rank_text(cut.closing_rank)"
)

replace(
    service,
    "    entries=[]",
    """    student_rank = validate_student_rank(
        prediction.rank, prediction.exam
    )
    entries=[]"""
)

replace(
    service,
    """        cutoff=recent['closing_rank']
        ratio=prediction.rank/cutoff
        fit='historically_within' if ratio<=1 else 'near_historical_cutoff' if ratio<=1.15 else 'historically_above'""",
    """        cutoff = Decimal(recent['closing_rank'])
        fit = (
            'historically_within'
            if student_rank <= cutoff
            else 'near_historical_cutoff'
            if student_rank <= cutoff * Decimal('1.15')
            else 'historically_above'
        )"""
)

replace(
    service,
    "abs(r['closing_rank']-prediction.rank)",
    "abs(Decimal(r['closing_rank'])-student_rank)"
)

# Forecasting modules remain experimental.
# Do not enable them in the paid recommendation path.

# ------------------------------------------
# 6. Chatbot serialization
# ------------------------------------------

chat = "backend/app/features/chat/service.py"

replace(
    chat,
    "import json",
    "import json\nfrom app.core.ranks import rank_text"
)

replace(
    chat,
    "'rank': prediction.rank",
    "'rank': rank_text(prediction.rank)"
)

# ------------------------------------------
# 7. PDF compatibility
# ------------------------------------------

reports = "backend/app/features/reports/routes.py"

replace(
    reports,
    "from io import BytesIO",
    "from io import BytesIO\n"
    "from app.core.ranks import formatted_rank"
)

replace(
    reports,
    "{p.rank:,}",
    "{formatted_rank(p.rank)}"
)

replace(
    reports,
    '{item["closing_rank"]:,}',
    '{formatted_rank(item["closing_rank"])}'
)

# ------------------------------------------
# 8. Block legacy importer truncation
# ------------------------------------------

admin = "backend/app/features/admin/routes.py"

replace(
    admin,
    "import csv",
    "import csv\nfrom decimal import Decimal, InvalidOperation"
)

replace(
    admin,
    "            closing_rank=int(float(row['closing_rank']))",
    """            try:
                exact_rank = Decimal(str(row['closing_rank']).strip())
            except InvalidOperation:
                raise ValueError('Invalid closing rank')
            if (
                not exact_rank.is_finite()
                or not Decimal(1) <= exact_rank <= Decimal(5000000)
                or exact_rank != exact_rank.to_integral_value()
            ):
                raise ValueError(
                    'Legacy imports accept integer ranks only. '
                    'Use verified admission imports for fractional ranks.'
                )
            closing_rank = int(exact_rank)"""
)

# ------------------------------------------
# 9. Frontend rank formatting utilities
# ------------------------------------------

api = "frontend/src/lib/api.js"

append(
    api,
    r'''

// Preserve exact fractional rank strings.
export function formatRank(value) {
  if (value === null || value === undefined) return 'Not available'
  const raw = String(value).trim()
  if (!/^\d+(?:\.\d+)?$/.test(raw)) return 'Not available'
  const [whole, fraction = ''] = raw.split('.')
  const integer = Number(whole).toLocaleString('en-IN', {
    maximumFractionDigits: 0
  })
  const decimal = fraction.replace(/0+$/, '')
  return integer + (decimal ? '.' + decimal : '')
}

export function validRank(value, exam) {
  const raw = String(value)
  if (!['KCET', 'COMEDK'].includes(exam)) return false

  const pattern = exam === 'KCET'
    ? /^\d{1,7}(?:\.\d{1,6})?$/
    : /^\d{1,7}$/

  return pattern.test(raw)
    && Number(raw) >= 1
    && Number(raw) <= 5000000
}
'''
)

# ------------------------------------------
# 10. Student input and submission
# ------------------------------------------

predict = "frontend/src/pages/Predict.jsx"

replace(
    predict,
    "import {api} from '../lib/api'",
    "import {api,formatRank,validRank} from '../lib/api'"
)

replace(
    predict,
    r"const canNext=Number(form.rank)>=1 && Number(form.rank)<=5000000 && /^\d+$/.test(String(form.rank))",
    "const canNext=validRank(form.rank,form.exam)"
)

replace(
    predict,
    "rank:Number(form.rank)",
    "rank:String(form.rank)"
)

replace(
    predict,
    'inputMode="numeric" type="text" maxLength={7}',
    """inputMode={form.exam==='KCET'?'decimal':'numeric'} type="text" """
)

replace(
    predict,
    r"onChange={e=>update('rank',e.target.value.replace(/[^\d]/g,''))}",
    "onChange={e=>update('rank',e.target.value)}"
)

replace(
    predict,
    "Number(form.rank).toLocaleString('en-IN')",
    "formatRank(form.rank)"
)

replace(
    predict,
    "placeholder=\"e.g. 18420\"",
    """placeholder={form.exam==='KCET'?'e.g. 3571.12345':'e.g. 18420'}"""
)

# ------------------------------------------
# 11. Student report displays
# ------------------------------------------

report_page = "frontend/src/pages/Reports.jsx"

replace(
    report_page,
    "import {api,rupees,formatDate}",
    "import {api,formatRank,formatDate}"
)

replace(
    report_page,
    "rupees(report.rank).replace('\u20b9','')",
    "formatRank(report.rank)"
)

replace(
    report_page,
    "Number(x.closing_rank).toLocaleString('en-IN')",
    "formatRank(x.closing_rank)"
)

replace(
    report_page,
    "x.rank.toLocaleString('en-IN')",
    "formatRank(x.rank)"
)

report_chat = "frontend/src/pages/ReportChat.jsx"

replace(
    report_chat,
    "import {api} from '../lib/api'",
    "import {api,formatRank} from '../lib/api'"
)

replace(
    report_chat,
    "Number(context.rank).toLocaleString('en-IN')",
    "formatRank(context.rank)"
)

replace(
    report_chat,
    "Number(source.closing_rank).toLocaleString('en-IN')",
    "formatRank(source.closing_rank)"
)

compare = "frontend/src/pages/ShortlistCompare.jsx"

replace(
    compare,
    "import {api} from '../lib/api'",
    "import {api,formatRank} from '../lib/api'"
)

replace(
    compare,
    """const cutoff = item => Number.isFinite(Number(item.closing_rank))
  ? Number(item.closing_rank).toLocaleString('en-IN', {maximumFractionDigits: 1})
  : 'Not available'""",
    "const cutoff = item => formatRank(item.closing_rank)"
)

# ------------------------------------------
# 12. Update existing expected JSON contract
# ------------------------------------------

replace(
    "backend/tests/test_verified_admissions.py",
    "assert verified[0]['closing_rank']==53340.5",
    "assert verified[0]['closing_rank']=='53340.5'"
)

# ------------------------------------------
# 13. Validate and persist source changes
# ------------------------------------------

for relative, source in changes.items():

    if relative.endswith(".py"):
        compile(source, relative, "exec")

for relative, raw in originals.items():

    assert (ROOT / relative).read_bytes() == raw

    destination = BACKUP / relative
    destination.parent.mkdir(
        parents=True, exist_ok=True
    )

    shutil.copy2(ROOT / relative, destination)

written = []

try:

    for relative, source in changes.items():

        path = ROOT / relative

        written.append(relative)

        path.write_text(
            source, encoding="utf-8"
        )

except Exception:

    for relative in written:

        path = ROOT / relative

        if relative in originals:
            path.write_bytes(originals[relative])
        else:
            path.unlink(missing_ok=True)

    raise

manifest = {}

for relative in changes:

    path = ROOT / relative

    manifest[relative] = {
        "before": (
            sha(originals[relative])
            if relative in originals else None
        ),
        "after": sha(path.read_bytes())
    }

    print("PATCHED:", relative)

(OUT / "source-change-manifest.json").write_text(
    json.dumps(manifest, indent=2),
    encoding="utf-8"
)

print("CHANGED_FILES:", len(changes))
print("BACKUPS: COMPLETE")
print("PYTHON_SYNTAX: PASS")
print("MIGRATION_CREATED: 0007_student_rank_precision")
print("SOURCE_UPGRADE: PASS")
print("LIVE_DATABASE_MIGRATION: NO")
