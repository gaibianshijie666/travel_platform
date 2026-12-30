"""显式执行少量线上请求。在隔离临时库中测 SSE、自然语言筛选和引用问答。"""

import json
import os
import sys
import tempfile
from pathlib import Path
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def verify(tmp: str) -> None:
    os.environ.update(
        DATA_DIR=tmp, DATABASE_URL="", DATABASE_URL_READONLY="", DEMO_ENABLED="true", VECTOR_STORE="sql"
    )
    from fastapi.testclient import TestClient

    from app.config import settings
    from app.core.db import engine, readonly_engine
    from app.main import app

    if not settings.llm_api_key:
        raise SystemExit("未配置 DeepSeek Key，已跳过。")
    questions = ["你好", "想在大理住一晚，每晚三百元以内", "大理洱海环湖怎么玩？"]
    results = []
    with TestClient(app) as client:
        token = client.post("/api/auth/login", json={"username": "traveler", "password": "travel123"}).json()[
            "access_token"
        ]
        headers = {"Authorization": "Bearer " + token}
        for q in questions:
            t0 = perf_counter()
            response = client.post("/api/chat/stream", headers=headers, json={"message": q})
            frames = [
                (item.splitlines()[0][7:], json.loads(item.splitlines()[1][6:]))
                for item in response.text.strip().split("\n\n")
                if item.startswith("event:")
            ]
            assert frames[-1][0] == "done" and frames[-1][1]["status"] == "completed"
            turn = client.get("/api/chat/requests/" + frames[-1][1]["request_id"], headers=headers).json()
            assert turn["answer"] == "".join(data["delta"] for event, data in frames if event == "token")
            calls = turn.get("model_calls", [])
            result = {
                "question": q,
                "intent": turn["intent"],
                "first_token_ms": turn["first_token_ms"],
                "elapsed_ms": round((perf_counter() - t0) * 1000),
                "frames": sum(k == "token" for k, _ in frames),
                "references": len(turn.get("citations", [])),
                "model_calls": calls,
                "excerpt": turn["answer"][:155],
            }
            print(json.dumps(result, ensure_ascii=False), flush=True)
            results.append(result)
            assert calls and all(
                c["ok"]
                and c["thinking"] is False
                and c["response_model"] == "deepseek-flash"
                and c.get("reasoning_tokens") in (0, None)
                for c in calls
            )
            if q == questions[1]:
                assert turn["filters"]["max_price"] == 300 and turn["rooms"]
            if q == questions[2]:
                assert turn["citations"] and not turn.get("note") and "[1]" in turn["answer"]
    engine.dispose()
    readonly_engine.dispose()
    if "--record" in sys.argv:
        path = Path(__file__).resolve().parents[2] / "docs" / "deepseek-check.json"
        path.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="xingyu-ds-") as directory:
        verify(directory)
