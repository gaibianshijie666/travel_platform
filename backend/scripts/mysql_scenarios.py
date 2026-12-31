"""由 verify_mysql.py 在隔离子进程中调用。"""

import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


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
    with TestClient(app) as client:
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
