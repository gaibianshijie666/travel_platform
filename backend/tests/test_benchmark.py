"""基准统计与业务校验只用本地替身，避免把负载测试混入单元测试。"""

import asyncio
import json

import httpx
import pytest

from scripts.benchmark import main, percentiles, phase


def test_nearest_rank_with_missing_samples():
    assert percentiles([]) is None
    assert percentiles(iter([2.5])) == {"p50": 2.5, "p95": 2.5, "p99": 2.5}
    assert percentiles(reversed(range(1, 101))) == {"p50": 50, "p95": 95, "p99": 99}


def test_http_ok_does_not_mask_incorrect_results():
    responses = iter(
        [
            httpx.Response(200, json={"items": []}),
            httpx.Response(503),
            httpx.Response(
                200,
                json={"items": [{"city": "大理", "stock": 1, "price": 380, "policy": {"free_cancel": True}}]},
            ),
        ]
    )

    async def check():
        transport = httpx.MockTransport(lambda _: next(responses))
        async with httpx.AsyncClient(base_url="http://127.0.0.1", transport=transport) as client:
            return await phase(client, "hotels", {}, 3, 2)

    summary = asyncio.run(check())
    assert summary["success"] == 1
    assert summary["errors"] == {"invalid_result": 1, "http_503": 1}
    assert summary["error_pct"] == 66.667


def test_partial_sse_is_not_a_valid_timing():
    def respond(request):
        request_id = json.loads(request.content)["request_id"]
        events = [
            ("session", {"request_id": request_id}),
            ("token", {"delta": "¥368.00"}),
        ]
        if request.headers.get("complete"):
            events.append(("done", {"status": "completed", "request_id": request_id, "intent": "order"}))
        return httpx.Response(
            200,
            text="".join("event: " + key + "\ndata: " + json.dumps(value) + "\n\n" for key, value in events),
        )

    async def check():
        async with httpx.AsyncClient(
            base_url="http://127.0.0.1", transport=httpx.MockTransport(respond)
        ) as client:
            partial = await phase(client, "chat_sse", {}, 1, 1)
            full = await phase(client, "chat_sse", {"complete": "yes"}, 1, 1)
            assert partial["success"] == 0 and partial["first_token_ms"] is None
            assert full["success"] == 1
            assert full["first_token_ms"]["p50"] <= full["latency_ms"]["p50"]

    asyncio.run(check())


@pytest.mark.parametrize(
    "args", [["--concurrency", "9"], ["--samples", "0"], ["--url", "http://127.0.0.1:8835"]]
)
def test_cli_rejects_invalid_load_and_external_targets(monkeypatch, args):
    monkeypatch.setattr("sys.argv", ["benchmark.py", "--output", "stats.json", *args])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
