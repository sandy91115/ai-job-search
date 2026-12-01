"""Preserve imported legacy tracker rows and their application links."""

import sqlalchemy as sa
from alembic import op

revision = "0008_legacy_tracker"
down_revision = "0007_interview_preparation"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "legacy_tracker_entries",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "candidate_id",
            sa.String(36),
            sa.ForeignKey("candidates.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "application_id",
            sa.String(36),
            sa.ForeignKey("applications.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("row_key", sa.String(64), nullable=False),
        sa.Column("fields", sa.JSON(), nullable=False),
        sa.UniqueConstraint("candidate_id", "row_key", name="uq_legacy_tracker_candidate_row"),
    )
    op.create_index(
        "ix_legacy_tracker_entries_application_id", "legacy_tracker_entries", ["application_id"]
    )


def downgrade():
    op.drop_table("legacy_tracker_entries")
