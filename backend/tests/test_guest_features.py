from datetime import timedelta
from decimal import Decimal
from io import BytesIO

import pytest
from PIL import Image
from sqlalchemy import select

from app.core.common import BusinessError, today
from app.core.db import transaction
from app.engines.guest import hold_coupon, release_coupon, reserve_coupon, unreserve_coupon
from app.models import ClaimedCoupon, User


def image():
    buffer = BytesIO()
    Image.new("RGB", (120, 80), "green").save(buffer, format="PNG")
    return ("photo.png", buffer.getvalue(), "image/png")


def send(api, path, actor="traveler", code=200, method="PUT", **kwargs):
    resp = api.client.request(method, "/api/guest/" + path, headers=api.tokens[actor], **kwargs)
    assert resp.status_code == code, resp.text[:160]
    return resp


def test_profile_avatar_only_owner(api):
    new = send(api, "profile", json={"name": "小树", "home_city": "广州", "bio": "喜欢短途摄影"}).json()
    assert new["name"] == "小树" and api.get("auth/me")["name"] == "小树"
    assert api.get("guest/profile", "guest")["bio"] == ""
    send(api, "profile", "operator", 403, json={"name": "旅行"})
    send(api, "avatar", code=400, files={"file": ("bad.png", b"123", "image/png")})
    url = send(api, "avatar", files={"file": image()}).json()["avatar_url"]
    resp = api.client.get(url, headers=api.tokens["traveler"])
    assert Image.open(BytesIO(resp.content)).size == (80, 80)
    assert api.client.get(url, headers=api.tokens["guest"]).status_code == 404
    assert not send(api, "avatar", method="DELETE").json()["avatar_url"]


def test_review_moderation_visibility_and_city(api):
    order = api.order("XY1004")["order"]
    path = f"orders/{order['order_id']}/review"
    body = {"content": "房间干净安静", "rating": 5}
    send(api, path, "guest", 400, "POST", data=body)
    send(api, path, code=400, method="POST", data=body, files={"images": ("bad.jpg", b"<svg>", "image/jpeg")})
    rid = send(api, path, method="POST", data=body, files={"images": image()}).json()["id"]
    send(api, path, code=409, method="POST", data=body)
    assert not api.get("guest/reviews", hotel_id=order["hotel_id"])
    assert not api.get("guest/manage/reviews", "dali")
    review = api.get("guest/manage/reviews", "operator")[0]
    assert review["id"] == rid and review["status"] == "pending"
    url = f"images/{review['images'][0]}"
    send(api, url, "guest", 404, "GET")
    send(api, url, "dali", 404, "GET")
    send(api, url, "operator", method="GET")
    audit = f"manage/reviews/{rid}"
    for actor, status in [("traveler", 403), ("dali", 404), ("operator", 200)]:
        send(api, audit, actor, status, json={"status": "approved", "revision": 1})
    send(api, audit, "admin", 409, json={"status": "approved", "revision": 1})
    send(api, audit + "/reply", "operator", json={"reply": "谢谢来访", "revision": 2})
    result = api.get("guest/reviews", "guest", hotel_id=order["hotel_id"])[0]
    assert result["reply"] == "谢谢来访" and "user_id" not in result and "order_id" not in result
    send(api, url, "guest", method="GET")
    send(api, audit, "operator", json={"status": "rejected", "reason": "需修改图片", "revision": 3})
    send(api, url, "guest", 404, "GET")
    send(api, path, method="POST", data=body)
    assert not api.get("guest/my-reviews")[0]["images"]
    upcoming = api.order()["order"]["order_id"]
    send(api, f"orders/{upcoming}/review", code=400, method="POST", data=body)


def offer():
    return dict(
        name="大理减免",
        city="大理",
        threshold=100,
        discount=30,
        quantity=1,
        start=today().isoformat(),
        end=(today() + timedelta(days=3)).isoformat(),
    )


def test_coupon_scoped_claim_discount_and_one_time_use(api):
    api.post("guest/manage/coupons", offer(), "traveler", 403)
    api.post("guest/manage/coupons", {**offer(), "city": "成都"}, "dali", 403)
    api.post("guest/manage/coupons", {**offer(), "hotel_id": 4}, "dali", 400)
    ident = api.post("guest/manage/coupons", {**offer(), "hotel_id": 1}, "dali")["id"]
    path = f"guest/coupons/{ident}/claim"
    claimed = api.post(path, {})["id"]
    assert api.post(path, {})["existing"]
    api.post(path, {}, "guest", 400)
    day = (today() + timedelta(days=23)).isoformat()
    room = api.get("business/hotels", city="大理", day=day)["items"][0]
    data = dict(kind="book_room", room_id=room["room_id"], day=day, coupon_id=claimed)
    api.post("business/actions", data, "guest", 400)
    api.post("business/actions", {**data, "room_id": 7}, code=400)
    card = api.post("business/actions", data)
    assert float(card["params"]["price"]) == room["price"] - 30
    assert api.get("guest/coupons")[0]["status"] == "available"
    assert api.confirm(card)["status"] == "succeeded"
    assert api.confirm(card)["replayed"]
    assert api.get("guest/coupons")[0]["status"] == "redeemed"
    assert api.get("guest/manage/coupons", "operator")[0]["redeemed"] == 1
    api.post("business/actions", data, code=400)


def test_reservation_and_failed_payment_release(api):
    ident = api.post("guest/manage/coupons", offer(), "operator")["id"]
    cid = api.post(f"guest/coupons/{ident}/claim", {})["id"]
    order_id = api.order()["order"]["order_id"]
    action_id = api.preview()["action_id"]
    with transaction() as db:
        uid = db.scalar(select(User.id).where(User.username == "traveler"))
        reserve_coupon(db, uid, cid, action_id)
        assert db.get(ClaimedCoupon, cid).status == "reserved"
        with pytest.raises(BusinessError):
            reserve_coupon(db, uid, cid, action_id + 1)
        unreserve_coupon(db, action_id)
        hold_coupon(db, uid, cid, order_id, Decimal("30"))
        assert db.get(ClaimedCoupon, cid).status == "held"
        release_coupon(db, order_id)
        assert db.get(ClaimedCoupon, cid).status == "available"


def test_stop_issuing_does_not_revoke_existing_claim_and_eligibility(api):
    api.post("guest/manage/coupons", {**offer(), "discount": 101}, "operator", 400)
    api.post(
        "guest/manage/coupons", {**offer(), "end": (today() - timedelta(days=1)).isoformat()}, "operator", 400
    )
    ident = api.post("guest/manage/coupons", {**offer(), "quantity": 3, "threshold": 500}, "operator")["id"]
    path = f"guest/coupons/{ident}/claim"
    claimed = api.post(path, {})["id"]
    send(api, f"manage/coupons/{ident}", "operator", json={"active": False})
    api.post(path, {}, "guest", 400)
    assert api.get("guest/coupons")[0]["status"] == "available"
    assert api.get("guest/coupons", "guest") == []
    api.post(
        "business/actions",
        dict(kind="book_room", room_id=1, day=(today() + timedelta(days=10)).isoformat(), coupon_id=claimed),
        code=400,
    )
    send(api, f"manage/coupons/{ident}", "operator", json={"active": True})
    assert api.post(path, {}, "guest")["id"] != claimed
