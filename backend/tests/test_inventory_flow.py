"""运营配置到旅客查询、对话、预订、取消的端到端回归，均来自独立测试快照。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier

import pytest
from sqlalchemy import select

from app.core.common import today
from app.core.db import SessionLocal
from app.models import TravelOrder

HOTEL = {
    "city": "大理",
    "name": "云岚别院",
    "address": "古城演示路三号",
    "star_level": 4,
    "score": 4.8,
    "tags": ["早餐", "庭院"],
    "active": True,
}
ROOM = {"name": "松影双床房", "kind": "standard", "price": 310, "stock": 3, "active": True}


def update(api, path, revision, **fields):
    response = api.client.put(
        "/api/inventory/" + path, headers=api.tokens["operator"], json={**fields, "revision": revision}
    )
    assert response.status_code == 200, response.text[:300]
    return response.json()


def inventory(api, day, hotel_id, room_id):
    items = api.get("inventory/hotels", "operator", day=day, city="大理")["items"]
    hotel = next(h for h in items if h["id"] == hotel_id)
    room = next(r for r in hotel["rooms"] if r["id"] == room_id)
    return hotel, room


def rooms(api, day):
    return {r["room_id"]: r for r in api.get("business/hotels", city="大理", day=day)["items"]}


def preview(api, day, room_id, actor="traveler", code=200):
    return api.post("business/actions", {"kind": "book_room", "room_id": room_id, "day": day}, actor, code)


@pytest.fixture
def listing(api):
    hotel_id = api.post("inventory/hotels", HOTEL, "operator")["id"]
    room_id = api.post(f"inventory/hotels/{hotel_id}/rooms", ROOM, "operator")["id"]
    # 固定业务时钟下为周一，且避开所有种子订单。
    return hotel_id, room_id, (today() + timedelta(days=28)).isoformat()


@pytest.mark.parametrize("level", ["hotel", "room"])
def test_unlisted_hotel_or_room_blocks_search_and_stale_booking(api, listing, level):
    hid, rid, day = listing
    before = preview(api, day, rid)
    hotel, room = inventory(api, day, hid, rid)
    if level == "hotel":
        update(api, f"hotels/{hid}", hotel["revision"], **{**HOTEL, "active": False})
    else:
        update(api, f"rooms/{rid}", room["revision"], **{**ROOM, "active": False})
    assert rid not in rooms(api, day)
    stale = api.confirm(before)
    assert stale["status"] == "invalidated"
    preview(api, day, rid, code=400)
    assert api.get("business/orders", "operator", hotel_id=hid)["total"] == 0


def test_same_kind_rooms_and_chat_reference_distinct_inventory(api, listing):
    hid, rid, day = listing
    second = api.post(
        f"inventory/hotels/{hid}/rooms", {**ROOM, "name": "云台大床房", "price": 350}, "operator"
    )["id"]
    available = rooms(api, day)
    assert {available[key]["room_name"] for key in (rid, second)} == {"松影双床房", "云台大床房"}
    assert all(available[key]["kind"] == "standard" for key in (rid, second))
    response = api.chat(f"找大理云岚别院，{day}入住")
    assert response["intent"] == "hotel"
    ids = [r["room_id"] for r in response["rooms"]]
    assert sorted(ids) == sorted([rid, second])
    card = api.chat("帮我订第二个", sid=response["session_id"])["action"]
    assert card["params"]["room_id"] == ids[1]
    receipt = api.confirm(card)
    booked = api.order(receipt["result"]["order_no"])["order"]
    assert booked["room_name"] == available[ids[1]]["room_name"]
    assert booked["amount"] == available[ids[1]]["price"]
    after = rooms(api, day)
    assert (after[ids[0]]["stock"], after[ids[1]]["stock"]) == (3, 2)


@pytest.mark.parametrize("adjustment", ["base", "calendar"])
def test_reprice_invalidates_quote_without_creating_order(api, listing, adjustment):
    hid, rid, day = listing
    quote = preview(api, day, rid)
    assert Decimal(quote["params"]["price"]) == Decimal("310")
    _, room = inventory(api, day, hid, rid)
    if adjustment == "base":
        update(api, f"rooms/{rid}", room["revision"], **{**ROOM, "price": 388.25})
    else:
        update(api, f"rooms/{rid}/calendar", room["revision"], start=day, end=day, price=388.25)
    assert api.confirm(quote)["status"] == "invalidated"
    assert api.get("business/orders", "operator", hotel_id=hid)["total"] == 0
    price = rooms(api, day)[rid]["price"]
    assert price == 388.25
    receipt = api.confirm(preview(api, day, rid))
    assert api.order(receipt["result"]["order_no"])["order"]["amount"] == price
    if adjustment == "calendar":
        assert rooms(api, (today() + timedelta(days=29)).isoformat())[rid]["price"] == 310


def test_original_order_labels_and_amount_survive_catalog_edits(api, listing):
    hid, rid, day = listing
    sold = api.confirm(preview(api, day, rid))["result"]["order_no"]
    hotel, room = inventory(api, day, hid, rid)
    update(api, f"hotels/{hid}", hotel["revision"], **{**HOTEL, "name": "晴川别院"})
    _, room = inventory(api, day, hid, rid)
    update(api, f"rooms/{rid}", room["revision"], **{**ROOM, "name": "翠竹双床房", "price": 480})
    fresh = rooms(api, day)[rid]
    assert (fresh["hotel_name"], fresh["room_name"], fresh["price"]) == ("晴川别院", "翠竹双床房", 480)
    for actor in ("traveler", "operator"):
        detail = api.order(sold, actor)["order"]
        listed = api.get("business/orders", actor, order_no=sold)["items"][0]
        for row in (detail, listed):
            assert (row["hotel_name"], row["room_name"], row["amount"]) == ("云岚别院", "松影双床房", 310)
    cancel = api.preview(no=sold)
    assert cancel["params"]["hotel_name"] == "云岚别院" and cancel["params"]["room_name"] == "松影双床房"
    assert Decimal(cancel["params"]["refund_amount"]) == Decimal("310")


def test_last_room_race_replay_and_release(api, listing):
    hid, rid, day = listing
    _, room = inventory(api, day, hid, rid)
    update(api, f"rooms/{rid}/calendar", room["revision"], start=day, end=day, stock=1)
    assert rooms(api, day)[rid]["stock"] == 1
    cards = {actor: preview(api, day, rid, actor) for actor in ("traveler", "guest")}
    barrier = Barrier(2, timeout=10)

    def race(actor):
        barrier.wait()
        return api.confirm(cards[actor], actor)

    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = dict(zip(cards, pool.map(race, cards), strict=True))
    assert sorted(result["status"] for result in replies.values()) == ["invalidated", "succeeded"]
    winner = next(actor for actor, r in replies.items() if r["status"] == "succeeded")
    loser = next(actor for actor in replies if actor != winner)
    with SessionLocal() as db:
        order = db.scalars(select(TravelOrder).where(TravelOrder.room_id == rid)).one()
        assert order.order_no == replies[winner]["result"]["order_no"] and order.status == "paid"
    assert rid not in rooms(api, day)
    _, sold = inventory(api, day, hid, rid)
    assert (sold["sold"], sold["available"]) == (1, 0)
    assert api.confirm(cards[winner], winner)["replayed"]
    preview(api, day, rid, loser, 400)
    cancel = api.preview(actor=winner, no=order.order_no)
    assert api.confirm(cancel, winner)["status"] == "succeeded"
    assert api.confirm(cancel, winner)["replayed"]
    assert rooms(api, day)[rid]["stock"] == 1
    assert api.confirm(cards[loser], loser)["status"] == "invalidated"
    assert api.confirm(preview(api, day, rid, loser), loser)["status"] == "succeeded"
    assert rid not in rooms(api, day)
    assert rooms(api, (today() + timedelta(days=29)).isoformat())[rid]["stock"] == 3


def test_legacy_order_frozen_on_first_rename(api):
    original = api.order("XY1001")["order"]
    hid = original["hotel_id"]
    day = original["depart_date"]
    items = api.get("inventory/hotels", "operator", day=day, city="大理")["items"]
    hotel = next(h for h in items if h["id"] == hid)
    room = next(r for r in hotel["rooms"] if r["name"] == original["room_name"])
    # 种子订单模拟升级前未保存名称快照的存量记录，先改房名再改酒店名。
    fields = {k: room[k] for k in ("kind", "stock", "active")}
    update(api, f"rooms/{room['id']}", room["revision"], **fields, name="新装修大床房", price=588)
    fields = {k: hotel[k] for k in ("city", "address", "star_level", "score", "tags", "active")}
    update(api, f"hotels/{hid}", hotel["revision"], **fields, name="听风小筑")
    for no in ("XY1001", "XY1002"):
        saved = api.order(no)["order"]
        assert saved["hotel_name"] == original["hotel_name"]
        if no == "XY1001":
            assert saved["room_name"] == original["room_name"] and saved["amount"] == original["amount"]
        else:
            assert saved["room_name"] == "限时特价房"
    assert original["hotel_name"] in api.chat("核对订单 XY1001")["answer"]


def test_weekend_calendar_is_final_and_clearing_restores_base_price(api, listing):
    hid, rid, _ = listing
    friday = (today() + timedelta(days=32)).isoformat()
    assert rooms(api, friday)[rid]["price"] == 340
    _, room = inventory(api, friday, hid, rid)
    path = f"rooms/{rid}/calendar"
    changed = update(api, path, room["revision"], start=friday, end=friday, stock=2, price=299)
    assert rooms(api, friday)[rid]["price"] == 299
    offers = api.get("business/hotels", city="大理", day=friday, max_price=300)["items"]
    assert rid in {item["room_id"] for item in offers}
    changed = update(api, path, changed["revision"], start=friday, end=friday, price=None)
    current = rooms(api, friday)[rid]
    assert (current["stock"], current["price"]) == (2, 340)
    update(api, path, changed["revision"], start=friday, end=friday, stock=0)
    assert rid not in rooms(api, friday)
    preview(api, friday, rid, code=400)
