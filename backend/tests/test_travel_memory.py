from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.travel import SavedTrip


def change(api, method, path, body=None, actor="traveler", status=200):
    result = api.client.request(method, "/api/trips/" + path, json=body, headers=api.tokens[actor])
    assert result.status_code == status, result.text
    return result.json()


def test_saved_preference_scope_updates_explicit_overrides_and_clear(api):
    assert api.get("trips/preferences") is None
    base = {"city": "丽江", "days": 3, "people": 2, "pace": "舒缓", "interests": ["摄影"], "budget": 1800}
    assert change(api, "PUT", "preferences", base) == base
    assert api.get("trips/options")["defaults"] == base
    assert api.get("trips/preferences", "guest") is None
    for forbidden in ["user_id", "notes", "start", "avoid"]:
        change(api, "PUT", "preferences", {**base, forbidden: "1234"}, status=422)
    first = api.chat("规划行程")
    p = first["itinerary"]["preferences"]
    assert all(p[k] == v for k, v in base.items())
    modified = api.chat("改成两天，预算不限，三人，紧凑一点", sid=first["session_id"])
    p = modified["itinerary"]["preferences"]
    assert p["days"] == 2 and p["people"] == 3 and p["budget"] is None and p["pace"] == "紧凑"
    second = api.chat("成都两日游")
    assert second["itinerary"]["preferences"]["people"] == 2
    assert second["itinerary"]["preferences"]["city"] == "成都"
    explicit = api.post("trips/plan", dict(city="成都", budget=None, interests=[]))["preferences"]
    assert explicit["days"] == 3 and explicit["interests"] == [] and explicit["budget"] is None
    assert api.get("trips/preferences") == base
    change(api, "DELETE", "preferences", actor="guest")
    assert api.get("trips/preferences") == base
    change(api, "DELETE", "preferences")
    assert api.get("trips/preferences") is None
    assert "城市" in api.chat("规划行程")["answer"]


def test_save_trip_snapshot_isolated_idempotent_and_allowlist(api):
    plan = api.post("trips/plan", dict(city="大理", notes="订单 XY1001"))
    prefs = {k: v for k, v in plan["preferences"].items() if k not in ("notes", "use_ai")}
    route = [[p["name"] for p in day["stops"]] for day in plan["days"]]
    body = {"preferences": prefs, "route": route}
    assert api.client.get("/api/trips/favorites").status_code == 401
    item = api.post("trips/favorites", body)
    ident = item["id"]
    assert not item["existing"]
    assert api.post("trips/favorites", body) == {"id": ident, "existing": True}
    assert len(api.get("trips/favorites")) == 1
    assert api.get("trips/favorites", "guest") == []
    for method in ["GET", "DELETE"]:
        change(api, method, f"favorites/{ident}", actor="guest", status=404)
    data = api.get(f"trips/favorites/{ident}")
    assert data["days"] == plan["days"] and data["cost"] == plan["cost"]
    with SessionLocal() as db:
        assert "XY1001" not in str(db.scalar(select(SavedTrip)).snapshot)
    api.post("trips/favorites", {**body, "user_id": 3}, code=422)
    api.post("trips/favorites", {**body, "preferences": {**prefs, "notes": "test"}}, code=422)
    api.post("trips/favorites", {**body, "route": [["额外站点"], route[1]]}, code=400)
    api.post("trips/favorites", {**body, "route": [route[0], route[0]]}, code=400)
    change(api, "DELETE", f"favorites/{ident}")
    assert not api.get("trips/favorites")
