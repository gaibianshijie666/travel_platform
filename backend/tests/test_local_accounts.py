"""仅在 conftest 的隔离演示库创建游客。"""

from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.config import settings
from app.core.common import today
from app.core.db import SessionLocal
from app.models import AppUser, AuditLog, User

DATA = {"username": "road-test", "name": "旅途", "password": "demo-password-1"}


def register(client, **changes):
    response = client.post("/api/auth/register", json={**DATA, **changes})
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def test_new_travelers_isolated_and_scoped(client):
    first = register(client)
    second = register(client, username="another_test")
    profile = client.get("/api/auth/me", headers=first).json()
    assert profile["role"] == "traveler" and profile["can_change_password"]
    assert client.get("/api/stats/overview", headers=first).status_code == 403
    assert client.get("/api/admin/users", headers=first).status_code == 403
    assert client.get("/api/business/orders", headers=first).json()["total"] == 0
    date = (today() + timedelta(days=9)).isoformat()
    hotel = client.get("/api/business/hotels", params={"city": "成都", "day": date}, headers=first).json()[
        "items"
    ][0]
    card = client.post(
        "/api/business/actions",
        json={"kind": "book_room", "room_id": hotel["room_id"], "day": date},
        headers=first,
    ).json()
    result = client.post(
        f"/api/chat/actions/{card['action_id']}/confirm", json={"decision": "confirm"}, headers=first
    )
    assert result.json()["status"] == "succeeded"
    order = client.get("/api/business/orders", headers=first).json()["items"][0]
    assert client.get("/api/business/orders", headers=second).json()["total"] == 0
    assert client.get(f"/api/business/orders/{order['order_id']}", headers=second).status_code == 404


def test_duplicate_and_role_rejected_without_extra_traveler(client):
    register(client)
    with SessionLocal() as db:
        before = db.scalar(select(func.count(AppUser.id)))
    for changes, status in [
        ({"role": "admin"}, 422),
        ({"app_user_id": 1}, 422),
        ({"username": "bad account"}, 422),
        ({"name": " "}, 400),
        ({"username": "Road-Test"}, 409),
        ({"username": "operator"}, 409),
        ({"password": "short"}, 422),
    ]:
        assert client.post("/api/auth/register", json={**DATA, **changes}).status_code == status
    with SessionLocal() as db:
        assert db.scalar(select(func.count(AppUser.id))) == before


@pytest.mark.parametrize("switch", ["demo_enabled", "allow_registration"])
def test_no_registration_when_disabled(client, monkeypatch, switch):
    monkeypatch.setattr(settings, switch, False)
    assert client.get("/api/auth/mode").json()["allow_registration"] is False
    assert client.post("/api/auth/register", json=DATA).status_code == 403


def test_password_change_signs_out_old_sessions_and_preserves_history(api):
    client = api.client
    old = register(client)
    original = DATA["password"]
    change = {"current_password": original, "new_password": "next-password-2"}
    assert client.post("/api/auth/password", headers=api.tokens["traveler"], json=change).status_code == 403
    client.post("/api/chat/stream", headers=old, json={"message": "你好", "request_id": "my-private-chat"})
    day = (today() + timedelta(days=10)).isoformat()
    hotel = client.get("/api/business/hotels", params={"city": "大理", "day": day}, headers=old).json()[
        "items"
    ][0]
    card = client.post(
        "/api/business/actions",
        headers=old,
        json={"kind": "book_room", "room_id": hotel["room_id"], "day": day},
    ).json()
    assert (
        client.post("/api/auth/password", headers=old, json={**change, "current_password": "wrong"}).status_code
        == 400
    )
    assert (
        client.post("/api/auth/password", headers=old, json={**change, "new_password": original}).status_code
        == 400
    )
    assert client.post("/api/auth/password", headers=old, json=change).status_code == 200
    assert client.get("/api/auth/me", headers=old).status_code == 401
    assert client.post("/api/auth/login", json=DATA).status_code == 401
    result = client.post("/api/auth/login", json={**DATA, "password": change["new_password"]})
    auth = {"Authorization": "Bearer " + result.json()["access_token"]}
    assert client.get("/api/chat/requests/my-private-chat", headers=auth).status_code == 200
    assert client.get(f"/api/chat/actions/{card['action_id']}", headers=auth).json()["status"] == "invalidated"
    assert client.get("/api/business/orders", headers=auth).json()["total"] == 0
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == DATA["username"]))
        values = [user.password_hash, *db.scalars(select(AuditLog.detail).where(AuditLog.user_id == user.id))]
        assert original not in str(values) and change["new_password"] not in str(values)
