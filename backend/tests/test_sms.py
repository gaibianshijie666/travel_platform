"""仅用内存短信替身。即使本机配置了网关，也不允许测试触发外部发送。"""

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.api import sms
from app.config import settings
from app.core.common import today
from app.core.db import SessionLocal
from app.models.operations import SmsChallenge

PHONE = "13900000009"
ACCOUNT = {"username": "sms_guest", "name": "测试旅客", "password": "local-only-demo"}
BIND = {"phone": PHONE, "current_password": ACCOUNT["password"]}
RESET = {"phone": PHONE, "username": ACCOUNT["username"]}


@pytest.fixture(autouse=True)
def gateway(monkeypatch):
    from alibabacloud_dysmsapi20170525.client import Client

    def block(*args, **kwargs):
        pytest.fail("禁止向短信网关发出真实请求")

    monkeypatch.setattr(Client, "send_sms", block)
    for k in ("sms_sign", "sms_template", "sms_access_id", "sms_access_secret"):
        monkeypatch.setattr(settings, k, "test-only")
    monkeypatch.setattr(settings, "sms_enabled", True)
    sent = []
    monkeypatch.setattr(sms, "_send_sms", lambda phone, code: sent.append((phone, code)))
    return sent


@pytest.fixture
def personal(client):
    data = client.post("/api/auth/register", json=ACCOUNT).json()
    return {"Authorization": "Bearer " + data["access_token"]}


def travel(monkeypatch, seconds):
    base = sms.now()
    monkeypatch.setattr(sms, "now", lambda: base + timedelta(seconds=seconds))


def bind(client, personal, gateway):
    result = client.post("/api/sms/bind/send", json=BIND, headers=personal)
    assert result.status_code == 200 and len(gateway) == 1
    actual = gateway[0][1]
    assert actual not in result.text
    verified = client.post("/api/sms/bind/confirm", json={**BIND, "code": actual}, headers=personal)
    assert verified.json()["phone"] == "139****0009"
    assert client.get("/api/sms/bind", headers=personal).json()["phone"] == "139****0009"


def test_sms_disabled_and_shared_accounts(api, personal, gateway, monkeypatch):
    client = api.client
    api.post("sms/bind/send", BIND, "traveler", 403)
    assert client.post("/api/sms/bind/send", json=BIND).status_code == 401
    bad = client.post("/api/sms/bind/send", json={**BIND, "current_password": "incorrect"}, headers=personal)
    assert bad.status_code == 400
    monkeypatch.setattr(settings, "sms_enabled", False)
    assert client.post("/api/sms/bind/send", json=BIND, headers=personal).status_code == 503
    assert client.post("/api/sms/reset/send", json=RESET).status_code == 503
    monkeypatch.setattr(settings, "sms_enabled", True)
    monkeypatch.setattr(settings, "sms_sign", "")
    assert client.post("/api/sms/reset/send", json=RESET).status_code == 503
    assert not gateway


def test_wrong_code_exhaustion_and_expiry(client, personal, gateway, monkeypatch):
    def send():
        return client.post("/api/sms/bind/send", json=BIND, headers=personal)

    def submit(code):
        return client.post("/api/sms/bind/confirm", json={**BIND, "code": code}, headers=personal)

    assert send().status_code == 200
    assert send().status_code == 429
    code = gateway[-1][1]
    assert len(code) == 6
    with SessionLocal() as db:
        item = db.scalar(select(SmsChallenge).where(SmsChallenge.purpose == "bind"))
        assert item.digest != code and item.target != PHONE and not item.used
    for _ in range(5):
        assert submit("000000" if code != "000000" else "111111").status_code == 400
    assert submit(code).status_code == 400
    travel(monkeypatch, 65)
    assert send().status_code == 200
    travel(monkeypatch, 301)
    assert submit(gateway[-1][1]).status_code == 400
    assert client.get("/api/sms/bind", headers=personal).json()["phone"] == ""


def test_reset_non_enumerating_one_time_and_signout(client, personal, gateway, monkeypatch):
    bind(client, personal, gateway)
    client.post(
        "/api/chat/stream", headers=personal, json={"message": "你好", "request_id": "preserve-my-history"}
    )
    when = (today() + timedelta(days=3)).isoformat()
    room = client.get("/api/business/hotels", headers=personal, params={"day": when}).json()["items"][0]
    card = client.post(
        "/api/business/actions",
        headers=personal,
        json=dict(kind="book_room", room_id=room["room_id"], day=when),
    ).json()
    travel(monkeypatch, 65)
    unknown = client.post(
        "/api/sms/reset/send", json={**RESET, "username": "no-account", "phone": "13800000088"}
    )
    assert len(gateway) == 1
    sent = client.post("/api/sms/reset/send", json=RESET)
    again = client.post("/api/sms/reset/send", json=RESET)
    assert sent.status_code == unknown.status_code == again.status_code == 200
    assert sent.json() == unknown.json() == again.json() and len(gateway) == 2
    payload = {**RESET, "code": gateway[-1][1], "new_password": "another-demo-password"}
    assert payload["code"] not in sent.text
    wrong = client.post("/api/sms/reset/confirm", json={**payload, "username": "not-you"})
    assert wrong.status_code == 400
    assert client.post("/api/sms/reset/confirm", json=payload).status_code == 200
    replay = client.post("/api/sms/reset/confirm", json=payload)
    assert replay.status_code == 400 and replay.json() == wrong.json()
    assert client.get("/api/auth/me", headers=personal).status_code == 401
    assert client.post("/api/auth/login", json=ACCOUNT).status_code == 401
    login = client.post("/api/auth/login", json={**ACCOUNT, "password": payload["new_password"]})
    fresh = {"Authorization": "Bearer " + login.json()["access_token"]}
    assert client.get("/api/chat/requests/preserve-my-history", headers=fresh).status_code == 200
    assert client.get(f"/api/chat/actions/{card['action_id']}", headers=fresh).json()["status"] == "invalidated"


def test_gateway_error_does_not_accept_unsent_code(client, personal, monkeypatch):
    def broken(phone, code):
        raise RuntimeError("gateway response should not leak")

    monkeypatch.setattr(sms, "_send_sms", broken)
    response = client.post("/api/sms/bind/send", json=BIND, headers=personal)
    assert response.status_code == 503 and "gateway response" not in response.text
    with SessionLocal() as db:
        assert db.scalar(select(SmsChallenge).where(SmsChallenge.purpose == "bind")).used
