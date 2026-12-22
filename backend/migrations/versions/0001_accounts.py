"""Create users with embedded profiles and owned delivery addresses."""
import sqlalchemy as sa
from alembic import op

revision = "0001_accounts"
down_revision = None


def timestamps():
    return [
        sa.Column(key, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)
        for key in ("created_at", "updated_at")
    ]


def upgrade():
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("email", sa.String(254), unique=True),
        sa.Column("password_hash", sa.String()),
        sa.Column("is_eval", sa.Boolean(), nullable=False),
        sa.Column("city", sa.String(80), nullable=False),
        sa.Column("diet", sa.String(12), nullable=False),
        sa.Column("allergens", sa.JSON(), nullable=False),
        sa.Column("budget", sa.Integer()),
        *timestamps(),
        sa.CheckConstraint("diet IN ('veg','jain','eggetarian','nonveg')", name="valid_diet"),
        sa.CheckConstraint("budget > 0", name="positive_budget"),
        sa.CheckConstraint("length(trim(name)) > 0 AND length(trim(city)) > 0", name="user_text"),
        sa.CheckConstraint(
            "(is_eval AND email IS NULL AND password_hash IS NULL) OR "
            "(NOT is_eval AND email IS NOT NULL AND email = lower(trim(email)) "
            "AND password_hash IS NOT NULL)", name="account_credentials",
        ),
    )
    op.create_table(
        "addresses",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("address", sa.String(500), nullable=False),
        sa.Column("city", sa.String(80), nullable=False),
        sa.Column("latitude", sa.Float()),
        sa.Column("longitude", sa.Float()),
        *timestamps(),
        sa.CheckConstraint("latitude BETWEEN -90 AND 90", name="valid_latitude"),
        sa.CheckConstraint("longitude BETWEEN -180 AND 180", name="valid_longitude"),
        sa.CheckConstraint("length(trim(address)) > 0 AND length(trim(city)) > 0", name="address_text"),
    )
    op.create_index("ix_addresses_user_id", "addresses", ["user_id"])


def downgrade():
    op.drop_table("addresses")
    op.drop_table("users")
