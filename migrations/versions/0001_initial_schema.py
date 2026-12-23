"""Create missing Campaign Manager tables for existing installs and fresh databases."""

from alembic import op
from app.db import Base
from app import models  # noqa: F401

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None

def upgrade():
    Base.metadata.create_all(bind=op.get_bind(), checkfirst=True)

def downgrade():
    # Baseline downgrade is intentionally non-destructive.
    pass
