"""本地替身只模拟 API 协议，不加载任何本地模型。线上检查由独立脚本显式运行。"""

import json

import httpx
import pytest

from app.config import settings
from app.core import llm


def test_default_offline(api) -> None:
    mode = api.client.get("/api/auth/mode").json()
    assert mode["thinking"] is False and not mode["model"]
    with pytest.raises(llm.LLMError):
        llm.chat([{"role": "user", "content": "test"}])


def test_every_request_disables_thinking(api, monkeypatch) -> None:
    requests = []

    def respond(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://api.deepseek.com/chat/completions"
        body = json.loads(request.content)
        requests.append(body)
        base = {"id": "r1", "model": "deepseek-flash", "created": 1}
        if body["stream"]:
            data = [
                {**base, "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {"content": s}}]}
                for s in ["你好", "，欢迎"]
            ]
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                text="".join("data: " + json.dumps(row) + "\n\n" for row in data) + "data: [DONE]\n\n",
            )
        text = json.dumps({"intent": "hotel", "confidence": 0.97, "city": "大理", "max_price": 300})
        return httpx.Response(
            200,
            json={
                **base,
                "object": "chat.completion",
                "choices": [
                    {"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}
                ],
            },
        )

    monkeypatch.setattr(settings, "llm_api_key", "protocol-fixture")
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        fake = llm.OpenAI(base_url=settings.llm_base_url, api_key=settings.llm_api_key, http_client=http)
        monkeypatch.setattr(llm, "_get_client", lambda: fake)
        answer = api.chat("你好")
        assert answer["answer"] == "你好，欢迎" and answer["model_calls"][0]["ok"]
        travel = api.chat("大理三百元以内的酒店")
        assert travel["filters"]["max_price"] == 300
        assert len(requests) == 2
        assert requests[0]["stream"] and requests[1]["response_format"] == {"type": "json_object"}
        assert all(r["model"] == "deepseek-flash" and r["thinking"] == {"type": "disabled"} for r in requests)
        api.chat("帮我取消订单 XY1001")
        assert len(requests) == 2
        assert "protocol-fixture" not in str(api.client.get("/api/auth/mode").json())


def test_model_failure_has_no_side_effects(api, monkeypatch) -> None:
    monkeypatch.setattr(settings, "llm_api_key", "protocol-fixture")

    def broken(*args, **kwargs):
        raise llm.LLMError("上游不可用")

    monkeypatch.setattr(llm, "chat", broken)
    reply = api.chat("大理洱海环湖怎么玩")
    assert "洱海" in reply["answer"] and reply["citations"]
    assert "暂不可用" in reply["note"] or "原文" in reply["note"]
    assert not api.get("business/actions")
