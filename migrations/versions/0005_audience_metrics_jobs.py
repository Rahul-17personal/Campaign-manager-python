"""Persist audience metrics job state for reliable polling across web workers."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0005_audience_metrics_jobs"
down_revision = "0004_salesforce_campaign_fields"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = inspect(bind)
    tables = set(inspector.get_table_names())

    # The 0001 baseline migration uses current Base.metadata.create_all().
    # On a fresh install that baseline may already create this new model table,
    # while an existing installation at 0004 still needs the table added here.
    if "audience_metrics_jobs" not in tables:
        op.create_table(
            "audience_metrics_jobs",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="queued"),
            sa.Column("processed_contacts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("total_contacts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("progress_percent", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("summary", sa.JSON(), nullable=True),
            sa.Column("error", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )

    existing_indexes = {
        item["name"] for item in inspect(bind).get_indexes("audience_metrics_jobs")
    }
    expected_indexes = {
        "ix_audience_metrics_jobs_user_id": ["user_id"],
        "ix_audience_metrics_jobs_status": ["status"],
        "ix_audience_metrics_jobs_created_at": ["created_at"],
        "ix_audience_metrics_jobs_user_created": ["user_id", "created_at"],
    }
    for index_name, columns in expected_indexes.items():
        if index_name not in existing_indexes:
            op.create_index(index_name, "audience_metrics_jobs", columns)


def downgrade():
    bind = op.get_bind()
    inspector = inspect(bind)
    if "audience_metrics_jobs" not in set(inspector.get_table_names()):
        return
    existing_indexes = {
        item["name"] for item in inspector.get_indexes("audience_metrics_jobs")
    }
    for index_name in (
        "ix_audience_metrics_jobs_user_created",
        "ix_audience_metrics_jobs_created_at",
        "ix_audience_metrics_jobs_status",
        "ix_audience_metrics_jobs_user_id",
    ):
        if index_name in existing_indexes:
            op.drop_index(index_name, table_name="audience_metrics_jobs")
    op.drop_table("audience_metrics_jobs")
