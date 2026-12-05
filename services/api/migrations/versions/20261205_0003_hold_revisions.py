"""hold revisions for BR07 release authority (risk R20)

A hold review releases only the hold state that was reviewed. ``hold_revision``
on customers, products and sales orders is incremented by a database trigger
every time the row ENTERS status 'On Hold', so removing and re-applying an
identical hold produces a new revision, whichever code path made the change.
The trigger also ignores any client-supplied value for the column.

Revision ID: 0003
Revises: 0002
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ("customers", "products", "sales_orders")


def upgrade() -> None:
    for table in TABLES:
        op.add_column(table, sa.Column("hold_revision", sa.Integer(), server_default="1",
                                       nullable=False))
    op.add_column("sales_orders",
                  sa.Column("hold_reviewed_snapshot", sa.String(length=200), nullable=True))
    op.execute("""
        CREATE OR REPLACE FUNCTION pp_track_hold_revision() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF NEW.status = 'On Hold' AND OLD.status IS DISTINCT FROM 'On Hold' THEN
            NEW.hold_revision := OLD.hold_revision + 1;
          ELSE
            NEW.hold_revision := OLD.hold_revision;
          END IF;
          RETURN NEW;
        END $$
    """)
    for table in TABLES:
        op.execute(f"CREATE TRIGGER trg_{table}_hold_revision BEFORE UPDATE ON {table} "
                   "FOR EACH ROW EXECUTE FUNCTION pp_track_hold_revision()")


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_hold_revision ON {table}")
    op.execute("DROP FUNCTION IF EXISTS pp_track_hold_revision()")
    op.drop_column("sales_orders", "hold_reviewed_snapshot")
    for table in TABLES:
        op.drop_column(table, "hold_revision")
