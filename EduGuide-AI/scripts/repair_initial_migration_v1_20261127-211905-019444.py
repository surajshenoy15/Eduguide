import sys
import json
import hashlib
import shutil

from pathlib import Path

ROOT = Path(sys.argv[1])
OUT = Path(sys.argv[2])
REPAIR = Path(sys.argv[3])

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

# Preserve all completed Phase D2 source changes.

manifest = json.loads(
    (OUT / "source-change-manifest.json").read_text(
        encoding="utf-8-sig"
    )
)

assert len(manifest) == 11

for relative, item in manifest.items():

    assert sha(ROOT / relative) == item["after"], relative

print("PREVIOUS_SOURCE_CHECKSUMS: PASS")

migration = ROOT / (
    "backend/alembic/versions/0001_initial.py"
)

test = ROOT / (
    "backend/tests/test_student_scope_runtime.py"
)

original = migration.read_text(encoding="utf-8-sig")

assert "Base.metadata.create_all" in original
assert "Base.metadata.drop_all" in original

# ==========================================
# Freeze revision 0001 as historical DDL.
# Never import current application models.
# ==========================================

fixed = r'''
"""Initial EduGuide schema - frozen historical revision.

Future model changes must be introduced by new migrations.
Do not import application ORM metadata in this revision.
"""

from alembic import op
import sqlalchemy as sa

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():

    op.create_table(
        "users",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("email", sa.String(250), nullable=False),
        sa.Column("role", sa.String(30), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False)
    )

    op.create_index(
        "ix_users_email",
        "users",
        ["email"],
        unique=True
    )

    op.create_table(
        "data_imports",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("filename", sa.String(250), nullable=False),
        sa.Column("object_key", sa.String(350), nullable=True),
        sa.Column("status", sa.String(25), nullable=False),
        sa.Column("rows", sa.JSON(), nullable=False),
        sa.Column("errors", sa.JSON(), nullable=False),
        sa.Column(
            "uploaded_by",
            sa.String(40),
            sa.ForeignKey("users.id"),
            nullable=False
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True)
    )

    op.create_table(
        "predictions",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(40),
            sa.ForeignKey("users.id"),
            nullable=False
        ),
        sa.Column("exam", sa.String(10), nullable=False),

        # Revision 0007 changes this to NUMERIC(14,6).
        sa.Column("rank", sa.Integer(), nullable=False),

        sa.Column("category", sa.String(30), nullable=False),
        sa.Column("interests", sa.JSON(), nullable=False),
        sa.Column("location", sa.String(120), nullable=False),
        sa.Column("budget", sa.String(40), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False)
    )

    op.create_index(
        "ix_predictions_user_id",
        "predictions",
        ["user_id"]
    )

    op.create_table(
        "payments",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column(
            "prediction_id",
            sa.String(40),
            sa.ForeignKey("predictions.id"),
            nullable=False
        ),
        sa.Column(
            "user_id",
            sa.String(40),
            sa.ForeignKey("users.id"),
            nullable=False
        ),
        sa.Column("order_id", sa.String(70), nullable=False),
        sa.Column("cf_payment_id", sa.String(100), nullable=True),
        sa.Column("payment_session_id", sa.String(1500), nullable=True),
        sa.Column("amount_paise", sa.Integer(), nullable=False),
        sa.Column("payer_phone", sa.String(10), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False)
    )

    op.create_index(
        "ix_payments_prediction_id",
        "payments",
        ["prediction_id"]
    )

    op.create_index(
        "ix_payments_user_id",
        "payments",
        ["user_id"]
    )

    op.create_index(
        "ix_payments_order_id",
        "payments",
        ["order_id"],
        unique=True
    )

    op.create_table(
        "cutoffs",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column(
            "import_id",
            sa.String(40),
            sa.ForeignKey("data_imports.id"),
            nullable=False
        ),
        sa.Column("exam", sa.String(10), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("round", sa.String(30), nullable=False),
        sa.Column("college_code", sa.String(30), nullable=False),
        sa.Column("college", sa.String(200), nullable=False),
        sa.Column("branch_code", sa.String(30), nullable=False),
        sa.Column("branch", sa.String(150), nullable=False),
        sa.Column("category", sa.String(30), nullable=False),
        sa.Column("closing_rank", sa.Integer(), nullable=False),
        sa.Column("is_demo", sa.Boolean(), nullable=False),

        sa.UniqueConstraint(
            "exam",
            "year",
            "round",
            "college_code",
            "branch_code",
            "category",
            name="uq_cutoff_record"
        )
    )

    op.create_index(
        "ix_cutoffs_exam",
        "cutoffs",
        ["exam"]
    )

    op.create_table(
        "trends",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("technology", sa.String(180), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("branches", sa.JSON(), nullable=False),
        sa.Column("source_url", sa.String(600), nullable=False),
        sa.Column("evidence_date", sa.String(24), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("is_demo", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),

        sa.UniqueConstraint("technology")
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("actor_id", sa.String(40), nullable=False),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("resource", sa.String(150), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False)
    )

    op.create_index(
        "ix_audit_logs_actor_id",
        "audit_logs",
        ["actor_id"]
    )


def downgrade():

    for table in (
        "audit_logs",
        "trends",
        "cutoffs",
        "payments",
        "predictions",
        "data_imports",
        "users"
    ):
        op.drop_table(table)
'''

# ==========================================
# Extend migration regression tests.
# ==========================================

source = test.read_text(encoding="utf-8-sig")

def replace(old, new):
    global source

    assert source.count(old) == 1, (
        old, source.count(old)
    )

    source = source.replace(old, new)

replace(
    "from sqlalchemy import text",
    "from sqlalchemy import text, inspect"
)

replace(
    '''command.upgrade(
    Config("/app/alembic.ini"),
    "0007_student_rank_precision"
)''',
    '''cfg = Config("/app/alembic.ini")

with engine.connect() as conn:
    assert conn.scalar(
        text("SELECT current_database()")
    ) == "student_scope_test"

    assert conn.scalar(
        text("SELECT to_regclass('public.alembic_version')")
    ) is None

command.upgrade(cfg, "0001_initial")

with engine.connect() as conn:

    inspector = inspect(conn)

    assert set(inspector.get_table_names()) == {
        "alembic_version",
        "users",
        "data_imports",
        "predictions",
        "payments",
        "cutoffs",
        "trends",
        "audit_logs"
    }

    columns = {
        col["name"]: col
        for col in inspector.get_columns("predictions")
    }

    assert str(columns["rank"]["type"]) == "INTEGER"

    assert not {
        "evidence_year", "round_no", "quota"
    }.intersection(columns)

    assert set(columns) == {
        "id", "user_id", "exam", "rank",
        "category", "interests", "location",
        "budget", "status", "result", "created_at"
    }

    user_indexes = inspector.get_indexes("users")
    payment_indexes = inspector.get_indexes("payments")

    assert any(
        x["unique"] and x["column_names"] == ["email"]
        for x in user_indexes
    )

    assert any(
        x["unique"] and x["column_names"] == ["order_id"]
        for x in payment_indexes
    )

    assert {
        tuple(x["constrained_columns"])
        for x in inspector.get_foreign_keys("payments")
    } == {("user_id",), ("prediction_id",)}

    assert any(
        x["name"] == "uq_cutoff_record"
        for x in inspector.get_unique_constraints("cutoffs")
    )

print("FROZEN_INITIAL_SCHEMA: PASS")
print("BASELINE_INDEXES_AND_CONSTRAINTS: PASS")

command.upgrade(cfg, "0007_student_rank_precision")

with engine.connect() as conn:

    columns = {
        col["name"]: col
        for col in inspect(conn).get_columns("predictions")
    }

    assert str(columns["rank"]["type"]) == "NUMERIC(14, 6)"

    assert not {
        "evidence_year", "round_no", "quota"
    }.intersection(columns)

    assert conn.scalar(
        text("SELECT version_num FROM alembic_version")
    ) == "0007_student_rank_precision"

print("REVISION_0007_HISTORICAL_SCHEMA: PASS")
print("FUTURE_COLUMNS_ABSENT_BEFORE_0008: PASS")'''
)

replace(
    '''with SessionLocal() as db:
    old = db.get(Prediction, old_id)''',
    '''with engine.connect() as conn:

    columns = {
        col["name"]: col
        for col in inspect(conn).get_columns("predictions")
    }

    for name, expected in (
        ("evidence_year", "INTEGER"),
        ("round_no", "INTEGER"),
        ("quota", "VARCHAR(30)")
    ):

        assert name in columns
        assert str(columns[name]["type"]) == expected
        assert columns[name]["nullable"] is True

    assert conn.scalar(
        text("SELECT version_num FROM alembic_version")
    ) == "0008_student_admission_scope"

print("MIGRATION_0008_COLUMN_TYPES: PASS")

with SessionLocal() as db:
    old = db.get(Prediction, old_id)'''
)

# ==========================================
# Backups and safe installation.
# ==========================================

changes = {
    migration: fixed,
    test: source
}

originals = {}

for path, content in changes.items():

    compile(content, str(path), "exec")

    originals[path] = path.read_bytes()

    backup = REPAIR / "backups" / path.relative_to(ROOT)

    backup.parent.mkdir(parents=True, exist_ok=True)

    shutil.copy2(path, backup)

written = []

try:

    for path, content in changes.items():

        assert path.read_bytes() == originals[path]

        written.append(path)

        path.write_text(
            content,
            encoding="utf-8"
        )

except Exception:

    for path in written:
        path.write_bytes(originals[path])

    raise

repair_manifest = {}

for path in changes:

    relative = path.relative_to(ROOT).as_posix()

    repair_manifest[relative] = {
        "before": hashlib.sha256(originals[path]).hexdigest(),
        "after": sha(path)
    }

    print("REPAIRED:", relative)

(REPAIR / "repair-manifest.json").write_text(
    json.dumps(repair_manifest, indent=2),
    encoding="utf-8"
)

print("CHANGED_FILES:", len(changes))
print("BACKUPS: COMPLETE")
print("PYTHON_SYNTAX: PASS")
print("INITIAL_MIGRATION_FROZEN: PASS")
print("STUDENT_ENGINE_LOGIC_CHANGED: NO")
print("LIVE_DATABASE_MIGRATION: NO")
