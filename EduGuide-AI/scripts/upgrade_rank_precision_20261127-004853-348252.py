import sys
import ast
import re
import json
import hashlib

from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(sys.argv[1])
BACKEND = ROOT / "backend"

MODEL = BACKEND / "app/core/models.py"
ROUTES = BACKEND / "app/features/admissions/routes.py"
TESTS = BACKEND / "tests/test_verified_admissions.py"

VERSIONS = BACKEND / "alembic/versions"
MIGRATION = VERSIONS / "0006_rank_precision.py"

STAMP = datetime.now(timezone.utc).strftime(
    "%Y%m%d-%H%M%S-%f"
)

OUT = ROOT / "data/verification" / (
    "rank-precision-upgrade-v1-" + STAMP
)

def sha(data):
    return hashlib.sha256(data).hexdigest()

def read(path):
    return path.read_text(encoding="utf-8-sig")

def replace_once(text, old, new):

    if text.count(old) != 1:
        raise RuntimeError(
            "Expected exactly one match: " + old[:150]
        )

    return text.replace(old, new, 1)

assert MODEL.is_file()
assert ROUTES.is_file()
assert TESTS.is_file()
assert not MIGRATION.exists()

# Inspect the local Alembic revision graph.
# Do not connect to a database.

revisions = {}
parents = set()

for path in VERSIONS.glob("*.py"):

    tree = ast.parse(read(path))
    values = {}

    for node in tree.body:

        if isinstance(node, ast.Assign):

            for target in node.targets:

                if isinstance(target, ast.Name):

                    if target.id in (
                        "revision", "down_revision"
                    ):
                        values[target.id] = ast.literal_eval(
                            node.value
                        )

        elif isinstance(node, ast.AnnAssign):

            if isinstance(node.target, ast.Name):

                if node.target.id in (
                    "revision", "down_revision"
                ):
                    values[node.target.id] = ast.literal_eval(
                        node.value
                    )

    if "revision" not in values:
        continue

    revision = values["revision"]

    assert revision not in revisions

    revisions[revision] = path.name

    parent = values.get("down_revision")

    if isinstance(parent, str):
        parents.add(parent)

    elif isinstance(parent, (tuple, list)):
        parents.update(parent)

heads = set(revisions) - parents

assert len(heads) == 1, heads

head = next(iter(heads))

assert head == "0005_mentor_mvp", (
    "Unexpected migration head: " + head
)

print("CURRENT_SOURCE_MIGRATION_HEAD:", head)

originals = {
    MODEL: MODEL.read_bytes(),
    ROUTES: ROUTES.read_bytes(),
    TESTS: TESTS.read_bytes()
}

# Modify only AdmissionCutoff.
# Never change unrelated monetary Numeric columns.

model_text = read(MODEL)

tree = ast.parse(model_text)

classes = [
    node for node in tree.body
    if isinstance(node, ast.ClassDef)
    and node.name == "AdmissionCutoff"
]

assert len(classes) == 1

node = classes[0]

lines = model_text.splitlines(keepends=True)

segment = "".join(
    lines[node.lineno - 1:node.end_lineno]
)

assert "admission_cutoffs" in segment

new_segment, changed = re.subn(
    r"Numeric\(\s*12\s*,\s*1\s*\)",
    "Numeric(14, 6)",
    segment
)

assert changed == 1

model_text = replace_once(
    model_text, segment, new_segment
)

print("ORM_PRECISION: Numeric(14, 6)")

# Replace the old rank rules using the exact
# admissions parser implementation.

route_text = read(ROUTES)

old_validation = """            if not number.is_finite() or number < 1 or number > 5000000 or number != number.quantize(Decimal('0.1')):
                raise ValueError('Rank must be between 1 and 5,000,000 with at most one decimal')
            if number % 1 not in (Decimal('0'), Decimal('0.5')):
                raise ValueError('Closing rank decimal must be .0 or .5; manually review original PDF')
"""

new_validation = """            if not number.is_finite() or number < 1 or number > 5000000:
                raise ValueError('Rank must be finite and between 1 and 5,000,000')
            if number != number.quantize(Decimal('0.000001')):
                raise ValueError('Closing rank exceeds six decimal places')
            if exam == 'COMEDK' and number != number.to_integral_value():
                raise ValueError('COMEDK closing rank must be an integer')
"""

route_text = replace_once(
    route_text,
    old_validation,
    new_validation
)

print("EXAM_SPECIFIC_RANK_VALIDATION: PREPARED")

# Update the existing tests to reflect the new
# precision policy without weakening their checks.

test_text = read(TESTS)

test_text = replace_once(
    test_text,
    "53340.7\\n",
    "53340.1234567\\n"
)

# PostgreSQL Numeric(14,6) may return trailing zeros.
# Compare Decimal values, not their display formatting.

test_text = replace_once(
    test_text,
    "assert str(row.closing_rank)=='53340.5'",
    "assert row.closing_rank == Decimal('53340.5')"
)

if not re.search(
    r"^from decimal import Decimal\b",
    test_text,
    re.M
):
    test_text = "from decimal import Decimal\n" + test_text

migration_text = '''"""Preserve exact KCET fractional closing ranks."""

from alembic import op
import sqlalchemy as sa

revision = "0006_rank_precision"
down_revision = "0005_mentor_mvp"
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column(
        "admission_cutoffs",
        "closing_rank",
        existing_type=sa.Numeric(12, 1),
        type_=sa.Numeric(14, 6),
        existing_nullable=False
    )


def downgrade():
    raise RuntimeError(
        "Automatic downgrade would risk rank precision loss. "
        "Use an approved database recovery procedure."
    )
'''

changes = {
    MODEL: model_text,
    ROUTES: route_text,
    TESTS: test_text,
    MIGRATION: migration_text
}

# Validate everything before writing any source file.

for path, text in changes.items():
    ast.parse(text, filename=str(path))

print("PYTHON_SYNTAX: PASS")

OUT.mkdir()

for path, raw in originals.items():

    backup = OUT / (
        str(path.relative_to(BACKEND))
        .replace("/", "__")
        .replace("\\", "__")
        + ".before"
    )

    backup.write_bytes(raw)

# Roll back local source changes if a write fails.

try:

    for path, text in changes.items():

        if path == MIGRATION:

            with path.open("x", encoding="utf-8") as f:
                f.write(text)

        else:

            path.write_text(text, encoding="utf-8")

except Exception:

    for path, raw in originals.items():
        path.write_bytes(raw)

    if MIGRATION.exists():
        MIGRATION.unlink()

    raise

report = {
    "previous_revision": head,
    "new_revision": "0006_rank_precision",
    "old_precision": "Numeric(12,1)",
    "new_precision": "Numeric(14,6)",
    "maximum_supported_decimal_places": 6,
    "changed_files": [
        {
            "path": str(path.relative_to(ROOT)),
            "sha256": sha(path.read_bytes())
        }
        for path in changes
    ],
    "migration_applied": False,
    "database_writes": 0,
    "publication": "NONE",
    "status": "SOURCE_PREPARED_RUNTIME_PENDING"
}

(OUT / "summary.json").write_text(
    json.dumps(report, indent=2),
    encoding="utf-8"
)

print("SOURCE_PRECISION_UPGRADE: PASS")
print("REPORT_DIRECTORY:", OUT)
print("MIGRATION_APPLIED: NO")