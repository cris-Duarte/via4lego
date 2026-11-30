"""Initial local inventory."""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "kits",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("set_code", sa.String()),
        sa.Column("set_name", sa.String()),
        sa.Column("created_at", sa.String(), nullable=False),
    )
    for table in ("kit_expected_parts", "inventory_items"):
        op.create_table(
            table,
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("kit_id", sa.String(), sa.ForeignKey("kits.id"), nullable=False),
            sa.Column("number", sa.String(), nullable=False),
            sa.Column("color_id", sa.Integer(), nullable=False),
            sa.Column("quantity", sa.Integer(), nullable=False),
            sa.Column("part_json", sa.String(), nullable=False),
            sa.UniqueConstraint("kit_id", "number", "color_id"),
        )
        op.create_index(f"ix_{table}_kit_id", table, ["kit_id"])
    op.create_table(
        "scan_batches",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("kit_id", sa.String(), sa.ForeignKey("kits.id"), nullable=False),
        sa.Column("capture_json", sa.String(), nullable=False),
        sa.Column("review_json", sa.String()),
        sa.Column("accepted", sa.Integer()),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("confirmed_at", sa.String()),
    )
    op.create_index("ix_scan_batches_kit_id", "scan_batches", ["kit_id"])
    op.create_table(
        "item_evidence_crops",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("batch_id", sa.String(), sa.ForeignKey("scan_batches.id"), nullable=False),
        sa.Column("item_id", sa.Integer(), sa.ForeignKey("inventory_items.id"), nullable=False),
        sa.Column("detection_id", sa.String(), nullable=False),
        sa.Column("path", sa.String(), nullable=False),
        sa.UniqueConstraint("batch_id", "detection_id"),
    )
    for field in ("batch_id", "item_id"):
        op.create_index(f"ix_item_evidence_crops_{field}", "item_evidence_crops", [field])


def downgrade() -> None:
    for table in (
        "item_evidence_crops",
        "scan_batches",
        "inventory_items",
        "kit_expected_parts",
        "kits",
    ):
        op.drop_table(table)
