from app.core import llm
from app.engines.web import citations, published_date
from app.orchestrator.language import classify


def message(url):
    call = {
        "type": "deepseek_web_search",
        "status": "completed",
        "sources": [{"url": url, "title": "天气预报", "published_at": "2026-12-28T09:00:00"}],
    }
    return {
        "content": "晴。",
        "server_tool_calls": [{"calls": [call]}],
        "annotations": [{"url_citation": {"url": url}}] * 2,
    }


def test_weather_and_notice(api, monkeypatch):
    requests = []

    def fake(messages):
        requests.append(messages[-1]["content"])
        return message("https://example.org/weather")

    monkeypatch.setattr(llm, "web_search", fake)
    order = api.chat("查看订单 XY1001")
    weather = api.chat("大理今天天气如何？", sid=order["session_id"])
    assert weather["intent"] == "web" and len(weather["citations"]) == 1
    assert "北京时间" in weather["note"] and weather["citations"][0]["source"] == "example.org"
    assert api.chat("那明天呢？", sid=weather["session_id"])["answer"] == "晴。"
    assert "大理" in requests[-1] and "XY1001" not in str(requests)
    assert api.chat("故宫博物院最新公告")["intent"] == "web"
    assert classify("大理天气，订单 XY1001", {})[0] == "order"
    assert classify("联网查上月营收", {})[0] == "data"
    assert classify("大理洱海怎么玩", {})[0] == "knowledge"


def test_beijing_date():
    assert published_date("2026-12-29T17:00:00Z") == "2026-12-30"
    assert published_date("2026-12-29") == "2026-12-29"
    assert published_date(None) == ""


def test_fail_closed(api, monkeypatch):
    assert "未配置" in api.chat("北京天气")["answer"]
    assert "请去掉" in api.chat("大理天气 test@example.com")["answer"]
    monkeypatch.setattr(llm, "web_search", lambda _: {"content": "晴。"})
    assert "可核验" in api.chat("故宫今天开放吗")["answer"]
    for url in ("javascript:alert(1)", "https://user@host.com", "https://[bad"):
        assert not citations(message(url))
    data = message("https://example.org/")
    data["server_tool_calls"][0]["calls"][0]["status"] = "failed"
    assert not citations(data)
