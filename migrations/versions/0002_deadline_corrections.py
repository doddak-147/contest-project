"""Keep verified deadlines separate from source values and record effective changes."""

from alembic import op
import sqlalchemy as sa

revision = "0002_deadline_corrections"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("contests", sa.Column("corrected_deadline", sa.String(10), nullable=True))
    op.add_column("contests", sa.Column("deadline_evidence_url", sa.Text(), nullable=True))
    changes = op.create_table(
        "deadline_changes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("contest_id", sa.String(160), sa.ForeignKey("contests.id"), nullable=False),
        sa.Column("before", sa.String(10), nullable=False),
        sa.Column("after", sa.String(10), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("detected_at", sa.String(32), nullable=False),
    )
    op.create_index("ix_deadline_changes_contest_time", "deadline_changes", ["contest_id", "detected_at"])
    previous = sa.table("contest_changes", sa.column("contest_id"), sa.column("kind"),
                        sa.column("changes", sa.JSON()), sa.column("detected_at"))
    before = previous.c.changes["deadline"]["before"].as_string()
    after = previous.c.changes["deadline"]["after"].as_string()
    op.execute(changes.insert().from_select(
        ["contest_id", "before", "after", "kind", "detected_at"],
        sa.select(previous.c.contest_id, before, after, sa.literal("source"), previous.c.detected_at)
        .where(previous.c.kind == "updated", before != "", after != "", before != after),
    ))


def downgrade():
    op.drop_index("ix_deadline_changes_contest_time", table_name="deadline_changes")
    op.drop_table("deadline_changes")
    op.drop_column("contests", "deadline_evidence_url")
    op.drop_column("contests", "corrected_deadline")
