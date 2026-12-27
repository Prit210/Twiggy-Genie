from uuid import uuid4

import jwt
import pytest
from fastapi.testclient import TestClient

from src.config import settings
from src.services.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from tests.conftest import create_eval_headers


def test_argon2_password_hashing() -> None:
    hashed = hash_password("StrongPass!123")
    assert hashed != "StrongPass!123"
    assert hashed.startswith("$argon2")
    assert verify_password("StrongPass!123", hashed) is True
    assert verify_password("WrongPass!123", hashed) is False
    assert verify_password("StrongPass!123", "") is False


def test_jwt_claims_and_validation() -> None:
    token = create_access_token("user-abc", is_eval=True, expire_minutes=15)
    claims = decode_access_token(token)
    assert claims["sub"] == "user-abc"
    assert claims["iss"] == settings.jwt_issuer
    assert claims["aud"] == settings.jwt_audience
    assert claims["is_eval"] is True

    # Expired token must fail
    expired = create_access_token("user-abc", expire_minutes=-1)
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_access_token(expired)

    # Wrong signature must fail
    with pytest.raises(jwt.InvalidSignatureError):
        jwt.decode(
            token,
            "totally-wrong-secret-key-at-least-32-bytes",
            algorithms=[settings.jwt_algorithm],
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
        )

    # Wrong audience must fail
    with pytest.raises(jwt.InvalidAudienceError):
        jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            issuer=settings.jwt_issuer,
            audience="wrong-audience",
        )


def test_signup_login_logout_cookie_flow(client: TestClient) -> None:
    email = f"pytest_{uuid4().hex[:8]}@example.com"
    signup_resp = client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": "password123",
            "full_name": "Test User",
            "city": "Mumbai",
            "diet": "veg",
            "allergens": ["peanut"],
            "budget": 600,
        },
    )
    assert signup_resp.status_code == 201
    assert settings.auth_cookie_name in signup_resp.cookies

    # Duplicate signup rejected
    dup_resp = client.post(
        "/api/auth/signup",
        json={"email": email, "password": "password123"},
    )
    assert dup_resp.status_code == 409

    # Profile works using cookie
    profile_resp = client.get("/api/users/profile")
    assert profile_resp.status_code == 200
    assert profile_resp.json()["email"] == email
    assert profile_resp.json()["allergens"] == ["peanut"]

    # Wrong password rejected
    bad_login = client.post(
        "/api/auth/login",
        json={"email": email, "password": "wrong-password"},
    )
    assert bad_login.status_code == 401

    # Logout clears cookie
    logout_resp = client.post("/api/auth/logout")
    assert logout_resp.status_code == 200
    assert client.get("/api/users/profile").status_code == 401

    # Login restores access
    login_resp = client.post(
        "/api/auth/login",
        json={"email": email, "password": "password123"},
    )
    assert login_resp.status_code == 200
    assert client.get("/api/users/profile").status_code == 200
    client.post("/api/auth/logout")


def test_eval_token_contract_and_user_isolation(client: TestClient) -> None:
    _, headers_a = create_eval_headers(client, diet="veg", city="Bengaluru")
    _, headers_b = create_eval_headers(client, diet="nonveg", city="Bengaluru")

    # User A adds a veg dish D0001
    add_a = client.post("/api/cart/items", headers=headers_a, json={"dish_id": "D0001", "quantity": 2})
    assert add_a.status_code == 201

    # User B's cart must remain completely isolated (empty)
    cart_b = client.get("/api/cart", headers=headers_b)
    assert cart_b.status_code == 200
    assert cart_b.json()["total_items"] == 0

    # User A places order; User B must NOT be able to view or cancel it
    conf_id = client.post("/api/orders/preview", headers=headers_a).json()["confirmation_id"]
    order_id = client.post("/api/orders/place", headers=headers_a, json={"confirmation_id": conf_id}).json()["id"]

    assert client.get(f"/api/orders/{order_id}", headers=headers_b).status_code == 404
    assert client.post(f"/api/orders/{order_id}/cancel", headers=headers_b).status_code == 404
