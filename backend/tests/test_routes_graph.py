from datetime import date

import httpx
import pytest

from app.api import routes
from app.config import settings
from app.core.db import SessionLocal
from app.engines.rag import graph
from app.engines.rag.graph import REGIONS


def test_two_hop_graph_and_direct_evidence(api):
    g = api.get("rag/graph", start="武侯祠")
    assert g["nodes"] == 12 and g["edges"] >= 36
    assert any(len(p["path"]) == 2 for p in g["paths"])
    assert all(REGIONS[p["place"]] == "成都" for p in g["paths"])
    for link in g["paths"]:
        prev = g["start"]
        for step in link["path"]:
            source = g["citations"][step["ref"] - 1]
            assert prev in source["snippet"] and step["to"] in source["snippet"]
            prev = step["to"]
        assert prev == link["place"]
    result = api.chat("武侯祠附近有什么适合吃小吃的地方？")
    assert result["intent"] == "knowledge" and "锦里古街" in result["answer"]
    assert result["graph"]["topic"] == "美食" and result["citations"]
    assert "graph" not in api.chat("XY1001 在武侯祠附近能退订吗")
    assert api.client.get("/api/rag/graph").status_code == 401
    api.get("rag/graph", start="未知地点", code=400)
    with SessionLocal() as db:
        assert not graph.explore(db, "武侯祠", on_date=date(2010, 1, 1))["paths"]


def test_uploaded_edges_obey_city_and_active_version(api):
    def upload(text):
        result = api.client.post(
            "/api/documents",
            headers=api.tokens["admin"],
            data={"name": "测试连线", "source": "模拟", "city": "成都"},
            files={"file": ("模型.md", text.encode())},
        )
        assert result.status_code == 200

    upload("## 游览顺序\n武侯祠 → 成都大熊猫繁育研究基地\n武侯祠 → 木府")

    def paths():
        return api.get("rag/graph", start="武侯祠", relation="同线下一站")["paths"]

    assert any(p["place"] == "成都大熊猫繁育研究基地" for p in paths())
    assert all(p["place"] != "木府" for p in paths())
    upload("## 新版\n路线暂停")
    assert all(p["place"] != "成都大熊猫繁育研究基地" for p in paths())


@pytest.fixture
def road(monkeypatch):
    monkeypatch.setattr(settings, "routing_url", "https://route.example.org")
    monkeypatch.setattr(routes, "_next_request", 0)
    routes._cache.clear()
    yield {"stops": ["锦里古街", "人民公园"]}


def test_road_route_and_cache(api, monkeypatch, road):
    calls = []

    def handler(url, **kwargs):
        calls.append(url)
        assert "104.0475,30.64847;104.05494,30.65926" in url
        return httpx.Response(
            200,
            request=httpx.Request("GET", url),
            json={
                "code": "Ok",
                "waypoints": [{"distance": 4}, {"distance": 5}],
                "routes": [
                    {
                        "duration": 384,
                        "distance": 2456,
                        "geometry": {"coordinates": [[104.05, 30.65], [104.06, 30.66]]},
                        "legs": [{"distance": 2456, "duration": 384}],
                    }
                ],
            },
        )

    monkeypatch.setattr(routes.httpx, "get", handler)
    r = api.post("routes/driving", road)
    assert r["line"][0] == [30.65, 104.05] and r["minutes"] == 7
    assert api.post("routes/driving", road) == r and len(calls) == 1
    api.post("routes/driving", {"stops": road["stops"][::-1]}, code=429)
    api.post("routes/driving", {"stops": ["武侯祠", "木府"]}, code=400)
    api.post("routes/driving", {"stops": ["木府", "无效地点"]}, code=400)


def test_road_unavailable(api, monkeypatch, road):
    def fail(*args, **kwargs):
        raise httpx.ReadTimeout("timeout")

    monkeypatch.setattr(routes.httpx, "get", fail)
    api.post("routes/driving", road, code=503)
    monkeypatch.setattr(settings, "routing_url", "")
    api.post("routes/driving", road, code=503)
