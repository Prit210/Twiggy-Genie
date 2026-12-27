from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from src.models import Order, Restaurant, User
from src.services import geo, order_simulator
from tests.conftest import create_eval_headers


def test_search_restaurants_and_menu(client: TestClient) -> None:
    _, headers = create_eval_headers(client, diet="veg", city="Bengaluru")
    resp = client.get("/api/restaurants?city=Bengaluru&max_price=350&limit=5", headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert 0 < len(data) <= 5
    assert all(r["city"] == "Bengaluru" for r in data)
    assert all(r["eta_minutes"] is not None and r["eta_minutes"] > 0 for r in data)

    menu_resp = client.get("/api/restaurants/R001/menu", headers=headers)
    assert menu_resp.status_code == 200
    menu_data = menu_resp.json()
    assert menu_data["restaurant"]["id"] == "R001"
    assert menu_data["total_dishes"] == 25


def test_eta_calculation(db_session: Session) -> None:
    r001 = db_session.get(Restaurant, "R001")
    assert r001 is not None
    user = User(id="geo-test", city="Bengaluru", lat=12.9716, lng=77.5946)
    distance_km, travel_minutes, eta_minutes = geo.estimate_eta(user, r001, prep_minutes=15)
    assert distance_km > 0
    assert travel_minutes >= 5
    assert eta_minutes == 15 + travel_minutes


def test_single_restaurant_cart_and_crud(client: TestClient) -> None:
    _, headers = create_eval_headers(client, diet="nonveg", city="Bengaluru")
    # Add D0001 from R001
    add1 = client.post("/api/cart/items", headers=headers, json={"dish_id": "D0001", "quantity": 1})
    assert add1.status_code == 201
    assert add1.json()["restaurant_id"] == "R001"

    # Adding a dish from R002 must fail with DIFFERENT_RESTAURANT
    add2 = client.post("/api/cart/items", headers=headers, json={"dish_id": "D0026", "quantity": 1})
    assert add2.status_code == 400
    assert add2.json()["detail"]["code"] == "DIFFERENT_RESTAURANT"

    # Update quantity & remove
    upd = client.patch("/api/cart/items/D0001", headers=headers, json={"quantity": 3})
    assert upd.status_code == 200
    assert upd.json()["total_items"] == 3

    rem = client.delete("/api/cart/items/D0001", headers=headers)
    assert rem.status_code == 200
    assert rem.json()["total_items"] == 0


def test_order_simulator_status_progression_and_cancel_rules(
    client: TestClient,
    db_session: Session,
) -> None:
    _, headers = create_eval_headers(client, diet="veg", city="Bengaluru")
    client.post("/api/cart/items", headers=headers, json={"dish_id": "D0001", "quantity": 1})
    conf_id = client.post("/api/orders/preview", headers=headers).json()["confirmation_id"]
    order_id = client.post("/api/orders/place", headers=headers, json={"confirmation_id": conf_id}).json()["id"]

    # Immediate cancel works while PLACED
    cancel_ok = client.post(f"/api/orders/{order_id}/cancel", headers=headers)
    assert cancel_ok.status_code == 200
    assert cancel_ok.json()["status"] == "CANCELLED"

    # Verify simulator elapsed-time transitions on a fresh order
    client.post("/api/cart/items", headers=headers, json={"dish_id": "D0001", "quantity": 1})
    conf_id_2 = client.post("/api/orders/preview", headers=headers).json()["confirmation_id"]
    order_id_2 = client.post("/api/orders/place", headers=headers, json={"confirmation_id": conf_id_2}).json()["id"]

    order = db_session.get(Order, order_id_2)
    assert order is not None
    order.created_at = datetime.now(timezone.utc) - timedelta(seconds=65)
    db_session.add(order)
    db_session.commit()

    # Should now be OUT_FOR_DELIVERY and non-cancellable
    tracked = client.get(f"/api/orders/{order_id_2}", headers=headers)
    assert tracked.status_code == 200
    assert tracked.json()["status"] == "OUT_FOR_DELIVERY"
    assert client.post(f"/api/orders/{order_id_2}/cancel", headers=headers).status_code == 400

    # Pure unit check for DELIVERED
    now = datetime.now(timezone.utc)
    order.created_at = now - timedelta(seconds=95)
    assert order_simulator.compute_order_status(order, now=now) == "DELIVERED"
