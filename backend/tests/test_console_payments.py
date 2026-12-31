"""只在隔离数据库使用渠道替身。禁止连接真实商户。"""

from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from uuid import uuid4

import pytest
from openpyxl import load_workbook
from sqlalchemy import select

from app.config import settings
from app.core.common import today
from app.core.db import SessionLocal, transaction
from app.core.security import create_token
from app.engines import gateways
from app.models import Role, TravelOrder, User


def test_export_and_staff_roles(api):
    for path in ["console/options", "console/roles", "console/health", "stats/export"]:
        api.get(path, code=403)
    response = api.client.get(
        "/api/stats/export",
        params={"group": "hotel", "metric": "refund_rate", "comparison": "环比"},
        headers=api.tokens["dali"],
    )
    sheet = load_workbook(BytesIO(response.content))
    assert len(sheet.worksheets) == 3
    assert all(row[0].startswith("大理") for row in list(sheet.worksheets[1].values)[1:])
    assert api.client.get("/api/stats/export?city=成都", headers=api.tokens["dali"]).status_code == 403
    body = {"code": "team_reader", "name": "统计", "permissions": ["reports:read"]}
    api.post("console/roles", {**body, "permissions": ["system:manage"]}, "admin", 400)
    api.post("console/roles", body, "admin")
    api.post("console/roles", body, "admin", 409)
    admin = api.tokens["admin"]
    user = api.get("auth/me", "dali")
    assert (
        api.client.put(
            f"/api/admin/users/{user['id']}",
            headers=admin,
            json=dict(role=body["code"], is_active=True, scope_city="大理"),
        ).status_code
        == 200
    )
    api.get("auth/me", "dali", 401)
    path = "/api/console/roles/team_reader"
    assert api.client.delete(path, headers=admin).status_code == 400
    assert (
        api.client.put(path, headers=admin, json={**body, "permissions": ["inventory:manage"]}).status_code
        == 200
    )
    assert api.client.delete("/api/console/roles/admin", headers=admin).status_code == 400


def test_settings_change_effective_and_no_keys(api, monkeypatch):
    data = api.get("console/options", "admin")
    assert "llm_api_key" not in data
    monkeypatch.setattr(settings, "web_enabled", True)
    monkeypatch.setattr(settings, "service_notice", "")
    new = {**data, "web_enabled": False, "service_notice": "测试公告"}
    for code in [200, 409]:
        r = api.client.put("/api/console/options", headers=api.tokens["admin"], json=new)
        assert r.status_code == code
    mode = api.client.get("/api/auth/mode").json()
    assert not mode["web_enabled"] and mode["notice"] == "测试公告"
    assert api.get("console/health", "admin")["requests"] > 0


@pytest.fixture
def checkout(api, monkeypatch, request):
    def forbidden(*a, **kw):
        pytest.fail("不允许连接真实渠道")

    monkeypatch.setattr(gateways, "client", forbidden)
    offer = api.post(
        "guest/manage/coupons",
        dict(
            name="测试",
            city="大理",
            threshold=100,
            discount=15,
            quantity=2,
            start=today().isoformat(),
            end=(today() + timedelta(days=3)).isoformat(),
        ),
        "operator",
    )
    created = api.client.post(
        "/api/auth/register", json=dict(username="test_buyer", password=uuid4().hex, name="试游")
    ).json()
    headers = {"Authorization": "Bearer " + created["access_token"]}
    claim = api.client.post(f"/api/guest/coupons/{offer['id']}/claim", headers=headers).json()["id"]
    with transaction() as db:
        role = db.scalar(select(Role).where(Role.code == "operator"))
        staff = User(name="测试运营", username="test_cashier", role_id=role.id, password_hash="unusable")
        db.add(staff)
        db.flush()
        cashier = {"Authorization": "Bearer " + create_token(staff.id, staff.auth_version)}
    day = (today() + timedelta(days=42)).isoformat()
    monkeypatch.setattr(settings, "demo_enabled", False)
    monkeypatch.setattr(settings, "payment_mode", "live")
    monkeypatch.setattr(gateways, "channels", lambda: ["wechat", "alipay"])
    # 渠道替身只在单独的测试应用挂载，日常应用没有外部收退款路由。
    from fastapi.testclient import TestClient

    from app.main import create_app

    isolated = TestClient(create_app())
    monkeypatch.setattr(api, "client", isolated)
    request.addfinalizer(isolated.close)

    def room():
        return api.client.get(
            "/api/business/hotels", params=dict(day=day, city="大理"), headers=headers
        ).json()["items"][0]

    offer = room()
    card = api.client.post(
        "/api/business/actions",
        json=dict(kind="book_room", room_id=offer["room_id"], day=day, coupon_id=claim),
        headers=headers,
    ).json()
    assert card["params"]["live"] and card["params"]["discount"] == "15.00"
    return headers, cashier, room, offer, card


@pytest.mark.parametrize("channel", ["wechat", "alipay"])
def test_payment_accept_once_refund_and_scope(api, checkout, monkeypatch, channel):
    h, staff, room, original, card = checkout
    client = api.client
    calls = []

    def submit(t, expires):
        calls.append(t)
        return "" if t.original else "https://example.org/scan/test"

    monkeypatch.setattr(gateways, "submit", submit)
    monkeypatch.setattr(gateways, "query", lambda t: ("success", "refund-1" if t.original else "transaction-1"))
    begin = "/api/payments/begin/" + str(card["action_id"])
    assert (
        client.post(
            f"/api/chat/actions/{card['action_id']}/confirm", headers=h, json={"decision": "confirm"}
        ).status_code
        == 400
    )
    pay = client.post(begin, headers=h, json=dict(channel=channel)).json()
    assert pay["qr"].startswith("data:image/png;")
    assert (
        client.post(begin, headers=h, json=dict(channel=channel)).json()["ref"] == pay["ref"]
        and len(calls) == 1
    )
    assert room()["stock"] == original["stock"] - 1
    assert client.get("/api/business/orders", headers=h).json()["total"] == 0
    url = "/api/payments/" + pay["ref"] + "/refresh"
    assert client.post(url, headers=staff).status_code == 404
    response = client.post(url, headers=h).json()
    assert response["state"] == "success"
    assert client.post(url, headers=h).json() == response
    assert room()["stock"] == original["stock"] - 1
    assert client.get("/api/guest/coupons", headers=h).json()[0]["status"] == "redeemed"
    order_id = response["order_id"]

    def preview(kind, headers, **kwargs):
        return (
            client.post(
                "/api/business/actions", headers=headers, json=dict(kind=kind, order_id=order_id, **kwargs)
            )
            .raise_for_status()
            .json()["action_id"]
        )

    def confirm(ident, headers):
        return (
            client.post(f"/api/chat/actions/{ident}/confirm", headers=headers, json={"decision": "confirm"})
            .raise_for_status()
            .json()
        )

    confirm(preview("apply_refund", h, amount=20), h)
    refund_id = client.get(f"/api/business/orders/{order_id}", headers=h).json()["refunds"][0]["refund_id"]
    confirm(preview("start_refund", staff, refund_id=refund_id), staff)
    refund = preview("finish_refund", staff, refund_id=refund_id)
    r = (
        client.post(f"/api/payments/begin/{refund}", headers=staff, json=dict(channel=channel))
        .raise_for_status()
        .json()
    )
    assert r["state"] == "success" and calls[-1].original == pay["ref"] and calls[-1].amount == 20
    with SessionLocal() as db:
        order = db.get(TravelOrder, order_id)
        assert order.status == "partial_refund" and order.amount == Decimal(str(original["price"])) - 15


def test_unknown_payment_keeps_hold_until_closed(api, checkout, monkeypatch):
    h, _, room, original, card = checkout

    def timeout(*args):
        raise TimeoutError

    monkeypatch.setattr(gateways, "submit", timeout)
    monkeypatch.setattr(gateways, "query", timeout)
    r = api.client.post(
        "/api/payments/begin/" + str(card["action_id"]), headers=h, json={"channel": "wechat"}
    ).json()
    assert r["state"] == "unknown" and room()["stock"] == original["stock"] - 1
    url = "/api/payments/" + r["ref"] + "/refresh"
    assert api.client.post(url, headers=h).json()["state"] == "unknown"
    monkeypatch.setattr(gateways, "query", lambda t: ("closed", ""))
    assert api.client.post(url, headers=h).json()["state"] == "closed"
    assert room()["stock"] == original["stock"]
    assert api.client.get("/api/guest/coupons", headers=h).json()[0]["status"] == "available"


def test_bad_amount_and_channel_identifier_fail_closed(monkeypatch):
    monkeypatch.setattr(settings, "wx_app_id", "wx-test")
    monkeypatch.setattr(settings, "wx_mch_id", "merchant-test")
    t = gateways.Ticket("wechat", "E123", Decimal("7.89"))
    right = {
        "appid": "wx-test",
        "mchid": "merchant-test",
        "out_trade_no": "E123",
        "trade_state": "SUCCESS",
        "amount": {"total": 789, "currency": "CNY"},
        "transaction_id": "WX1",
    }
    assert gateways.verify_state(t, right) == ("success", "WX1")
    for patch in (
        {"amount": {"total": 788}},
        {"appid": "other"},
        {"mchid": "other"},
        {"out_trade_no": "other"},
    ):
        with pytest.raises(ValueError):
            gateways.verify_state(t, {**right, **patch})
    t = gateways.Ticket("alipay", "E123", Decimal("7.89"))
    with pytest.raises(ValueError):
        gateways.verify_state(
            t,
            {
                "code": "10000",
                "out_trade_no": "E123",
                "trade_status": "TRADE_SUCCESS",
                "total_amount": "7.88",
                "trade_no": "x",
            },
        )


@pytest.mark.parametrize("provider", ["wechat", "alipay"])
def test_notification_needs_verified_sdk_and_server_query(api, checkout, monkeypatch, provider):
    import json

    from app.models import MoneyFlow

    h, _, _, _, card = checkout
    monkeypatch.setattr(settings, "alipay_app_id", "test-app")
    monkeypatch.setattr(settings, "wx_app_id", "test-app")
    monkeypatch.setattr(settings, "wx_mch_id", "test-merchant")

    class SDK:
        valid = False
        amount = 0

        def callback(self, headers, body):
            if self.valid:
                return {"resource": {"out_trade_no": ref}}
            return None

        def verify(self, values, signature):
            return self.valid

        def pay(self, **kw):
            self.amount = kw["amount"]["total"]
            return 200, json.dumps({"code_url": "weixin://wxpay/test"})

        def query(self, **kw):
            result = {
                "mchid": "test-merchant",
                "appid": "test-app",
                "amount": {"total": self.amount, "currency": "CNY"},
                "trade_state": "SUCCESS",
                "transaction_id": "test-id",
                **kw,
            }
            return 200, json.dumps(result)

        def api_alipay_trade_precreate(self, **kw):
            self.amount = kw["total_amount"]
            return {"code": "10000", "qr_code": "https://example.org/qr", "out_trade_no": kw["out_trade_no"]}

        def api_alipay_trade_query(self, **kw):
            return {
                "code": "10000",
                "total_amount": self.amount,
                "trade_status": "TRADE_SUCCESS",
                "trade_no": "test-id",
                **kw,
            }

    sdk = SDK()
    monkeypatch.setattr(gateways, "client", lambda _: sdk)
    ref = api.client.post(
        "/api/payments/begin/" + str(card["action_id"]), headers=h, json={"channel": provider}
    ).json()["ref"]
    path = "/api/payments/notify/" + provider
    form = dict(app_id="test-app", sign="synthetic", out_trade_no=ref)
    assert api.client.post(path, data=form).status_code == 400
    assert api.client.get("/api/business/orders", headers=h).json()["total"] == 0
    sdk.valid = True
    assert api.client.post(path, data=form).status_code == 200
    assert api.client.post(path, data=form).status_code == 200
    with SessionLocal() as db:
        assert db.scalar(select(MoneyFlow).where(MoneyFlow.ref == ref)).state == "success"
    assert api.client.get("/api/business/orders", headers=h).json()["total"] == 1


def test_reconciliation_recovers_without_resending(api, checkout, monkeypatch):
    from app.api import payments
    from app.core.common import now
    from app.models import MoneyFlow

    h, _, _, _, card = checkout

    def lost(*args):
        raise TimeoutError

    monkeypatch.setattr(gateways, "submit", lost)
    ref = api.client.post(
        "/api/payments/begin/" + str(card["action_id"]), headers=h, json={"channel": "alipay"}
    ).json()["ref"]
    with transaction() as db:
        db.scalar(select(MoneyFlow).where(MoneyFlow.ref == ref)).updated_at = now() - timedelta(minutes=2)
    monkeypatch.setattr(gateways, "query", lambda _: ("success", "receipt-123"))
    payments.reconcile_backlog()
    payments.reconcile_backlog()
    assert api.client.get("/api/business/orders", headers=h).json()["total"] == 1


def test_release_only_simulates_payments(api):
    from pydantic import ValidationError

    from app.config import Settings

    mode = api.client.get("/api/auth/mode").json()
    assert mode["payment_mode"] == "demo" and not mode["payment_channels"]
    with pytest.raises(ValidationError):
        Settings(payment_mode="live", _env_file=None)
    paths = api.client.get("/openapi.json").json()["paths"]
    assert not any(path.startswith("/api/payments") for path in paths)
    assert api.client.post("/api/payments/begin/1", json={"channel": "wechat"}).status_code in (404, 405)
