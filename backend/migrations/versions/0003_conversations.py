"""Owner-scoped Genie conversations and ordered visible messages."""
import sqlalchemy as sa
from alembic import op

revision = "0003_conversations"
down_revision = "0002_commerce"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "conversations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(100), nullable=False),
        sa.Column("state", sa.JSON(), nullable=False),
        sa.Column("turn_id", sa.Uuid()),
        sa.Column("reserved_until", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_conversation_owner_recent", "conversations", ["user_id", "updated_at", "id"])
    op.create_table(
        "conversation_messages",
        sa.Column("conversation_id", sa.Uuid(), sa.ForeignKey("conversations.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("sequence", sa.Integer(), primary_key=True),
        sa.Column("role", sa.String(9), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("role IN ('user', 'assistant')", name="message_role"),
        sa.CheckConstraint("sequence > 0", name="message_sequence"),
    )


def downgrade():
    op.drop_table("conversation_messages")
    op.drop_table("conversations")
