"""由 verify_mysql.py 在隔离子进程中调用。"""

import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from threading import Barrier

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _inventory_race(client, hotel_id: int) -> None:
    """同日仅一间：两个不同用户、不同确认卡、不同连接同时争抢，取消后释放。"""
    from sqlalchemy import select

    from app.core.common import today
    from app.core.db import SessionLocal
    from app.engines.biz import engine, service
    from app.models import TravelOrder, User

    login = client.post("/api/auth/login", json={"username": "operator", "password": "travel123"})
    headers = {"Authorization": "Bearer " + login.raise_for_status().json()["access_token"]}
    room = (
        client.post(
            f"/api/inventory/hotels/{hotel_id}/rooms",
            json={"name": "观云双床房", "kind": "standard", "price": 310, "stock": 3, "active": True},
            headers=headers,
        )
        .raise_for_status()
        .json()
    )
    rid = room["id"]
    day = today() + timedelta(days=35 - today().weekday())
    with SessionLocal() as db:
        users = list(db.scalars(select(User.id).where(User.username.in_(("traveler", "guest")))))
    assert len(users) == 2
    old = engine.prepare(users[0], "book_room", room_id=rid, day=day)
    client.put(
        f"/api/inventory/rooms/{rid}/calendar",
        json={
            "start": day.isoformat(),
            "end": day.isoformat(),
            "revision": room["revision"],
            "price": 499.25,
            "stock": 1,
        },
        headers=headers,
    ).raise_for_status()
    assert engine.confirm(users[0], old["action_id"], "confirm")["status"] == "invalidated"
    cards = {uid: engine.prepare(uid, "book_room", room_id=rid, day=day) for uid in users}
    assert all(Decimal(card["params"]["price"]) == Decimal("499.25") for card in cards.values())
    gate = Barrier(2, timeout=10)

    def confirm(uid):
        gate.wait()
        return engine.confirm(uid, cards[uid]["action_id"], "confirm")

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = dict(zip(users, pool.map(confirm, users), strict=True))
    assert sorted(r["status"] for r in results.values()) == ["invalidated", "succeeded"]
    winner = next(uid for uid in users if results[uid]["status"] == "succeeded")
    loser = next(uid for uid in users if uid != winner)
    order_id = results[winner]["result"]["order_id"]
    with SessionLocal() as db:
        order = db.scalars(
            select(TravelOrder).where(TravelOrder.room_id == rid, TravelOrder.depart_date == day)
        ).one()
        assert order.id == order_id and order.status == "paid" and order.amount == Decimal("499.25")
        assert order.app_user_id == db.get(User, winner).app_user_id
        assert not any(r["room_id"] == rid for r in service.search_hotels(db, day=day))
    cancel = engine.prepare(winner, "cancel_order", order_id=order_id)
    assert engine.confirm(winner, cancel["action_id"], "confirm")["status"] == "succeeded"
    new_card = engine.prepare(loser, "book_room", room_id=rid, day=day)
    assert engine.confirm(loser, new_card["action_id"], "confirm")["status"] == "succeeded"
    with SessionLocal() as db:
        assert service.free_stock(db, day)[rid] == 1
        assert db.get(TravelOrder, order_id).status == "cancelled"
    print("MySQL inventory: repricing, last room race, release and rebooking passed.", flush=True)


def run() -> None:
    if not os.environ.get("DATABASE_URL", "").startswith(
        "mysql+pymysql://demo_rw:"
    ) or "travel-isolated-" not in os.environ.get("DATA_DIR", ""):
        raise SystemExit("Only run via verify_mysql.py")
    from fastapi.testclient import TestClient
    from sqlalchemy import func, select, text
    from sqlalchemy.exc import SQLAlchemyError

    from app.core.common import today
    from app.core.db import SessionLocal, reporting
    from app.engines.biz import engine, service
    from app.engines.nl2sql.engine import GROUPS, METRICS, Plan, execute, overview
    from app.engines.rag.engine import publish
    from app.engines.rag.retriever import retrieve
    from app.main import app
    from app.models import AuditLog, OrderRefund, User

    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == "operator"))
        guest = db.scalar(select(User).where(User.username == "traveler"))
        order = service.require_order(db, guest, order_no="XY1001")
        assert service.list_orders(db, guest)["total"] == 5
        assert retrieve(db, "大理洱海", city="大理")[0]
    for key in METRICS:
        values = []
        for group in GROUPS:
            plan = Plan(metric=key, group=group, start=today().replace(day=1), end=today())
            values.append(execute(user, plan)["total"])
        assert len(set(values)) == 1
    assert (
        overview(user, plan.model_copy(update={"hotel_id": order.hotel_id, "metric": "refunded"}))["analysis"][
            "total"
        ]
        >= 150
    )
    comparison = execute(
        user,
        plan.model_copy(update={"metric": "refund_rate", "group": "hotel", "comparison": "环比"}),
        ["repurchase", "avg_order"],
    )
    for result in [comparison, *comparison["additional"]]:
        assert result["comparison"]["sql"] and all("change" in r for r in result["rows"])
    try:
        with reporting() as db:
            db.execute(text("SELECT id FROM chat_session LIMIT 0"))
    except SQLAlchemyError:
        print("Non-reporting table access denied as expected", flush=True)
    else:
        raise AssertionError("Unexpected read access")
    action = engine.prepare(guest.id, "cancel_order", order_id=order.id)
    with ThreadPoolExecutor(max_workers=6) as pool:
        replies = list(pool.map(lambda _: engine.confirm(guest.id, action["action_id"], "confirm"), range(6)))
    assert sum(not r.get("replayed") for r in replies) == 1
    with SessionLocal() as db:
        assert db.scalar(select(func.count(OrderRefund.id)).where(OrderRefund.order_id == order.id)) == 1
        assert db.scalar(select(func.count(AuditLog.id)).where(AuditLog.action == "action.replay")) == 5
    from scripts.mysql_commerce import run as verify_commerce

    with TestClient(app) as client:
        verify_commerce(client)
        _inventory_race(client, order.hotel_id)
        account = {"username": "mysql-trip-check", "password": "demo-password-1"}
        registered = client.post("/api/auth/register", json={**account, "name": "行程验证"}).raise_for_status()
        auth = {"Authorization": "Bearer " + registered.json()["access_token"]}
        pref = {"city": "成都", "days": 3, "people": 2, "interests": ["亲子"]}
        client.put("/api/trips/preferences", json=pref, headers=auth).raise_for_status()
        itinerary = (
            client.post("/api/trips/plan", json={"city": "成都"}, headers=auth).raise_for_status().json()
        )
        assert len(itinerary["days"]) == 3
        prefs = {k: v for k, v in itinerary["preferences"].items() if k not in ("notes", "use_ai")}
        body = {"preferences": prefs, "route": [[p["name"] for p in d["stops"]] for d in itinerary["days"]]}
        saved = client.post("/api/trips/favorites", json=body, headers=auth).raise_for_status().json()
        assert client.post("/api/trips/favorites", json=body, headers=auth).json()["existing"]
        assert client.get("/api/rag/graph", headers=auth, params={"start": "武侯祠"}).json()["paths"]
        changed = {"current_password": account["password"], "new_password": "demo-password-2"}
        client.post("/api/auth/password", json=changed, headers=auth).raise_for_status()
        assert client.get("/api/trips/favorites", headers=auth).status_code == 401
        account["password"] = changed["new_password"]
        new = client.post("/api/auth/login", json=account).raise_for_status().json()
        headers = {"Authorization": "Bearer " + new["access_token"]}
        assert client.get("/api/trips/preferences", headers=headers).json()["days"] == 3
        assert client.get("/api/trips/favorites", headers=headers).json()[0]["id"] == saved["id"]
        print("MySQL account, preferences, favorite replay, graph and password rotation passed.", flush=True)
    publish()
    print(
        f"MySQL passed: {len(METRICS) * len(GROUPS)} reports, scopes, concurrent confirmation, audit, RAG rebuild.",
        flush=True,
    )


if __name__ == "__main__":
    run()
