from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictBool, model_validator

from .accounts import Allergens, Budget, City, Diet, Input, Latitude, Longitude, clean

Quantity = Annotated[int, Field(strict=True, ge=1, le=50)]
DishID = Annotated[str, Field(pattern=r"^D[0-9]{4}$")]
RestaurantID = Annotated[str, Field(pattern=r"^R[0-9]{3}$")]
Text = Annotated[str, Field(pattern=r"\S")]
Rating = Annotated[float, Field(ge=0, le=5)]
Spice = Annotated[int, Field(ge=0, le=5)]


class Source(Input):
    model_config = ConfigDict(strict=True, from_attributes=True)


class RestaurantData(Source):
    id: RestaurantID
    name: Text
    city: City
    cuisine: Text
    description: Text
    lat: Latitude
    lng: Longitude
    rating: Rating
    open_hours: Text
    is_open: bool
    price_band: int = Field(ge=1, le=4)


class DishData(Source):
    id: DishID
    restaurant_id: RestaurantID
    name: Text
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: Spice
    allergens: Allergens
    price: Budget
    prep_minutes: int = Field(gt=0)
    rating: Rating


SearchText = Annotated[str, Field(max_length=256), AfterValidator(clean)]


class Filters(Input):
    city: City | None = None
    name: SearchText | None = None
    cuisine: SearchText | None = None
    diet: Diet | None = None
    allergens: Allergens = Field(default_factory=list)
    min_price: int = Field(default=0, ge=0)
    max_price: int | None = Field(default=None, gt=0)
    min_rating: Rating = 0
    spice_level: Spice | None = None
    is_open: bool | None = None
    max_eta: int | None = Field(default=None, gt=0)
    address_id: UUID | None = None

    @model_validator(mode="after")
    def price_range(self):
        if self.max_price is not None and self.min_price > self.max_price:
            raise ValueError("Inverted price range")
        return self


class RestaurantResult(RestaurantData):
    eta_minutes: int


class MenuItem(DishData):
    eta_minutes: int


class Change(Input):
    quantity: Quantity


class Add(Change):
    dish_id: DishID


class Line(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    dish_id: str
    name: str
    price: int
    quantity: int


class Basket(BaseModel):
    items: list[Line]
    subtotal: int
    total: int
    restaurant_id: str | None


class Delivery(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    address: str
    city: str
    latitude: float | None
    longitude: float | None


class PreviewRequest(Input):
    address_id: UUID
    max_total: Budget | None = None


class Confirm(Input):
    confirmation_id: UUID


class Placement(Confirm):
    override_budget: StrictBool = False


class Preview(Basket):
    restaurant: RestaurantData
    delivery: Delivery
    eta_minutes: int
    warnings: list[str]
    max_total: int | None
    confirmation_id: UUID
    expires_at: datetime
    requires_high_confirmation: bool


class Event(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    status: str
    at: datetime


class OrderView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    restaurant_id: str
    restaurant_name: str
    delivery: Delivery
    items: list[Line]
    total: int
    eta_minutes: int
    status: str
    history: list[Event]
