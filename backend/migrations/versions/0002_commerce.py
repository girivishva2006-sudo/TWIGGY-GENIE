"""Commerce tables and order history."""
from alembic import op
import sqlalchemy as sa

revision = "0002_commerce"
down_revision = "0001_accounts"


def upgrade():
    op.create_table('restaurants',
        sa.Column('id', sa.String(length=4), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('city', sa.String(), nullable=False),
        sa.Column('cuisine', sa.String(), nullable=False),
        sa.Column('description', sa.String(), nullable=False),
        sa.Column('lat', sa.Float(), nullable=False),
        sa.Column('lng', sa.Float(), nullable=False),
        sa.Column('rating', sa.Float(), nullable=False),
        sa.Column('open_hours', sa.String(), nullable=False),
        sa.Column('is_open', sa.Boolean(), nullable=False),
        sa.Column('price_band', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint('lat BETWEEN -90 AND 90 AND lng BETWEEN -180 AND 180'),
        sa.CheckConstraint('rating BETWEEN 0 AND 5 AND price_band BETWEEN 1 AND 4'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_restaurants_city'), 'restaurants', ['city'], unique=False)
    op.create_index(op.f('ix_restaurants_cuisine'), 'restaurants', ['cuisine'], unique=False)
    op.create_table('carts',
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
        sa.PrimaryKeyConstraint('user_id')
    )
    op.create_table('dishes',
        sa.Column('id', sa.String(length=5), nullable=False),
        sa.Column('restaurant_id', sa.String(length=4), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('veg_type', sa.String(), nullable=False),
        sa.Column('jain_friendly', sa.Boolean(), nullable=False),
        sa.Column('spice_level', sa.Integer(), nullable=False),
        sa.Column('allergens', sa.JSON(), nullable=False),
        sa.Column('price', sa.Integer(), nullable=False),
        sa.Column('prep_minutes', sa.Integer(), nullable=False),
        sa.Column('rating', sa.Float(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("veg_type IN ('veg','egg','nonveg')"),
        sa.CheckConstraint('price > 0 AND prep_minutes > 0'),
        sa.CheckConstraint('spice_level BETWEEN 0 AND 5 AND rating BETWEEN 0 AND 5'),
        sa.ForeignKeyConstraint(['restaurant_id'], ['restaurants.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_dishes_restaurant_id'), 'dishes', ['restaurant_id'], unique=False)
    op.create_table('cart_items',
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('dish_id', sa.String(length=5), nullable=False),
        sa.Column('quantity', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint('quantity BETWEEN 1 AND 50'),
        sa.ForeignKeyConstraint(['dish_id'], ['dishes.id'], ),
        sa.ForeignKeyConstraint(['user_id'], ['carts.user_id'], ),
        sa.PrimaryKeyConstraint('user_id', 'dish_id')
    )
    op.create_table('order_confirmations',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('address_id', sa.Uuid(), nullable=True),
        sa.Column('fingerprint', sa.String(length=64), nullable=False),
        sa.Column('max_total', sa.Integer(), nullable=True),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('active', sa.Boolean(), nullable=False),
        sa.Column('high_verified', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(['address_id'], ['addresses.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_order_confirmations_user_id'), 'order_confirmations', ['user_id'], unique=False)
    op.create_table('orders',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('confirmation_id', sa.Uuid(), nullable=False),
        sa.Column('restaurant_id', sa.String(length=4), nullable=False),
        sa.Column('restaurant_name', sa.String(), nullable=False),
        sa.Column('delivery', sa.JSON(), nullable=False),
        sa.Column('total', sa.Integer(), nullable=False),
        sa.Column('eta_minutes', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint('total > 0 AND eta_minutes > 0'),
        sa.ForeignKeyConstraint(['confirmation_id'], ['order_confirmations.id'], ),
        sa.ForeignKeyConstraint(['restaurant_id'], ['restaurants.id'], ),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('confirmation_id')
    )
    op.create_index(op.f('ix_orders_user_id'), 'orders', ['user_id'], unique=False)
    op.create_table('order_items',
        sa.Column('order_id', sa.Uuid(), nullable=False),
        sa.Column('dish_id', sa.String(length=5), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('quantity', sa.Integer(), nullable=False),
        sa.Column('price', sa.Integer(), nullable=False),
        sa.CheckConstraint('quantity BETWEEN 1 AND 50 AND price > 0'),
        sa.ForeignKeyConstraint(['dish_id'], ['dishes.id'], ),
        sa.ForeignKeyConstraint(['order_id'], ['orders.id'], ),
        sa.PrimaryKeyConstraint('order_id', 'dish_id')
    )
    op.create_table('order_status_history',
        sa.Column('order_id', sa.Uuid(), nullable=False),
        sa.Column('status', sa.String(), nullable=False),
        sa.Column('sequence', sa.Integer(), nullable=False),
        sa.Column('at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('PLACED','ACCEPTED','PREPARING','OUT_FOR_DELIVERY','DELIVERED','CANCELLED')"),
        sa.ForeignKeyConstraint(['order_id'], ['orders.id'], ),
        sa.PrimaryKeyConstraint('order_id', 'status'),
        sa.UniqueConstraint('order_id', 'sequence')
    )


def downgrade():
    op.drop_table('order_status_history')
    op.drop_table('order_items')
    op.drop_index(op.f('ix_orders_user_id'), table_name='orders')
    op.drop_table('orders')
    op.drop_index(op.f('ix_order_confirmations_user_id'), table_name='order_confirmations')
    op.drop_table('order_confirmations')
    op.drop_table('cart_items')
    op.drop_index(op.f('ix_dishes_restaurant_id'), table_name='dishes')
    op.drop_table('dishes')
    op.drop_table('carts')
    op.drop_index(op.f('ix_restaurants_cuisine'), table_name='restaurants')
    op.drop_index(op.f('ix_restaurants_city'), table_name='restaurants')
    op.drop_table('restaurants')
