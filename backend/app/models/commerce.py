from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import JSON, CheckConstraint, DateTime, Float, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .user import Base, Timestamped, User


class Restaurant(Timestamped, Base):
    __tablename__ = "restaurants"
    __table_args__ = (
        CheckConstraint("rating BETWEEN 0 AND 5 AND price_band BETWEEN 1 AND 4"),
        CheckConstraint("lat BETWEEN -90 AND 90 AND lng BETWEEN -180 AND 180"),
    )
    id: Mapped[str] = mapped_column(String(4), primary_key=True)
    name: Mapped[str]
    city: Mapped[str] = mapped_column(index=True)
    cuisine: Mapped[str] = mapped_column(index=True)
    description: Mapped[str]
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    rating: Mapped[float] = mapped_column(Float)
    open_hours: Mapped[str]
    is_open: Mapped[bool]
    price_band: Mapped[int]
    dishes: Mapped[list["Dish"]] = relationship(order_by="Dish.id")


class Dish(Timestamped, Base):
    __tablename__ = "dishes"
    __table_args__ = (
        CheckConstraint("veg_type IN ('veg','egg','nonveg')"),
        CheckConstraint("spice_level BETWEEN 0 AND 5 AND rating BETWEEN 0 AND 5"),
        CheckConstraint("price > 0 AND prep_minutes > 0"),
    )
    id: Mapped[str] = mapped_column(String(5), primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"), index=True)
    name: Mapped[str]
    veg_type: Mapped[str]
    jain_friendly: Mapped[bool]
    spice_level: Mapped[int]
    allergens: Mapped[list[str]] = mapped_column(JSON)
    price: Mapped[int]
    prep_minutes: Mapped[int]
    rating: Mapped[float] = mapped_column(Float)


class Cart(Timestamped, Base):
    __tablename__ = "carts"
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    owner: Mapped[User] = relationship()
    items: Mapped[list["CartItem"]] = relationship(
        cascade="all, delete-orphan", order_by="CartItem.dish_id"
    )


class CartItem(Timestamped, Base):
    __tablename__ = "cart_items"
    __table_args__ = (CheckConstraint("quantity BETWEEN 1 AND 50"),)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("carts.user_id"), primary_key=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    quantity: Mapped[int]
    dish: Mapped[Dish] = relationship(lazy="joined")


class Confirmation(Timestamped, Base):
    __tablename__ = "order_confirmations"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    address_id: Mapped[UUID | None] = mapped_column(ForeignKey("addresses.id", ondelete="SET NULL"))
    fingerprint: Mapped[str] = mapped_column(String(64))
    max_total: Mapped[int | None]
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    active: Mapped[bool] = mapped_column(default=True)
    high_verified: Mapped[bool] = mapped_column(default=False)


class Order(Timestamped, Base):
    __tablename__ = "orders"
    __table_args__ = (CheckConstraint("total > 0 AND eta_minutes > 0"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    owner: Mapped[User] = relationship()
    confirmation_id: Mapped[UUID] = mapped_column(ForeignKey("order_confirmations.id"), unique=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    restaurant_name: Mapped[str]
    delivery: Mapped[dict] = mapped_column(JSON)
    total: Mapped[int]
    eta_minutes: Mapped[int]
    items: Mapped[list["OrderItem"]] = relationship(order_by="OrderItem.dish_id")
    history: Mapped[list["StatusEvent"]] = relationship(order_by="StatusEvent.sequence")

    @property
    def status(self) -> str:
        return self.history[-1].status


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (CheckConstraint("quantity BETWEEN 1 AND 50 AND price > 0"),)
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id"), primary_key=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    name: Mapped[str]
    quantity: Mapped[int]
    price: Mapped[int]


class StatusEvent(Base):
    __tablename__ = "order_status_history"
    __table_args__ = (
        CheckConstraint("status IN ('PLACED','ACCEPTED','PREPARING','OUT_FOR_DELIVERY','DELIVERED','CANCELLED')"),
        UniqueConstraint("order_id", "sequence"),
    )
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id"), primary_key=True)
    status: Mapped[str] = mapped_column(primary_key=True)
    sequence: Mapped[int]
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
