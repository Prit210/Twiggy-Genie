from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from src.api.deps import get_current_user, get_db
from src.models import User
from src.schemas.commerce import CartResponse
from src.services import commerce
from src.services.guardrails import GuardrailViolationError

router = APIRouter(prefix="/api/cart", tags=["cart"])


class AddCartItemBody(BaseModel):
    dish_id: str = Field(min_length=1, max_length=16)
    quantity: int = Field(default=1, ge=1, le=50)


class UpdateCartItemBody(BaseModel):
    quantity: int = Field(ge=0, le=50)


@router.get("", response_model=CartResponse)
def get_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartResponse:
    return commerce.view_cart(db=db, user=current_user)


@router.post("/items", response_model=CartResponse, status_code=status.HTTP_201_CREATED)
def add_cart_item(
    payload: AddCartItemBody,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartResponse:
    try:
        return commerce.add_to_cart(
            db=db,
            user=current_user,
            dish_id=payload.dish_id,
            quantity=payload.quantity,
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except GuardrailViolationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.patch("/items/{dish_id}", response_model=CartResponse)
def update_cart_item(
    dish_id: str,
    payload: UpdateCartItemBody,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartResponse:
    try:
        return commerce.update_cart_item(
            db=db,
            user=current_user,
            dish_id=dish_id,
            quantity=payload.quantity,
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.delete("/items/{dish_id}", response_model=CartResponse)
def delete_cart_item(
    dish_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartResponse:
    try:
        return commerce.remove_cart_item(db=db, user=current_user, dish_id=dish_id)
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.delete("", response_model=CartResponse)
def clear_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartResponse:
    return commerce.clear_cart(db=db, user=current_user)
