from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AfterValidator, BaseModel, ConfigDict, EmailStr, Field, SecretStr,
    StringConstraints, field_validator, model_validator,
)


def clean(value: str) -> str:
    if not value.isprintable():
        raise ValueError("Invalid characters")
    return value


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100), AfterValidator(clean)]
City = Annotated[str, StringConstraints(strip_whitespace=True, max_length=80,
                 pattern=r"^[\p{L}][\p{L}\p{M} .'-]+$"), AfterValidator(clean)]
Street = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500), AfterValidator(clean)]
Diet = Literal["veg", "jain", "eggetarian", "nonveg"]
Allergen = Literal["peanut", "tree_nut", "dairy", "gluten", "soy", "egg", "shellfish"]
Budget = Annotated[int, Field(strict=True, gt=0, le=2147483647)]
Latitude = Annotated[float, Field(strict=True, ge=-90, le=90)]
Longitude = Annotated[float, Field(strict=True, ge=-180, le=180)]


def distinct(values: list[str]) -> list[str]:
    if len(values) != len(set(values)):
        raise ValueError("Duplicate allergen")
    return values


Allergens = Annotated[list[Allergen], Field(max_length=7), AfterValidator(distinct)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Credentials(Input):
    email: EmailStr
    password: SecretStr = Field(min_length=1, max_length=256)

    @field_validator("email")
    @classmethod
    def normalize(cls, email: str) -> str:
        return email.lower()


class Evaluation(Input):
    city: City
    diet: Diet
    allergens: Allergens = Field(default_factory=list)
    budget: Budget | None = None


class Signup(Credentials, Evaluation):
    password: SecretStr = Field(min_length=8, max_length=256)
    name: Name


class Patch(Input):
    @model_validator(mode="after")
    def validate_edits(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("No changes supplied")
        for key in self.model_fields_set - {"budget", "latitude", "longitude"}:
            if getattr(self, key) is None:
                raise ValueError("Cannot clear required field")
        return self


class ProfilePatch(Patch):
    name: Name | None = None
    city: City | None = None
    diet: Diet | None = None
    allergens: Allergens | None = None
    budget: Budget | None = None


class AddressCreate(Input):
    address: Street
    city: City
    latitude: Latitude | None = None
    longitude: Longitude | None = None


class AddressPatch(Patch):
    address: Street | None = None
    city: City | None = None
    latitude: Latitude | None = None
    longitude: Longitude | None = None


class Record(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    created_at: datetime
    updated_at: datetime


class Profile(Record):
    name: str
    email: str | None
    is_eval: bool
    city: str
    diet: Diet
    allergens: Allergens
    budget: int | None


class AddressOut(Record):
    address: str
    city: str
    latitude: float | None
    longitude: float | None


class Token(BaseModel):
    token: str
