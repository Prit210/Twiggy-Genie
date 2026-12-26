from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from src.api.deps import get_current_user, get_db
from src.models import User
from src.schemas.user import UserProfileResponse, UserProfileUpdateRequest
from src.services.geo import get_city_center

router = APIRouter(prefix="/api/users", tags=["users"])


@router.get("/profile", response_model=UserProfileResponse)
def get_profile(
    current_user: User = Depends(get_current_user),
) -> UserProfileResponse:
    return UserProfileResponse.model_validate(current_user)


@router.patch("/profile", response_model=UserProfileResponse)
def update_profile(
    payload: UserProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserProfileResponse:
    updates = payload.model_dump(exclude_unset=True)

    if "full_name" in updates and updates["full_name"] is not None:
        current_user.full_name = updates["full_name"].strip()
    if "city" in updates and updates["city"] is not None:
        current_user.city = updates["city"].strip()
        if "lat" not in updates and "lng" not in updates:
            current_user.lat, current_user.lng = get_city_center(current_user.city)
    if "address" in updates and updates["address"] is not None:
        current_user.address = updates["address"].strip()
    if "lat" in updates:
        current_user.lat = updates["lat"]
    if "lng" in updates:
        current_user.lng = updates["lng"]
    if "diet" in updates and updates["diet"] is not None:
        current_user.diet = updates["diet"]
    if "allergens" in updates and updates["allergens"] is not None:
        current_user.allergens = [
            a.strip().lower() for a in updates["allergens"] if a.strip()
        ]
    if "budget" in updates and updates["budget"] is not None:
        current_user.budget = updates["budget"]

    db.add(current_user)
    db.commit()
    db.refresh(current_user)
    return UserProfileResponse.model_validate(current_user)
