from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

VegType = Literal["veg", "egg", "nonveg"]
OrderStatus = Literal[
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
    "CANCELLED",
]


class RestaurantSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    city: str
    cuisine: str
    untrusted_description: str = ""
    lat: float
    lng: float
    rating: float = Field(ge=0.0, le=5.0)
    open_hours: str
    is_open: bool = True
    price_band: int = Field(ge=1, le=4)
    distance_km: float | None = None
    eta_minutes: int | None = None


class DishSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    restaurant_id: str
    name: str
    veg_type: VegType
    jain_friendly: bool = False
    spice_level: int = Field(ge=0, le=5)
    allergens: list[str] = Field(default_factory=list)
    price: int = Field(ge=0)
    prep_minutes: int = Field(ge=0)
    rating: float = Field(ge=0.0, le=5.0)
    diet_safe: bool = True
    allergen_safe: bool = True
    safety_note: str | None = None


class SearchFilters(BaseModel):
    city: str | None = None
    cuisine: str | None = None
    query: str | None = None
    max_price: int | None = Field(default=None, ge=0)
    min_rating: float | None = Field(default=None, ge=0.0, le=5.0)
    max_eta_minutes: int | None = Field(default=None, ge=1)
    max_spice_level: int | None = Field(default=None, ge=0, le=5)
    min_spice_level: int | None = Field(default=None, ge=0, le=5)
    open_only: bool = True
    respect_profile: bool = True
    limit: int = Field(default=20, ge=1, le=100)


class CartItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: str
    restaurant_id: str
    dish_id: str
    dish_name: str
    unit_price: int
    quantity: int
    line_total: int
    added_at: datetime


class CartResponse(BaseModel):
    user_id: str
    restaurant_id: str | None = None
    restaurant_name: str | None = None
    total_items: int
    subtotal: int
    delivery_fee: int = 0
    total_amount: int
    requires_high_value_confirm: bool = False
    items: list[CartItemOut]


class OrderPreviewResponse(BaseModel):
    confirmation_id: str
    restaurant_id: str
    restaurant_name: str
    items: list[CartItemOut]
    subtotal: int
    delivery_fee: int
    total_amount: int
    eta_minutes: int
    delivery_address: str = ""
    requires_high_value_confirm: bool = False
    expires_at: datetime


class PlaceOrderRequest(BaseModel):
    confirmation_id: str = Field(min_length=1, max_length=64)
    confirm_high_value: bool = False


class OrderItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    order_id: str
    dish_id: str
    dish_name: str
    unit_price: int
    quantity: int


class OrderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str
    restaurant_id: str
    restaurant_name: str = ""
    status: OrderStatus
    total_amount: int
    delivery_address: str = ""
    eta_minutes: int
    confirmation_id: str | None = None
    created_at: datetime
    updated_at: datetime
    cancelled_at: datetime | None = None
    items: list[OrderItemOut]


class OrderHistoryPageResponse(BaseModel):
    month: str
    month_label: str
    orders: list[OrderResponse]
    total_amount: int = 0
    total_orders: int = 0
    has_older: bool = False
    has_newer: bool = False
    prev_month: str | None = None
    next_month: str | None = None


class OrderStatusEvent(BaseModel):
    order_id: str
    status: OrderStatus
    eta_minutes: int
    updated_at: datetime
