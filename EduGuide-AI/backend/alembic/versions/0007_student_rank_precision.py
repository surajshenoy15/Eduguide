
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
