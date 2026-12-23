"""Persist Salesforce Campaign create fields on local campaigns."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0004_salesforce_campaign_fields"
down_revision = "0003_contact_account_industry"
branch_labels = None
depends_on = None


def upgrade():
    columns = {item["name"] for item in inspect(op.get_bind()).get_columns("campaigns")}
    if "salesforce_fields" not in columns:
        op.add_column("campaigns", sa.Column("salesforce_fields", sa.JSON(), nullable=False, server_default=sa.text("'{}'")))


def downgrade():
    columns = {item["name"] for item in inspect(op.get_bind()).get_columns("campaigns")}
    if "salesforce_fields" in columns:
        op.drop_column("campaigns", "salesforce_fields")
