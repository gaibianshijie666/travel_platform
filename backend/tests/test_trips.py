import pytest

from app.config import settings
from app.core import llm
from app.engines.places import PLACES
from app.engines.rag.guides import guides
from app.engines.trips import Preferences, plan


@pytest.mark.parametrize("city", list(PLACES))
def test_trip_constraints(city):
    result = plan(Preferences(city=city, days=4, people=2, budget=1700, interests=["自然", "亲子"]))
    assert len(result["days"]) == 4
    assert sum(day["cost"] for day in result["days"]) == result["cost"] <= 1700
    assert sum(result[k] for k in ("meals", "transit", "activity")) == result["cost"]
    seen = set()
    for day in result["days"]:
        assert day["stops"]
        last = "00:00"
        for stop in day["stops"]:
            assert stop["name"] not in seen and stop in [dict(stop, **p) for p in PLACES[city]]
            seen.add(stop["name"])
            assert last < stop["arrival"] < stop["leave"] <= "18:00"
            last = stop["leave"]
            assert 15 < stop["lat"] < 40 and 95 < stop["lon"] < 115


def test_trip_api_and_followup(api):
    assert api.client.get("/api/trips/options").status_code == 401
    assert len(api.get("trips/options")["cities"]) == 5
    for data in [{"city": "长沙"}, {"city": "大理", "days": -1}, {"city": "大理", "people": 0}]:
        api.post("trips/plan", data, code=422)
    api.post("trips/plan", {"city": "大理", "budget": 10}, code=400)
    t = api.chat("帮我规划三日游，两个人，预算1400元")
    assert "城市" in t["answer"]
    trip = api.chat("西安", sid=t["session_id"])["itinerary"]
    assert trip["preferences"]["people"] == 2 and len(trip["days"]) == 3
    old = trip["days"][0]["stops"][0]["name"]
    changed = api.chat(f"去掉{old}，少一天，节奏轻松些", sid=t["session_id"])["itinerary"]
    assert changed["preferences"]["pace"] == "舒缓"
    assert changed["preferences"]["budget"] == 1400 and len(changed["days"]) == 2
    assert all(p["name"] != old for d in changed["days"] for p in d["stops"])
    assert api.chat("看我的订单", sid=t["session_id"])["intent"] == "order"
    assert api.chat("大理三日游，预算10元")["answer"].startswith("当前预算不足")


def test_model_can_only_rank_existing_places(api, monkeypatch):
    monkeypatch.setattr(settings, "llm_api_key", "fixture")
    monkeypatch.setattr(llm, "chat", lambda *a, **kw: '{"picks":["不存在的店","锦里古街","锦里古街"]}')
    output = api.post("trips/plan", dict(city="成都", days=1, interests=["美食"]))
    assert "DeepSeek" in output["mode"] and "不存在的店" not in str(output)
    assert "锦里古街" in str(output["days"])
    monkeypatch.setattr(llm, "chat", lambda *a, **kw: "{}")
    assert "本地规划" in api.chat("安排成都三日游")["itinerary"]["mode"]
    assert "跳过" in api.post("trips/plan", dict(city="成都", notes="订单 XY1001"))["mode"]


def test_guides_and_comparison_scope(api):
    assert len(list(guides())) == 80
    data = api.get("documents", "admin")
    assert data["total"] == 100 and data["index"]["chunk_count"] >= 500
    result = api.chat("上月各城市的退款率和复购率同比", "dali")["analysis"]
    assert result["plan"]["metric"] == "refund_rate"
    assert result["additional"][0]["plan"]["metric"] == "repurchase"
    for entry in [result, *result["additional"]]:
        assert entry["scope"] == "大理"
        assert entry["comparison"]["start"] == "2025-11-01" and entry["comparison"]["end"] == "2025-11-30"
        assert "大理" in entry["comparison"]["sql"] and 0 <= entry["total"] <= 100
    assert result["comparison"]["total"] is None
    multi = api.chat("本月营收和复购率环比", "operator")
    grouped = api.chat("按酒店分组呢", "operator", sid=multi["session_id"])["analysis"]
    assert grouped["additional"][0]["plan"]["metric"] == "repurchase"
    assert all("change" in row for row in grouped["rows"])
    t = api.chat("本月营收比上个月增长了多少", "operator")["analysis"]
    assert t["comparison"]["end"] == "2026-11-28" and t["comparison"]["total"] > 0
    base = api.get("stats/overview", "operator", comparison="同比")["analysis"]
    assert base["comparison"]["growth"] is None
    api.post("askdata", dict(question="成都各酒店的退款率和营收"), "dali", 403)
