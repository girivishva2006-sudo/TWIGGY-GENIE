"""Owner-scoped address operations shared by REST and MCP."""
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models.user import Address, User
from ..schemas.accounts import AddressCreate
from .cart import invalidate, lock_owner
from .catalog import CENTERS, CommerceError, city_key


def list_addresses(db: Session, user: User):
    return db.scalars(select(Address).where(Address.user_id == user.id).order_by(Address.id)).all()


def add_address(db: Session, user: User, data: AddressCreate):
    lock_owner(db, user.id)
    invalidate(db, user.id)
    address = Address(user_id=user.id, **data.model_dump())
    db.add(address)
    db.commit()
    return address


def preview_destination(db: Session, user: User, address_id: UUID | None) -> UUID:
    if address_id is not None:
        return address_id  # Checkout verifies ownership before issuing any confirmation.
    user = lock_owner(db, user.id)
    saved = list_addresses(db, user)
    if len(saved) > 1:
        raise CommerceError("address_ambiguous", "Call list_addresses and ask which address_id to use")
    if saved:
        return saved[0].id
    center = CENTERS.get(city_key(user.city))
    if not user.is_eval or not center:
        raise CommerceError("address_required", "Ask for a delivery address and call add_address")
    # Flush only: a failed preview rolls back the synthetic destination too.
    address = Address(user_id=user.id, city=user.city, latitude=center[0], longitude=center[1],
                      address=f"Synthetic evaluation address: {user.city} city center")
    db.add(address)
    db.flush()
    return address.id
