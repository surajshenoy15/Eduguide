
"""Persist explicit historical reference year, round and quota."""

from alembic import op
import sqlalchemy as sa

revision = "0008_student_admission_scope"
down_revision = "0007_student_rank_precision"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("predictions", sa.Column(
        "evidence_year", sa.Integer(), nullable=True
    ))
    op.add_column("predictions", sa.Column(
        "round_no", sa.Integer(), nullable=True
    ))
    op.add_column("predictions", sa.Column(
        "quota", sa.String(30), nullable=True
    ))


def downgrade():
    raise RuntimeError(
        "Automatic downgrade would discard stored admission preferences."
    )
