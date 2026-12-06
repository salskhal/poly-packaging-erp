"""durable goods-receipt operation key (risk R21)

Idempotency records expire (7 days by default). Each application goods receipt
now keeps the Idempotency-Key it was posted with, unique per purchase order and
posting clerk (idempotency keys are scoped per user),
so a retried posting is refused even after its idempotency record is gone.
Imported/historical receipts keep NULL (PostgreSQL allows many NULLs).

Revision ID: 0004
Revises: 0003
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0004"
down_revision: Union[str, None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("goods_receipts",
                  sa.Column("operation_key", sa.String(length=100), nullable=True))
    op.create_unique_constraint("uq_goods_receipts_po_operation_key", "goods_receipts",
                                ["po_id", "received_by", "operation_key"])


def downgrade() -> None:
    op.drop_constraint("uq_goods_receipts_po_operation_key", "goods_receipts", type_="unique")
    op.drop_column("goods_receipts", "operation_key")
