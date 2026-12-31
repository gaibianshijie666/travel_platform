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


def test_web_followups_change_one_slot(api, monkeypatch):
    sent = []

    def fake(messages):
        sent.append(messages[-1]["content"])
        return message("https://example.org/weather")

    monkeypatch.setattr(llm, "web_search", fake)
    start = api.chat("大理明天冷不冷？")
    sid = start["session_id"]
    for q in ("那丽江呢？", "后天呢？", "故宫明天几点关门？", "大理今天的空气质量如何？"):
        assert api.chat(q, sid=sid)["intent"] == "web"
    assert sent[1:4] == ["丽江明天冷不冷？", "丽江后天冷不冷？", "故宫明天几点关门？"]
    assert "故宫" not in sent[-1]
    missing = api.chat("明天天气如何？")
    assert "地名" in missing["answer"] and len(sent) == 5
    api.chat("成都", sid=missing["session_id"])
    assert sent[-1] == "成都明天天气如何？"


def test_semantic_web_route_and_boundaries(api, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "llm_api_key", "fixture")
    monkeypatch.setattr(llm, "chat", lambda *a, **kw: '{"intent":"web","confidence":0.91}')
    monkeypatch.setattr(llm, "web_search", lambda _: message("https://example.org/notice"))
    assert api.chat("武大樱花这两天到盛花期了吗")["intent"] == "web"
    for q in ("查订单 XY1001", "能否取消房间", "找300以内的房型", "联网查营收", "手机号 13900001234"):
        assert classify(q, {})[0] != "web"
    monkeypatch.setattr(llm, "chat", lambda *a, **kw: '{"intent":"web","confidence":0.25}')
    assert classify("这边呢", {})[0] == "clarify"
    monkeypatch.setattr(llm, "chat", lambda *a, **kw: "[]")
    assert classify("大理怎么玩", {})[0] == "knowledge"


def test_resume_hotel_and_change_city(api, monkeypatch):
    monkeypatch.setattr(llm, "web_search", lambda _: message("https://example.org/weather"))
    first = api.chat("找大理明天400元以内的酒店")
    sid = first["session_id"]
    assert api.chat("那丽江呢？", sid=sid)["filters"]["city"] == "丽江"
    assert api.chat("成都天气如何", sid=sid)["intent"] == "web"
    resumed = api.chat("继续看刚才的酒店，只要可退的", sid=sid)["filters"]
    assert resumed["city"] == "丽江" and resumed["max_price"] == 400 and resumed["free_cancel"]
    assert resumed["day"] == first["filters"]["day"]
    reset = api.chat("重新找大理的酒店", sid=sid)["filters"]
    assert reset["city"] == "大理" and reset["max_price"] is None and not reset["free_cancel"]
    api.chat("成都有哪些美食", sid=sid)
    moved = api.chat("那大理呢", sid=sid)
    assert moved["intent"] == "knowledge" and "大理美食" in moved["citations"][0]["heading_path"]
