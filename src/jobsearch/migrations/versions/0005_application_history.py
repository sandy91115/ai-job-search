"""Append-only application outcomes and follow-up history."""

import sqlalchemy as sa
from alembic import op

revision = "0005_application_history"
down_revision = "0004_job_evaluations"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("applications", sa.Column("channel", sa.String(50), nullable=True))
    op.add_column("applications", sa.Column("contact_person", sa.String(200), nullable=True))
    op.create_table(
        "application_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "application_id",
            sa.String(36),
            sa.ForeignKey("applications.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("event_type", sa.String(30), nullable=False),
        sa.Column("old_status", sa.String(20)),
        sa.Column("new_status", sa.String(20)),
        sa.Column("stage", sa.String(80)),
        sa.Column("scheduled_at", sa.DateTime()),
        sa.Column("event_date", sa.Date(), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_application_events_application_id", "application_events", ["application_id"]
    )
    op.create_index("ix_application_events_event_type", "application_events", ["event_type"])
    op.create_index(
        "ix_application_events_application_created",
        "application_events",
        ["application_id", "created_at"],
    )


def downgrade():
    op.drop_index("ix_application_events_application_created", table_name="application_events")
    op.drop_index("ix_application_events_event_type", table_name="application_events")
    op.drop_index("ix_application_events_application_id", table_name="application_events")
    op.drop_table("application_events")
    op.drop_column("applications", "contact_person")
    op.drop_column("applications", "channel")
