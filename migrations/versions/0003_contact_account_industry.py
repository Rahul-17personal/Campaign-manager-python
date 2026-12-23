"""Add Account industry context to existing campaign contacts."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0003_contact_account_industry"
down_revision = "0002_campaign_lifecycle_fields"
branch_labels = None
depends_on = None

def upgrade():
    columns = {item["name"] for item in inspect(op.get_bind()).get_columns("campaign_contacts")}
    if "account_industry" not in columns:
        op.add_column("campaign_contacts", sa.Column("account_industry", sa.String(255), nullable=True))

def downgrade():
    columns = {item["name"] for item in inspect(op.get_bind()).get_columns("campaign_contacts")}
    if "account_industry" in columns:
        op.drop_column("campaign_contacts", "account_industry")
