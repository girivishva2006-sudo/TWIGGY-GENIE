from typing import Annotated
from uuid import UUID

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.database import get_db, settings
from ..core.rate_limit import limiter, client_identity
from ..core.security import hasher, issue_token, token_subject, verify_password
from ..models.user import Address, User
from ..services import addresses as address_service
from ..services.cart import invalidate, lock_owner
from ..schemas.accounts import (
    AddressCreate, AddressOut, AddressPatch, Credentials, Evaluation, Patch,
    Profile, ProfilePatch, Signup, Token,
)

router = APIRouter(prefix="/api")
DB = Annotated[Session, Depends(get_db)]
Bearer = Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))]


def unauthorized() -> HTTPException:
    return HTTPException(401, "Invalid credentials", headers={"WWW-Authenticate": "Bearer"})


def current_user(request: Request, db: DB, bearer: Bearer) -> User:
    if not bearer or len(request.headers.getlist("authorization")) != 1:
        raise unauthorized()
    try:
        subject = token_subject(bearer.credentials)
    except (jwt.InvalidTokenError, ValueError, TypeError, AttributeError, OverflowError, RecursionError):
        raise unauthorized() from None
    user = db.get(User, subject)
    if user is None:
        raise unauthorized()
    return user


Current = Annotated[User, Depends(current_user)]


@router.post("/auth/signup", response_model=Token, status_code=201)
def signup(data: Signup, db: DB, request: Request):
    limiter.check("signup", client_identity(request), settings.signup_rpm)
    user = User(**data.model_dump(exclude={"password"}),
                password_hash=hasher.hash(data.password.get_secret_value()))
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if db.scalar(select(User.id).where(User.email == data.email)):
            raise HTTPException(409, "Email already registered") from None
        raise
    return Token(token=issue_token(user.id))


@router.post("/auth/login", response_model=Token)
def login(data: Credentials, db: DB, request: Request):
    limiter.check("login", client_identity(request), settings.login_rpm)
    user = db.scalar(select(User).where(User.email == data.email, User.is_eval.is_(False)))
    if not verify_password(user.password_hash if user else None, data.password.get_secret_value()):
        raise unauthorized()
    return Token(token=issue_token(user.id))


@router.post("/eval/token", response_model=Token)
def evaluate(data: Evaluation, db: DB, request: Request):
    limiter.check("eval_token", client_identity(request), settings.eval_token_rpm)
    user = User(**data.model_dump(), is_eval=True, name="Evaluation")
    db.add(user)
    db.commit()
    return Token(token=issue_token(user.id))


@router.get("/auth/me", response_model=Profile)
@router.get("/profile", response_model=Profile)
def profile(user: Current):
    return user


def update(db: Session, record: User | Address, changes: Patch):
    owner_id = record.id if isinstance(record, User) else record.user_id
    lock_owner(db, owner_id)
    if isinstance(record, Address) and not db.get(Address, record.id, populate_existing=True):
        raise HTTPException(404, "Address not found")
    invalidate(db, owner_id)
    for key, value in changes.model_dump(exclude_unset=True).items():
        setattr(record, key, value)
    db.commit()
    db.refresh(record)
    return record


@router.patch("/profile", response_model=Profile)
def edit_profile(user: Current, data: ProfilePatch, db: DB):
    return update(db, user, data)


@router.get("/addresses", response_model=list[AddressOut])
def addresses(user: Current, db: DB):
    return address_service.list_addresses(db, user)


@router.post("/addresses", response_model=AddressOut, status_code=201)
def add_address(user: Current, data: AddressCreate, db: DB):
    return address_service.add_address(db, user, data)


def owned_address(address_id: UUID, user: Current, db: DB) -> Address:
    address = db.scalar(select(Address).where(Address.id == address_id, Address.user_id == user.id))
    if address is None:
        raise HTTPException(404, "Address not found")
    return address


Owned = Annotated[Address, Depends(owned_address)]


@router.patch("/addresses/{address_id}", response_model=AddressOut)
def edit_address(address: Owned, data: AddressPatch, db: DB):
    return update(db, address, data)


@router.delete("/addresses/{address_id}", status_code=204)
def delete_address(address: Owned, db: DB):
    lock_owner(db, address.user_id)
    invalidate(db, address.user_id)
    db.delete(address)
    db.commit()
