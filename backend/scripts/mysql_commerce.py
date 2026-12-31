"""仅供 mysql_scenarios 使用，也可用临时 SQLite 执行相同 ASGI 回归。"""

from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from tempfile import gettempdir
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image


def run(client: TestClient) -> None:
    from app.config import settings
    from app.core.common import today
    from app.core.db import engine

    data = settings.data_dir.resolve()
    local = data.is_relative_to(Path(gettempdir()).resolve())
    if engine.dialect.name == "mysql":
        local = (
            local
            and data.parent.name.startswith("travel-isolated-")
            and engine.url.username == "demo_rw"
            and engine.url.host == "127.0.0.1"
            and engine.url.database == "travel_demo"
        )
    else:
        local = (
            local
            and engine.dialect.name == "sqlite"
            and data.name.startswith("xingyu-tests-")
            and Path(engine.url.database).resolve().parent == data
        )
    if not local or not settings.demo_enabled or settings.payment_mode != "demo":
        raise RuntimeError("Commerce verification requires an isolated demo database and simulated payment")

    def call(method, path, auth=None, **kwargs):
        return client.request(method, "/api/" + path, headers=auth, **kwargs).raise_for_status().json()

    def account(prefix):
        response = call(
            "POST", "auth/register", json={"username": prefix + suffix, "password": uuid4().hex, "name": prefix}
        )
        return {"Authorization": "Bearer " + response["access_token"]}

    def confirm(card, auth):
        reply = call("POST", f"chat/actions/{card['action_id']}/confirm", auth, json={"decision": "confirm"})
        assert reply["status"] == "succeeded"
        return reply["result"]

    suffix = uuid4().hex[:12]
    buyer, owner = account("buyer"), account("owner")
    admin = {
        "Authorization": "Bearer "
        + call("POST", "auth/login", json={"username": "admin", "password": "travel123"})["access_token"]
    }
    buf = BytesIO()
    Image.new("RGB", (120, 100), "seagreen").save(buf, format="PNG")
    file = ("synthetic.png", buf.getvalue(), "image/png")
    profile = call("PUT", "guest/profile", buyer, json={"name": "测试游客", "home_city": "西安", "bio": "漫游"})
    assert profile["home_city"] == "西安"
    picture = call("PUT", "guest/avatar", buyer, files={"file": file})["avatar_url"]
    assert client.get(picture, headers=buyer).status_code == 200
    assert client.get(picture, headers=owner).status_code == 404
    applied = call(
        "POST",
        "merchants/apply",
        owner,
        data={
            "name": "经营样本" + suffix,
            "contact": "店长",
            "phone": "13900000009",
            "license_no": "DEMO" + suffix,
        },
        files={"file": file},
    )
    mid = applied["id"]
    assert client.get(f"/api/merchants/{mid}/qualification", headers=buyer).status_code == 403
    assert client.get(f"/api/merchants/{mid}/qualification", headers=admin).content
    assert client.get("/api/merchants/inventory/hotels", headers=owner).status_code == 403
    call(
        "POST", f"merchants/{mid}/review", admin, json={"decision": "approved", "revision": applied["revision"]}
    )
    assert not call("GET", "merchants/inventory/hotels", owner)["items"]
    hid = call(
        "POST",
        "merchants/inventory/hotels",
        owner,
        json={
            "name": "云居" + suffix,
            "city": "大理",
            "address": "试验巷",
            "star_level": 4,
            "score": 4.5,
            "tags": ["庭院"],
            "active": True,
        },
    )["id"]
    room = call(
        "POST",
        f"merchants/inventory/hotels/{hid}/rooms",
        owner,
        json={"name": "庭院房", "kind": "standard", "stock": 5, "price": 265, "active": True},
    )
    rid = room["id"]
    day = (today() + timedelta(days=26)).isoformat()
    call(
        "PUT",
        f"merchants/inventory/rooms/{rid}/calendar",
        owner,
        json={"revision": room["revision"], "start": day, "end": day, "price": 311.25, "stock": 1},
    )
    coupon = call(
        "POST",
        "guest/manage/coupons",
        admin,
        json={
            "name": "测试抵扣" + suffix,
            "city": "大理",
            "hotel_id": hid,
            "threshold": 100,
            "discount": 20,
            "quantity": 1,
            "start": today().isoformat(),
            "end": day,
        },
    )
    path = f"guest/coupons/{coupon['id']}/claim"
    cid = call("POST", path, buyer, json={})["id"]
    assert call("POST", path, buyer, json={})["existing"]
    quote = call(
        "POST",
        "business/actions",
        buyer,
        json={"kind": "book_room", "room_id": rid, "day": day, "coupon_id": cid},
    )
    assert Decimal(quote["params"]["price"]) == Decimal("291.25")
    oid = confirm(quote, buyer)["order_id"]
    assert (
        next(c for c in call("GET", "guest/coupons", buyer) if c["id"] == coupon["id"])["status"] == "redeemed"
    )
    stock = call("GET", "merchants/inventory/hotels", owner, params={"day": day})["items"][0]["rooms"][0]
    assert stock["sold"] == 1 and stock["available"] == 0
    assert client.get(f"/api/business/orders/{oid}", headers=owner).status_code == 404
    confirm(
        call("POST", "business/actions", buyer, json={"kind": "apply_refund", "order_id": oid, "amount": 10}),
        buyer,
    )
    row = call("GET", "merchants/orders", owner)["items"][0]
    for kind in ("start_refund", "finish_refund"):
        step = call(
            "POST",
            "merchants/actions",
            owner,
            json={"kind": kind, "order_id": oid, "refund_id": row["refunds"][0]["id"]},
        )
        confirm(step, owner)
    stats = call("GET", "merchants/stats", owner)
    assert stats["orders"] == 1 and stats["net"] == 281.25
    ledger = call("GET", "merchants/settlements", owner)["outstanding"]
    assert len(ledger["items"]) == 2 and float(ledger["amount"]) == 281.25
    bill = call("POST", "merchants/settlements", owner, json={"signature": ledger["signature"]})
    url = f"merchants/settlements/{bill['id']}"
    call("POST", url + "/record", admin, json={"reference": "test-" + suffix})
    assert call("POST", url + "/confirm", owner, json={})["status"] == "settled"
    assert not call("GET", "merchants/settlements", owner)["outstanding"]["items"]
    print(
        f"{engine.dialect.name}: guest avatar, merchant qualification, inventory, coupon, booking, refund and settlement passed.",
        flush=True,
    )
