from typing import Literal

from pydantic import BaseModel, Field

DietType = Literal["veg", "jain", "eggetarian", "nonveg"]


class SignupRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=6, max_length=128)
    full_name: str = Field(default="", max_length=150)
    city: str = Field(default="Bengaluru", max_length=100)
    address: str = Field(default="", max_length=500)
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lng: float | None = Field(default=None, ge=-180.0, le=180.0)
    diet: DietType = "veg"
    allergens: list[str] = Field(default_factory=list)
    budget: int = Field(default=500, ge=0)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=128)


class AuthResponse(BaseModel):
    user_id: str
    email: str | None = None
    full_name: str = ""
    city: str
    diet: DietType
    allergens: list[str] = Field(default_factory=list)
    budget: int
    is_eval: bool = False
    message: str = "ok"


class EvalTokenRequest(BaseModel):
    diet: DietType = "veg"
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(default="Bengaluru", max_length=100)
    budget: int = Field(default=500, ge=0)


class EvalTokenResponse(BaseModel):
    token: str
