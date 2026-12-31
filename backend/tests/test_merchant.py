"""商户数据与支付时钟均使用 conftest 隔离库，上传素材在内存生成。"""

from datetime import timedelta
from io import BytesIO

from PIL import Image

from app.core.common import today
from app.core.db import SessionLocal
from app.models import MerchantEntry, MerchantHotel


def register(api, name):
    r = api.client.post(
        "/api/auth/register", json={"username": name, "name": "演示店主", "password": "example-pwd"}
    )
    assert r.status_code == 200, r.text
    api.tokens = {**api.tokens, name: {"Authorization": "Bearer " + r.json()["access_token"]}}


def apply(api, name, revision=None, blob=None, code=200, license_no=None):
    f = BytesIO()
    Image.new("RGB", (80, 40), "white").save(f, "PNG")
    values = dict(
        name="商户" + name,
        contact="店长",
        phone="13900000001",
        license_no=license_no or "demo-" + name.replace("_", "-"),
    )
    if revision:
        values["revision"] = revision
    r = api.client.post(
        "/api/merchants/apply",
        headers=api.tokens[name],
        files={"file": ("经营资质.png", blob or f.getvalue())},
        data=values,
    )
    assert r.status_code == code, r.text
    return r.json()


def approve(api, name):
    register(api, name)
    m = apply(api, name)
    return api.post(f"merchants/{m['id']}/review", dict(decision="approved", revision=m["revision"]), "admin")


def put(api, path, values, actor, code=200):
    r = api.client.put("/api/merchants/inventory/" + path, headers=api.tokens[actor], json=values)
    assert r.status_code == code, r.text
    return r.json()


HOTEL = dict(
    name="山居客舍", city="大理", address="湖边路", tags=["早餐"], score=4.5, star_level=3, active=True
)
ROOM = dict(name="庭院房", kind="standard", price=240, stock=3, active=True)


def setup_hotel(api, owner):
    hid = api.post("merchants/inventory/hotels", HOTEL, owner)["id"]
    room = api.post(f"merchants/inventory/hotels/{hid}/rooms", ROOM, owner)
    return hid, room["id"]


def test_qualifications_and_resubmission(api):
    apply(api, "traveler", code=403)
    register(api, "owner_a")
    register(api, "owner_b")
    apply(api, "owner_a", blob=b"not an image", code=400)
    apply(api, "owner_a", blob=b"x" * (5 * 1024 * 1024 + 1), code=413)
    m = apply(api, "owner_a")
    apply(api, "owner_a", code=409)
    api.get("merchants/inventory/hotels", "owner_a", 403)
    api.get("merchants/review", "operator", 403)
    path = f"/api/merchants/{m['id']}/qualification"
    for name in ["owner_a", "admin", "owner_b", "traveler"]:
        r = api.client.get(path, headers=api.tokens[name])
        assert r.status_code == (200 if name in {"owner_a", "admin"} else 403)
        if r.status_code == 200:
            assert r.headers["content-type"] == "image/png" and "no-store" in r.headers["cache-control"]
    review = f"merchants/{m['id']}/review"
    api.post(review, dict(decision="approved", revision=1), "owner_a", 403)
    api.post(review, dict(decision="rejected", revision=1), "admin", 400)
    api.post(review, dict(decision="rejected", reason="请补充", revision=1), "admin")
    m = apply(api, "owner_a", revision=2)
    api.post(review, dict(decision="approved", revision=1), "admin", 409)
    api.post(review, dict(decision="approved", revision=m["revision"]), "admin")
    b = apply(api, "owner_b", license_no=m["license_no"])
    api.post(f"merchants/{b['id']}/review", dict(decision="approved", revision=1), "admin", 409)
    assert api.get("merchants/me", "owner_b")["merchant"]["status"] == "pending"


def test_hotel_ownership_is_not_city_scope(api):
    a = approve(api, "owner_a")
    approve(api, "owner_b")
    hid, rid = setup_hotel(api, "owner_a")
    api.get("inventory/hotels", "owner_a", 403)
    api.get("stats/overview", "owner_a", 403)
    assert api.get("merchants/inventory/hotels", "owner_b")["items"] == []
    assert api.get("merchants/inventory/hotels", "owner_b")["cities"] == []
    assert api.get("merchants/inventory/hotels", "owner_a")["items"][0]["id"] == hid
    with SessionLocal() as db:
        assert db.get(MerchantHotel, hid).merchant_id == a["id"]
    payload = dict(start=today().isoformat(), end=today().isoformat(), price=89, revision=1)
    for h, r, u in [(hid, rid, "owner_b"), (1, 1, "owner_a")]:
        put(api, f"hotels/{h}", {**HOTEL, "revision": 1}, u, 403)
        put(api, f"rooms/{r}", {**ROOM, "revision": 1}, u, 403)
        put(api, f"rooms/{r}/calendar", payload, u, 403)
        api.post(f"merchants/inventory/hotels/{h}/rooms", ROOM, u, 403)
    assert put(api, f"rooms/{rid}/calendar", payload, "owner_a")["revision"] == 2
    assert put(api, f"rooms/{rid}", {**ROOM, "revision": 2, "stock": 4}, "owner_a")["revision"] == 3
    assert put(api, f"hotels/{hid}", {**HOTEL, "revision": 1, "name": "晨曦客舍"}, "owner_a")["revision"] == 2


def test_merchant_refunds_and_reconciliation(api):
    approve(api, "owner_a")
    approve(api, "owner_b")
    hid, rid = setup_hotel(api, "owner_a")
    card = api.post(
        "business/actions", dict(kind="book_room", room_id=rid, day=(today() + timedelta(days=12)).isoformat())
    )
    oid = api.confirm(card)["result"]["order_id"]
    api.get(f"business/orders/{oid}", "owner_a", 404)
    assert api.get("merchants/orders", "owner_b")["total"] == 0
    assert api.get("merchants/stats", "owner_b")["orders"] == 0
    assert api.get("merchants/settlements", "owner_b")["outstanding"]["items"] == []
    original = api.get("merchants/settlements", "owner_a")["outstanding"]
    assert len(original["items"]) == 1
    api.confirm(api.post("business/actions", dict(kind="apply_refund", order_id=oid, amount=15)))
    row = api.get("merchants/orders", "owner_a", status="applied")["items"][0]
    body = dict(kind="start_refund", order_id=oid, refund_id=row["refunds"][0]["id"])
    api.post("merchants/actions", body, "owner_b", 403)
    api.post("business/actions", body, "owner_a", 403)
    api.post("merchants/actions", {**body, "kind": "cancel_order"}, "owner_a", 422)
    for kind in ["start_refund", "finish_refund"]:
        card = api.post("merchants/actions", {**body, "kind": kind}, "owner_a")
        assert card["params"]["merchant"]
        assert api.confirm(card, "owner_a")["status"] == "succeeded"
        assert api.confirm(card, "owner_a")["replayed"]
    stats = api.get("merchants/stats", "owner_a")
    assert stats["orders"] == 1 and stats["refunded"] == 15 and stats["net"] == stats["revenue"] - 15
    api.post("merchants/settlements", dict(signature=original["signature"]), "owner_a", 409)
    balance = api.get("merchants/settlements", "owner_a")["outstanding"]
    assert float(balance["amount"]) == stats["net"]
    payload = dict(signature=balance["signature"])
    bid = api.post("merchants/settlements", payload, "owner_a")["id"]
    api.post("merchants/settlements", payload, "owner_a", 409)
    assert api.get("merchants/review/settlements", "admin")["items"][0]["id"] == bid
    detail = f"merchants/settlements/{bid}"
    api.post(detail + "/confirm", {}, "owner_a", 409)
    api.post(detail + "/record", dict(reference="demo-1"), "owner_a", 403)
    api.post(detail + "/record", dict(reference="demo-1"), "admin")
    api.post(detail + "/confirm", {}, "owner_b", 403)
    assert api.post(detail + "/confirm", {}, "owner_a")["status"] == "settled"
    assert not api.get("merchants/settlements", "owner_a")["outstanding"]["items"]
    with SessionLocal() as db:
        assert len(db.query(MerchantEntry).all()) == 2
