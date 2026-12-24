"""Persist audience metrics job state for reliable polling across web workers."""

from alembic import op
import sqlalchemy as sa

revision = "0005_audience_metrics_jobs"
down_revision = "0004_salesforce_campaign_fields"
branch_labels = None
depends_on = None


def upgrade():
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
    op.create_index("ix_audience_metrics_jobs_user_id", "audience_metrics_jobs", ["user_id"])
    op.create_index("ix_audience_metrics_jobs_status", "audience_metrics_jobs", ["status"])
    op.create_index("ix_audience_metrics_jobs_created_at", "audience_metrics_jobs", ["created_at"])
    op.create_index(
        "ix_audience_metrics_jobs_user_created",
        "audience_metrics_jobs",
        ["user_id", "created_at"],
    )


def downgrade():
    op.drop_index("ix_audience_metrics_jobs_user_created", table_name="audience_metrics_jobs")
    op.drop_index("ix_audience_metrics_jobs_created_at", table_name="audience_metrics_jobs")
    op.drop_index("ix_audience_metrics_jobs_status", table_name="audience_metrics_jobs")
    op.drop_index("ix_audience_metrics_jobs_user_id", table_name="audience_metrics_jobs")
    op.drop_table("audience_metrics_jobs")
