"""Log chat yang tidak bisa dijawab (trace ID) untuk dashboard admin.

Revision ID: 0003
Revises: 0002
"""

from alembic import op
from app.db.models import Base

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("CREATE SCHEMA IF NOT EXISTS admin")
    Base.metadata.tables["admin.chat_issue_logs"].create(bind=bind, checkfirst=True)


def downgrade():
    Base.metadata.tables["admin.chat_issue_logs"].drop(bind=op.get_bind(), checkfirst=True)
