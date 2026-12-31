"""临时演示库上的库存、跨城市授权、并发与历史成交回归。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from sqlalchemy import select

from app.core.common import BusinessError, today
from app.core.db import SessionLocal
from app.engines.biz import inventory
from app.models import AuditLog, RoomNight

HOTEL = dict(
    city="大理",
    name="青岚庭院",
    address="绣球路 12 号",
    tags=["庭院", "亲子", "庭院"],
    star_level=4,
    score=4.7,
    active=True,
)
ROOM = dict(name="云溪双床房", kind="standard", price=298.5, stock=4, active=True)


def day(n):
    return (today() + timedelta(days=n)).isoformat()


def put(api, path, data, actor="operator", code=200):
    result = api.client.put("/api/inventory/" + path, headers=api.tokens[actor], json=data)
    assert result.status_code == code, result.text
    return result.json()


def setup_room(api):
    hotel = api.post("inventory/hotels", HOTEL, "operator")
    room = api.post(f"inventory/hotels/{hotel['id']}/rooms", ROOM, "dali")
    assert hotel["revision"] == room["revision"] == 1
    return hotel["id"], room["id"]


def check_day(api, rid, when):
    return next(
        r
        for h in api.get("inventory/hotels", "operator", day=when)["items"]
        for r in h["rooms"]
        if r["id"] == rid
    )


def book(api, rid, when):
    pending = api.post("business/actions", {"kind": "book_room", "room_id": rid, "day": when})
    assert api.confirm(pending)["status"] == "succeeded"


def test_hotel_and_same_kind_rooms(api):
    hid, rid = setup_room(api)
    api.post("inventory/hotels", HOTEL, "admin", 400)
    api.post(f"inventory/hotels/{hid}/rooms", ROOM, "admin", 400)
    api.post(f"inventory/hotels/{hid}/rooms", {**ROOM, "name": "山景家庭房"}, "operator")
    item = api.get("inventory/hotels", "dali", keyword="山景家庭", day=day(4))["items"][0]
    assert item["tags"] == ["庭院", "亲子"]
    assert [r["kind"] for r in item["rooms"]] == ["standard", "standard"]
    assert item["rooms"][0]["day_price"] == 328.5
    assert check_day(api, rid, day(6))["day_price"] == 298.5
    put(api, f"hotels/{hid}", {**HOTEL, "city": "成都", "revision": 1}, code=400)
    put(api, f"rooms/{rid}", {**ROOM, "kind": "special", "revision": 1}, code=400)
    put(api, f"hotels/{hid}", {**HOTEL, "active": False, "revision": 1})
    put(api, f"hotels/{hid}", {**HOTEL, "revision": 1}, code=409)
    assert check_day(api, rid, day(7))["available"] == 0
    assert not api.get("business/hotels", keyword=HOTEL["name"])["items"]
    put(api, f"hotels/{hid}", {**HOTEL, "revision": 2})
    put(api, f"rooms/{rid}", {**ROOM, "active": False, "revision": 1})
    assert check_day(api, rid, day(7))["available"] == 0
    assert len(api.get("business/hotels", keyword=HOTEL["name"])["items"]) == 1
    api.post("business/actions", {"kind": "book_room", "room_id": rid, "day": day(7)}, code=400)
    put(api, f"rooms/{rid}", {**ROOM, "revision": 2, "price": "589.90", "stock": 2})
    fresh = check_day(api, rid, day(6))
    assert fresh["day_price"] == 589.9 and fresh["available"] == 2
    with SessionLocal() as db:
        logs = db.scalars(select(AuditLog).where(AuditLog.action.like("inventory.%"))).all()
        assert {log.action for log in logs} == {
            "inventory.hotel.create",
            "inventory.hotel.update",
            "inventory.room.create",
            "inventory.room.update",
        }
        assert all("before" in log.detail and "after" in log.detail for log in logs)


def test_nightly_price_stock_preserve_and_reset(api):
    hid, rid = setup_room(api)
    url = f"rooms/{rid}/calendar"
    span = {"start": day(4), "end": day(6)}
    assert put(api, url, {**span, "revision": 1, "price": "427.32", "stock": 2}) == {"id": rid, "revision": 2}
    assert check_day(api, rid, day(3))["price_override"] is None
    assert check_day(api, rid, day(6))["day_price"] == 427.32
    put(api, url, {**span, "revision": 2, "price": None})
    assert check_day(api, rid, day(4))["day_price"] == 328.5
    assert check_day(api, rid, day(6))["day_stock"] == 2
    put(api, url, {**span, "revision": 3, "price": 377})
    put(api, url, {**span, "revision": 4, "stock": None})
    room = check_day(api, rid, day(5))
    assert room["stock_override"] is None and room["day_price"] == 377 and room["day_stock"] == 4
    quoted = api.get("business/hotels", day=day(5), keyword=HOTEL["name"])["items"][0]
    assert (
        quoted["price"] == room["day_price"]
        and quoted["stock"] == room["available"]
        and quoted["hotel_id"] == hid
    )
    put(api, url, {**span, "revision": 5, "stock": None, "price": None})
    with SessionLocal() as db:
        assert not db.scalar(select(RoomNight).where(RoomNight.room_id == rid))
        log = db.scalar(
            select(AuditLog).where(AuditLog.action == "inventory.room.calendar").order_by(AuditLog.id.desc())
        )
        assert log.detail["before"]["dates"][day(4)]["price_override"] == 377
        assert log.detail["after"]["dates"][day(4)]["price_override"] is None


def test_day_stock_never_below_reservations_atomic_range(api):
    _, rid = setup_room(api)
    url = f"rooms/{rid}/calendar"
    book(api, rid, day(20))
    sold = check_day(api, rid, day(20))
    assert sold["sold"] == 1 and sold["available"] == 3
    span = {"start": day(19), "end": day(21)}
    bad = put(api, url, {**span, "revision": 1, "stock": 0, "price": 250}, code=400)
    assert day(20) in bad["detail"]
    untouched = check_day(api, rid, day(19))
    assert (
        untouched["stock_override"] is None
        and untouched["price_override"] is None
        and untouched["revision"] == 1
    )
    put(api, f"rooms/{rid}", {**ROOM, "revision": 1, "stock": 0}, code=400)
    one = {"start": day(20), "end": day(20)}
    put(api, url, {**one, "revision": 1, "stock": 1})
    put(api, f"rooms/{rid}", {**ROOM, "stock": 0, "revision": 2})
    put(api, url, {**one, "revision": 3, "stock": None}, code=400)
    assert check_day(api, rid, day(20))["available"] == 0
    assert not api.get("business/hotels", keyword=HOTEL["name"], day=day(20))["items"]
    assert check_day(api, rid, day(21))["day_stock"] == 0


def test_inventory_perimeter(api):
    api.get("inventory/hotels", "traveler", 403)
    api.post("inventory/hotels", HOTEL, "guest", 403)
    api.get("inventory/hotels", "dali", 403, city="成都")
    assert api.get("inventory/hotels", "dali")["cities"] == ["大理"]
    api.post("inventory/hotels", {**HOTEL, "city": "成都"}, "dali", 403)
    foreign = api.get("inventory/hotels", "admin", city="成都")["items"][0]
    rid = foreign["rooms"][0]["id"]
    put(api, f"hotels/{foreign['id']}", {**HOTEL, "revision": 1}, "dali", 403)
    api.post(f"inventory/hotels/{foreign['id']}/rooms", ROOM, "dali", 403)
    put(api, f"rooms/{rid}", {**ROOM, "revision": 1}, "dali", 403)
    put(api, f"rooms/{rid}/calendar", dict(start=day(0), end=day(1), revision=1, price=219), "dali", 403)
    put(api, "rooms/9999999", {**ROOM, "revision": 1}, code=404)
    with SessionLocal() as db:
        assert not db.scalar(select(AuditLog).where(AuditLog.action.like("inventory.%")))


def test_incompatible_inputs(api):
    hid, rid = setup_room(api)
    url = f"rooms/{rid}/calendar"
    for update in [
        {"price": 0},
        {"price": 1.234},
        {"price": "NaN"},
        {"stock": -1},
        {"stock": 1.5},
        {"stock": True},
        {"stock": 10000},
        {"active": False},
    ]:
        put(api, url, dict(start=day(0), end=day(1), revision=1, **update), code=422)
    for a, b in [(0, -1), (0, 366), (0, 31), (9, 8)]:
        put(api, url, dict(start=day(a), end=day(b), revision=1, stock=0), code=400)
    put(api, url, dict(start=day(0), end=day(1), revision=1), code=400)
    put(api, f"rooms/{rid}", {**ROOM, "price": "99999970.00", "revision": 1}, code=400)
    api.post(f"inventory/hotels/{hid}/rooms", {**ROOM, "name": "  "}, "admin", 422)
    for update in [{"score": 5.1}, {"star_level": 0}, {"tags": ["湖景、海景"]}, {"name": "  "}, {"city": ""}]:
        api.post("inventory/hotels", {**HOTEL, **update}, "operator", 422)
    put(api, url, dict(start=day(335), end=day(365), revision=1, stock=0))
    assert check_day(api, rid, day(365))["day_stock"] == 0


def test_stale_revision_conflict_and_audit_rollback(api, monkeypatch):
    _, rid = setup_room(api)
    url = f"rooms/{rid}/calendar"
    payload = dict(start=day(0), end=day(0), revision=1, price=328)

    def write(price):
        return api.client.put(
            "/api/inventory/" + url, json={**payload, "price": price}, headers=api.tokens["operator"]
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(write, [350, 365])) == [200, 409]
    put(api, f"rooms/{rid}", {**ROOM, "revision": 1}, code=409)
    before = check_day(api, rid, day(0))

    def fail(*args):
        raise BusinessError("模拟审计异常")

    monkeypatch.setattr(inventory, "_audit", fail)
    put(api, url, {**payload, "revision": 2, "stock": 3}, code=400)
    assert before == check_day(api, rid, day(0))


def test_historical_names_frozen_before_first_rename(api):
    order = api.order()["order"]
    hotel = next(h for h in api.get("inventory/hotels", "operator")["items"] if h["id"] == order["hotel_id"])
    room = next(r for r in hotel["rooms"] if r["name"] == order["room_name"])
    put(api, f"rooms/{room['id']}", {**ROOM, "name": "星空房", "stock": room["stock"], "revision": 1})
    put(api, f"hotels/{hotel['id']}", {**HOTEL, "name": "朝雾酒店", "revision": 1})
    frozen = api.order()["order"]
    assert (frozen["hotel_name"], frozen["room_name"], frozen["amount"]) == (
        order["hotel_name"],
        order["room_name"],
        order["amount"],
    )
