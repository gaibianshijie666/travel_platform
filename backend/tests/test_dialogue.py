from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.core.common import today
from app.core.db import SessionLocal, transaction
from app.models import ChatTurn, PendingAction, User


def test_guest_ownership_all_channels(api) -> None:
    other = api.order("XY2001", "guest")["order"]
    assert api.get("business/orders", order_no=other["order_no"])["total"] == 0
    api.get(f"business/orders/{other['order_id']}", code=404)
    api.post("business/actions", {"order_id": other["order_id"], "kind": "cancel_order"}, code=400)
    response = api.chat("帮我取消 XY2001")
    assert "没有找到" in response["answer"] and "action" not in response
    assert "139" not in str(response)
    api.get("stats/overview", code=403)
    api.get("admin/audit", code=403)
    api.get("documents", code=403)
    api.post("askdata", {"question": "本月订单量"}, code=403)
    assert "无权" in api.chat("上月有多少退款")["answer"]


def test_operator_city_scope(api) -> None:
    orders = api.get("business/orders", "dali", size=100)
    assert all(r["city"] == "大理" for r in orders["items"])
    assert api.get("business/orders", "dali", city="成都")["total"] == 0
    api.get("stats/overview", "dali", 403, city="成都")
    assert api.get("stats/overview", "dali")["analysis"]["scope"] == "大理"
    assert "没有找到" in api.chat("帮我取消订单 XY1003", "dali")["answer"]
    assert "无权" not in api.chat("查看 XY1001", "dali")["answer"]
    api.get("documents", "operator", code=403)


def test_change_identity_revokes_token_sessions_actions(api) -> None:
    response = api.chat("取消订单 XY1001", "operator")
    profile = api.get("auth/me", "operator")
    url = "/api/admin/users/" + str(profile["id"])
    denied = api.client.put(url, headers=api.tokens["operator"], json={"role": "operator", "is_active": False})
    assert denied.status_code == 403
    allowed = api.client.put(
        url, headers=api.tokens["admin"], json={"role": "operator", "is_active": True, "scope_city": "成都"}
    )
    assert allowed.status_code == 200
    api.get("auth/me", "operator", code=401)
    api.confirm(response["action"], "operator", code=401)
    new = api.client.post("/api/auth/login", json={"username": "operator", "password": "travel123"}).json()
    auth = {"Authorization": "Bearer " + new["access_token"]}
    assert api.client.get("/api/chat/sessions", headers=auth).json() == []
    assert api.client.get(f"/api/chat/sessions/{response['session_id']}", headers=auth).status_code == 404
    assert api.client.get("/api/business/actions", headers=auth).json() == []
    assert api.order()["order"]["status"] == "paid"


def test_disabled_and_broken_permissions(api) -> None:
    assert api.client.get("/api/auth/me").status_code == 401
    assert (
        api.client.post("/api/auth/login", json={"username": "admin", "password": "bad-password"}).status_code
        == 401
    )
    with transaction() as db:
        db.scalar(select(User).where(User.username == "traveler")).is_active = False
        db.scalar(select(User).where(User.username == "admin")).role.permissions = "invalid"
    api.get("auth/me", code=401)
    api.get("admin/users", "admin", 403)
    assert api.get("business/orders", "admin")["total"] == 0


def test_inquiry_switch_and_resume(api) -> None:
    inquiry = api.chat("XY1001 明天入住还能免费取消吗？")
    assert "action" not in inquiry and "368.00" in inquiry["answer"]
    assert "普通房" in inquiry["citations"][0]["document_name"]
    sid = inquiry["session_id"]
    intent = api.chat("帮我取消订单", sid=sid)
    selected = api.chat("改查 XY1002，这一笔呢", sid=sid)
    assert "特价房" in selected["answer"] and "不可取消" in selected["answer"]
    assert api.confirm(intent["action"])["status"] == "invalidated"
    assert not api.order()["refunds"]
    saved = api.get(f"chat/sessions/{sid}")
    assert saved["turns"][1]["action"]["status"] == "invalidated"
    api.get(f"chat/sessions/{sid}", "guest", 404)
    api.get("chat/requests/" + intent["request_id"], "guest", 404)
    api.post("chat/stream", {"message": "帮我取消", "session_id": sid}, "guest", 404)


def test_request_id_unique_and_idempotent(api) -> None:
    rid = "recover-0001"
    first = api.chat("申请退款 XY1001 20元", rid=rid)
    resumed = api.chat("申请退款 XY1001 20元", rid=rid)
    assert first["action"]["params"]["refund_amount"] == "20.00"
    assert resumed["replayed"] and resumed["action"] == first["action"]
    api.post("chat/stream", {"request_id": rid, "message": "另一条消息"}, code=409)
    with SessionLocal() as db:
        assert (
            db.scalar(select(func.count(ChatTurn.id))) == db.scalar(select(func.count(PendingAction.id))) == 1
        )
    answer = api.confirm(first["action"])
    restored = api.get("chat/requests/" + rid)
    assert restored["action"]["receipt"] == answer


def test_question_negation_and_multiple_matches(api) -> None:
    for message in [
        "不要取消 XY1001",
        "XY1001 如果退订会扣多少钱",
        "XY1001 申请退款需要多久？",
        "XY1001 和 XY1002 帮我取消",
        "帮我退款",
        "我不想退订 XY1001",
    ]:
        assert "action" not in api.chat(message)
    listing = api.chat("查看我的订单")
    assert len(listing["orders"]) == 5
    result = api.chat("第二笔", sid=listing["session_id"])
    assert result["orders"][0]["order_no"] == listing["orders"][1]["order_no"]


def test_hotel_search_retains_only_relevant_filters(api) -> None:
    day = (today() + timedelta(days=14)).isoformat()
    first = api.chat("找大理400元以内的酒店")
    second = api.chat("改成" + day + "入住", sid=first["session_id"])
    third = api.chat("只要可免费取消的", sid=first["session_id"])
    assert second["filters"]["max_price"] == 400
    assert len(third["rooms"]) > 0
    assert all(
        r["city"] == "大理" and r["price"] <= 400 and r["policy"]["free_cancel"] and r["depart_date"] == day
        for r in third["rooms"]
    )
    book = api.chat("帮我订第一个", sid=first["session_id"])
    assert book["action"]["params"]["depart_date"] == day
    assert book["action"]["params"]["room_id"] == third["rooms"][0]["room_id"]
    api.confirm(book["action"], decision="reject")
    assert "同名酒店" in api.chat("帮我找听澜小筑")["answer"]


def test_order_page_switch(api) -> None:
    card = api.preview()
    other = api.order("XY1002")["order"]
    api.post(f"business/orders/{other['order_id']}/select", {})
    assert api.confirm(card)["status"] == "invalidated"


@pytest.mark.parametrize("invalid", ["", "    ", "a" * 1201])
def test_chat_validates_input(api, invalid) -> None:
    api.post("chat/stream", {"message": invalid}, code=422)


def test_switching_between_chat_and_detail_invalidates_only_own_other_order(api) -> None:
    card = api.chat("帮我取消 XY1001")["action"]
    other_user = api.chat("帮我取消 XY1001", "operator")["action"]
    same = api.order("XY1001")["order"]["order_id"]
    api.post(f"business/orders/{same}/select", {})
    assert api.get("chat/actions/" + str(card["action_id"]))["status"] == "created"
    other = api.order("XY1002")["order"]["order_id"]
    api.post(f"business/orders/{other}/select", {})
    assert api.confirm(card)["status"] == "invalidated"
    assert api.get("chat/actions/" + str(other_user["action_id"]), "operator")["status"] == "created"
    page_card = api.preview()
    api.chat("核对 XY1002 的条款")
    assert api.confirm(page_card)["status"] == "invalidated"
    assert not api.order()["refunds"]


def test_city_order_number_and_booking_rule_are_not_interchangeable(api) -> None:
    result = api.chat("我想查在成都订的酒店订单")
    assert result["orders"][0]["city"] == "成都"
    second = api.chat("换一笔订单，查 XY1001", sid=result["session_id"])
    assert second["orders"][0]["city"] == "大理" and second["orders"][0]["kind"] == "standard"
    assert second["citations"][0]["document_name"] == "普通房退订规则"


def test_opening_question_computes_deadline_and_keeps_room_exception(api, monkeypatch) -> None:
    from datetime import datetime

    from app.core import policy

    first = api.chat("明天入住的房间还能免费取消吗？")
    assert "2026-12-28 18:00" in first["answer"] and "特价房" in first["answer"]
    assert "action" not in first
    other = api.chat("那特价房呢", sid=first["session_id"])
    assert "不可取消" in other["answer"] and "普通房退订规则" not in other["answer"]
    monkeypatch.setattr(policy, "now", lambda: datetime(2026, 12, 28, 18, 0, 0))
    expired = api.chat("明天入住的普通房还能免费取消吗？")
    assert "已过免费取消窗口" in expired["answer"] and "action" not in expired


def test_thirty_days_means_thirty_days(api) -> None:
    reply = api.chat("最近三十天的订单量趋势", "operator")
    assert len(reply["analysis"]["rows"]) == 30
