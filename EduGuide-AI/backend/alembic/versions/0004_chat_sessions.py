"""Add report-owned AI chat conversation records, preserving previous tables.

Revision ID: 0004_chat_sessions
Revises: 0003_legal_consent
"""
from alembic import op
import sqlalchemy as sa

revision = '0004_chat_sessions'
down_revision = '0003_legal_consent'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('chat_sessions',
        sa.Column('id', sa.String(40), primary_key=True),
        sa.Column('user_id', sa.String(40), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('prediction_id', sa.String(40), sa.ForeignKey('predictions.id'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('user_id', 'prediction_id', name='uq_chat_owner_report'))
    op.create_index('ix_chat_sessions_user_id', 'chat_sessions', ['user_id'])
    op.create_index('ix_chat_sessions_prediction_id', 'chat_sessions', ['prediction_id'])
    op.create_table('chat_messages',
        sa.Column('id', sa.String(40), primary_key=True),
        sa.Column('session_id', sa.String(40), sa.ForeignKey('chat_sessions.id'), nullable=False),
        sa.Column('role', sa.String(12), nullable=False),
        sa.Column('status', sa.String(16), nullable=False),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('sources', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_index('ix_chat_messages_session_id', 'chat_messages', ['session_id'])


def downgrade():
    raise RuntimeError('Chat content cannot be deleted automatically. Restore an approved backup.')
