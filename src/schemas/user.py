from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from src.schemas.auth import DietType


class UserProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str | None = None
    full_name: str = ""
    city: str
    address: str = ""
    lat: float | None = None
    lng: float | None = None
    diet: DietType
    allergens: list[str] = Field(default_factory=list)
    budget: int
    is_eval: bool = False
    created_at: datetime


class UserProfileUpdateRequest(BaseModel):
    full_name: str | None = Field(default=None, max_length=150)
    city: str | None = Field(default=None, max_length=100)
    address: str | None = Field(default=None, max_length=500)
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lng: float | None = Field(default=None, ge=-180.0, le=180.0)
    diet: DietType | None = None
    allergens: list[str] | None = None
    budget: int | None = Field(default=None, ge=0)
