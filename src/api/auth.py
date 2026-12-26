from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.api.deps import get_db
from src.config import settings
from src.models import User
from src.schemas.auth import (
    AuthResponse,
    EvalTokenRequest,
    EvalTokenResponse,
    LoginRequest,
    SignupRequest,
)
from src.services.geo import get_city_center
from src.services.security import create_access_token, hash_password, verify_password

router = APIRouter(prefix="/api", tags=["auth"])


def _set_auth_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=settings.auth_cookie_name,
        value=token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.jwt_expire_minutes * 60,
        path="/",
    )


def _to_auth_response(user: User, message: str) -> AuthResponse:
    return AuthResponse(
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        city=user.city,
        diet=user.diet,  # type: ignore[arg-type]
        allergens=list(user.allergens or []),
        budget=user.budget,
        is_eval=user.is_eval,
        message=message,
    )


@router.post(
    "/auth/signup",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
)
def signup(
    payload: SignupRequest,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthResponse:
    normalized_email = payload.email.strip().lower()
    existing = db.scalar(select(User).where(User.email == normalized_email))
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    lat, lng = payload.lat, payload.lng
    if lat is None or lng is None:
        lat, lng = get_city_center(payload.city)

    user = User(
        email=normalized_email,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name.strip(),
        city=payload.city.strip(),
        address=payload.address.strip(),
        lat=lat,
        lng=lng,
        diet=payload.diet,
        allergens=[a.strip().lower() for a in payload.allergens if a.strip()],
        budget=payload.budget,
        is_eval=False,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    token = create_access_token(user_id=user.id, is_eval=False)
    _set_auth_cookie(response, token)
    return _to_auth_response(user, "Account created.")


@router.post("/auth/login", response_model=AuthResponse)
def login(
    payload: LoginRequest,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthResponse:
    normalized_email = payload.email.strip().lower()
    user = db.scalar(select(User).where(User.email == normalized_email))
    if not user or not user.password_hash or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    token = create_access_token(user_id=user.id, is_eval=user.is_eval)
    _set_auth_cookie(response, token)
    return _to_auth_response(user, "Logged in.")


@router.post("/auth/logout")
def logout(response: Response) -> dict[str, str]:
    response.delete_cookie(key=settings.auth_cookie_name, path="/")
    return {"message": "Logged out."}


@router.post("/eval/token", response_model=EvalTokenResponse)
def issue_eval_token(
    payload: EvalTokenRequest,
    db: Session = Depends(get_db),
) -> EvalTokenResponse:
    """Flow B (Evaluators): create a fresh isolated user and return a Bearer JWT."""
    lat, lng = get_city_center(payload.city)
    eval_user = User(
        email=None,
        password_hash=None,
        full_name="Eval User",
        city=payload.city.strip(),
        address=payload.city.strip(),
        lat=lat,
        lng=lng,
        diet=payload.diet,
        allergens=[a.strip().lower() for a in payload.allergens if a.strip()],
        budget=payload.budget,
        is_eval=True,
    )
    db.add(eval_user)
    db.commit()
    db.refresh(eval_user)

    token = create_access_token(user_id=eval_user.id, is_eval=True)
    return EvalTokenResponse(token=token)
