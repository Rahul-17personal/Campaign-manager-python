"""Extend pre-existing tables with lifecycle and send recovery columns."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0002_campaign_lifecycle_fields"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None

def _columns(table_name):
    return {column["name"] for column in inspect(op.get_bind()).get_columns(table_name)}

def upgrade():
    existing_tables = set(inspect(op.get_bind()).get_table_names())
    if "campaigns" in existing_tables and "archived_at" not in _columns("campaigns"):
        op.add_column("campaigns", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))
    if "campaign_contacts" in existing_tables:
        columns = _columns("campaign_contacts")
        for name, column_type in [
            ("salesforce_campaign_member_id", sa.String(30)),
            ("account_industry", sa.String(255)),
            ("email_sent_at", sa.DateTime(timezone=True)),
            ("call_attempted_at", sa.DateTime(timezone=True)),
            ("call_result", sa.Text()),
        ]:
            if name not in columns:
                op.add_column("campaign_contacts", sa.Column(name, column_type, nullable=True))
    if "email_send_logs" in existing_tables:
        columns = _columns("email_send_logs")
        if "attempt_key" not in columns:
            op.add_column("email_send_logs", sa.Column("attempt_key", sa.String(80), nullable=True))
        if "campaign_run_id" not in columns:
            op.add_column("email_send_logs", sa.Column("campaign_run_id", sa.String(36), nullable=True))
        indexes = {item["name"] for item in inspect(op.get_bind()).get_indexes("email_send_logs")}
        if "ix_email_send_logs_attempt_key" not in indexes:
            op.create_index("ix_email_send_logs_attempt_key", "email_send_logs", ["attempt_key"], unique=True)

def downgrade():
    # Preserve send evidence and cadence history on rollback.
    pass
