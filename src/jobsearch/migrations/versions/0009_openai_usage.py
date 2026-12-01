"""Store token totals and optional estimates for returned OpenAI responses."""

import sqlalchemy as sa
from alembic import op

revision = "0009_openai_usage"
down_revision = "0008_legacy_tracker"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "openai_usage",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("model", sa.String(160), nullable=False),
        sa.Column("operation", sa.String(100), nullable=False),
        sa.Column("input_tokens", sa.BigInteger(), nullable=False),
        sa.Column("cached_input_tokens", sa.BigInteger(), nullable=False),
        sa.Column("output_tokens", sa.BigInteger(), nullable=False),
        sa.Column("estimated_usd", sa.Numeric(24, 12)),
        sa.Column("recorded_at", sa.DateTime(), nullable=False),
    )


def downgrade():
    op.drop_table("openai_usage")
