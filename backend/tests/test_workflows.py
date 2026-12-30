"""覆盖游客、运营、管理员三个视角；每例均从初始快照开始。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.core.common import now, today
from app.core.db import SessionLocal, transaction
from app.engines.biz import engine
from app.models import AuditLog, OrderRefund, PendingAction, Room, TravelOrder


def test_confirm_requires_consent_and_replays_once(api) -> None:
    card = api.preview()
    assert api.order()["order"]["status"] == "paid"
    assert not api.order()["refunds"]
    assert api.get("chat/actions/" + str(card["action_id"]))["status"] == "created"
    api.confirm(card, "guest", code=403)
    api.confirm(card, "admin", code=403)
    first = api.confirm(card)
    again = api.confirm(card)
    assert first["status"] == "succeeded"
    assert again["result"] == first["result"] and again["replayed"]
    detail = api.order()
    assert detail["order"]["status"] == "cancelled"
    assert len(detail["refunds"]) == 1
    assert detail["refunds"][0]["status"] == "applied"
    assert detail["refunds"][0]["processed_at"] is None
    audit = api.get("admin/audit", "admin", order_no="XY1001")
    assert [r["action"] for r in audit["items"]] == ["action.replay", "action.confirm", "action.create"]
    assert audit["items"][1]["detail"]["order_after"] == "cancelled"


def test_parallel_confirm_once(api) -> None:
    card = api.preview()
    with SessionLocal() as db:
        owner = db.get(PendingAction, card["action_id"]).user_id
    with ThreadPoolExecutor(8) as pool:
        replies = list(pool.map(lambda _: engine.confirm(owner, card["action_id"], "confirm"), range(12)))
    assert sum(not r.get("replayed") for r in replies) == 1
    assert len({r["result"]["refund_no"] for r in replies}) == 1
    assert len(api.order()["refunds"]) == 1


def test_concurrent_cards_for_one_order(api) -> None:
    a = api.preview("apply_refund", amount=30)
    b = api.preview("apply_refund", "operator", amount=30)
    with SessionLocal() as db:
        pairs = [(db.get(PendingAction, x["action_id"]).user_id, x["action_id"]) for x in (a, b)]
    with ThreadPoolExecutor(2) as pool:
        result = list(pool.map(lambda ids: engine.confirm(*ids, "confirm"), pairs))
    assert sorted(r["status"] for r in result) == ["invalidated", "succeeded"]
    assert len(api.order()["refunds"]) == 1


def test_partial_then_full_refund(api) -> None:
    for amount, balance, status in [("36.50", 331.5, "partial_refund"), ("331.50", 0, "refunded")]:
        card = api.preview("apply_refund", amount=amount, reason="行程变化 13912345678")
        assert api.confirm(card)["result"]["refund_status"] == "applied"
        record = api.order()["refunds"][0]
        assert record["reason"] == "行程变化 139****5678"
        api.preview("apply_refund", amount=1, code=400)
        api.preview("finish_refund", "operator", refund_id=record["refund_id"], code=400)
        api.preview("start_refund", refund_id=record["refund_id"], code=403)
        for operation, expected in (("start_refund", "processing"), ("finish_refund", "refunded")):
            task = api.preview(operation, "operator", refund_id=record["refund_id"])
            assert api.confirm(task, "operator")["result"]["refund_status"] == expected
            assert api.confirm(task, "operator")["replayed"]
        assert api.order()["order"]["balance"] == balance
        assert api.order()["order"]["status"] == status
        api.preview("apply_refund", amount=balance + 0.01, code=400)
    audit = api.get("admin/audit", "admin", order_no="XY1001")
    assert "13912345678" not in str(audit)
    assert len(api.order()["refunds"]) == 2


def test_reject_and_operator_rejection(api) -> None:
    card = api.preview()
    assert api.confirm(card, decision="reject")["status"] == "rejected"
    assert api.confirm(card)["status"] == "rejected"
    assert not api.order()["refunds"]
    api.confirm(api.preview("apply_refund", amount=20))
    r = api.order()["refunds"][0]
    decision = api.preview("reject_refund", "operator", refund_id=r["refund_id"])
    api.confirm(decision, "operator")
    assert api.order()["order"]["balance"] == 368 and api.order()["order"]["can_apply"]
    api.confirm(api.preview())
    r = api.order()["refunds"][0]
    api.preview("reject_refund", "operator", refund_id=r["refund_id"], code=400)


@pytest.mark.parametrize("field", ["status", "amount", "policy_id", "depart_date", "revision", "expires_at"])
def test_drift_or_expiry_prevents_write(api, field) -> None:
    card = api.preview()
    with transaction() as db:
        obj = db.get(TravelOrder, card["params"]["order_id"])
        if field == "expires_at":
            db.get(PendingAction, card["action_id"]).expires_at = now() - timedelta(seconds=1)
        elif field == "policy_id":
            obj.policy_id = db.scalar(select(TravelOrder.policy_id).where(TravelOrder.order_no == "XY1002"))
        else:
            setattr(
                obj,
                field,
                {"status": "completed", "amount": Decimal("371.50"), "depart_date": today(), "revision": 2}[
                    field
                ],
            )
    answer = api.confirm(card)
    assert answer["status"] == ("expired" if field == "expires_at" else "invalidated")
    assert not api.order()["refunds"]
    assert api.confirm(card)["replayed"]


def test_atomic_rollback_on_audit_failure(api, monkeypatch) -> None:
    card = api.preview()

    def fail(*args, **kwargs) -> None:
        raise RuntimeError("simulated storage failure")

    with SessionLocal() as db:
        actor = db.get(PendingAction, card["action_id"]).user_id
    with monkeypatch.context() as patch:
        patch.setattr(engine, "audit", fail)
        with pytest.raises(RuntimeError):
            engine.confirm(actor, card["action_id"], "confirm")
    assert not api.order()["refunds"]
    assert api.order()["order"]["status"] == "paid"
    assert api.confirm(card)["status"] == "succeeded"


def test_booking_and_last_room(api) -> None:
    day = (today() + timedelta(days=19)).isoformat()
    room = api.get("business/hotels", day=day, city="大理", free_cancel=True)["items"][0]
    with transaction() as db:
        db.get(Room, room["room_id"]).stock = 1
    data = {"kind": "book_room", "day": day, "room_id": room["room_id"]}
    a = api.post("business/actions", data)
    b = api.post("business/actions", data, "guest")
    first = api.confirm(a)
    assert first["status"] == "succeeded"
    assert api.confirm(b, "guest")["status"] == "invalidated"
    assert api.order(first["result"]["order_no"])["order"]["amount"] == room["price"]
    assert room["room_id"] not in {r["room_id"] for r in api.get("business/hotels", day=day)["items"]}
    assert api.confirm(a)["result"] == first["result"]
    api.post("business/actions", data, "operator", 403)


def test_hotel_rules_and_input_validation(api) -> None:
    api.preview(no="XY1002", code=400)
    api.preview(no="XY1004", code=400)
    api.preview("apply_refund", amount="100.153", code=422)
    api.preview("apply_refund", amount=-3, code=422)
    api.get("business/hotels", day=(today() - timedelta(days=1)).isoformat(), code=400)
    with SessionLocal() as db:
        assert db.scalar(select(func.count(PendingAction.id))) == 0
        assert db.scalar(select(func.count(AuditLog.id))) == 0
        assert db.scalar(select(func.count(OrderRefund.id)).where(OrderRefund.refund_no == "R3001A")) == 1
