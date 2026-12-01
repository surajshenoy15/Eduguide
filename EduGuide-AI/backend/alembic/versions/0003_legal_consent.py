"""Add immutable, versioned legal documents and student consent receipts.

Revision ID: 0003_legal_consent
Revises: 0002_verified_admission
"""
from alembic import op
import sqlalchemy as sa

revision = '0003_legal_consent'
down_revision = '0002_verified_admission'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('legal_documents',
        sa.Column('id', sa.String(40), primary_key=True),
        sa.Column('kind', sa.String(25), nullable=False),
        sa.Column('version', sa.String(60), nullable=False),
        sa.Column('title', sa.String(150), nullable=False),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('content_hash', sa.String(64), nullable=False),
        sa.Column('status', sa.String(20), nullable=False),
        sa.Column('effective_at', sa.DateTime(timezone=True)),
        sa.Column('published_at', sa.DateTime(timezone=True)),
        sa.Column('approved_by', sa.String(40), sa.ForeignKey('users.id')),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('kind', 'version', name='uq_legal_kind_version'))
    op.create_index('ix_legal_documents_kind', 'legal_documents', ['kind'])
    op.create_table('legal_acceptances',
        sa.Column('id', sa.String(40), primary_key=True),
        sa.Column('user_id', sa.String(40), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('prediction_id', sa.String(40), sa.ForeignKey('predictions.id'), nullable=False),
        sa.Column('terms_document_id', sa.String(40), sa.ForeignKey('legal_documents.id'), nullable=False),
        sa.Column('privacy_document_id', sa.String(40), sa.ForeignKey('legal_documents.id'), nullable=False),
        sa.Column('disclaimer_ack', sa.Boolean(), nullable=False),
        sa.Column('optional_email_opt_in', sa.Boolean(), nullable=False),
        sa.Column('locale', sa.String(20), nullable=False),
        sa.Column('source_screen', sa.String(60), nullable=False),
        sa.Column('purpose', sa.String(60), nullable=False),
        sa.Column('ip_hash', sa.String(64)),
        sa.Column('user_agent_hash', sa.String(64)),
        sa.Column('accepted_at', sa.DateTime(timezone=True), nullable=False))
    op.create_index('ix_legal_acceptances_user_id', 'legal_acceptances', ['user_id'])
    op.create_index('ix_legal_acceptances_prediction_id', 'legal_acceptances', ['prediction_id'])


def downgrade():
    # Legal receipts are immutable audit evidence. An automatic downgrade would destroy them.
    raise RuntimeError('Do not downgrade legal consent data. Restore from an authorized backup.')
