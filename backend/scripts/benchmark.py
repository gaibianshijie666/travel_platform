"""在独立进程与一次性 SQLite 库上运行低并发回环 HTTP 基准，不连接日常服务或在线模型。"""

import argparse
import asyncio
import json
import math
import multiprocessing
import os
import platform
import secrets
import socket
import sys
import tempfile
import threading
import time
from collections import Counter
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
import uvicorn

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = ("hotels", "orders", "itinerary", "overview", "knowledge", "chat_sse")


def serve(directory: str, profile: str, pipe) -> None:
    # spawn 创建新解释器。环境和签名密钥均在导入应用前替换。
    os.environ.update(
        DATA_DIR=directory,
        DATABASE_URL="",
        DATABASE_URL_READONLY="",
        JWT_SECRET=secrets.token_hex(48),
        PAYMENT_MODE="demo",
        SMS_ENABLED="false",
        LLM_API_KEY="",
        DEMO_ENABLED="true",
        BGE_DIR=str(ROOT.parent / ".local" / "bge-m3"),
        EMBEDDING_BACKEND="bge-m3" if profile == "semantic" else "features",
        VECTOR_STORE="chroma" if profile == "semantic" else "sql",
    )
    sys.path.insert(0, str(ROOT))
    from sqlalchemy import func, select

    from app.bootstrap import initialize
    from app.config import settings
    from app.core import common
    from app.core.db import SessionLocal, engine, readonly_engine
    from app.main import app
    from app.models import Chunk, Document, KnowledgeIndex, TravelOrder
    from scripts.evaluate import Frozen

    expected = Path(directory) / "travel.sqlite3"
    if (
        settings.llm_api_key
        or settings.data_dir != expected.parent
        or any(
            db.dialect.name != "sqlite" or Path(db.url.database).resolve() != expected
            for db in (engine, readonly_engine)
        )
    ):
        raise RuntimeError("隔离环境不符合要求")

    with patch.object(common, "datetime", Frozen), socket.socket() as sock:
        initialize(expanded=True)
        with SessionLocal() as db:
            index = db.get(KnowledgeIndex, 1)
            fixture = {
                "embedding": index.embedding,
                "store": index.store,
                "business_time": common.now().isoformat() + "+08:00",
                "seed": 921,
                "orders": db.scalar(select(func.count(TravelOrder.id))),
                "documents": db.scalar(select(func.count(Document.id))),
                "chunks": db.scalar(select(func.count(Chunk.id)).where(Chunk.generation == index.generation)),
            }
        sock.bind(("127.0.0.1", 0))

        class LocalServer(uvicorn.Server):
            async def startup(self, sockets=None):
                await super().startup(sockets=sockets)
                if self.started:
                    pipe.send((sock.getsockname()[1], fixture))

        server = LocalServer(uvicorn.Config(app, access_log=False, log_level="warning"))

        def stop():
            with suppress(EOFError):
                pipe.recv()
            server.should_exit = True

        threading.Thread(target=stop, daemon=True).start()
        try:
            server.run(sockets=[sock])
        finally:
            engine.dispose()
            readonly_engine.dispose()


@contextmanager
def isolated(profile):
    # Windows 下先退出进程释放 Chroma 的映射文件，再回收临时目录。
    ctx = multiprocessing.get_context("spawn")
    with tempfile.TemporaryDirectory(prefix="xingyu-bench-") as tmp:
        parent, child = ctx.Pipe()
        process = ctx.Process(target=serve, args=(tmp, profile, child))
        process.start()
        child.close()
        try:
            if not parent.poll(300):
                raise TimeoutError("初始化基准数据超时")
            port, fixture = parent.recv()
            yield f"http://127.0.0.1:{port}/api/", fixture
        finally:
            parent.close()
            process.join(15)
            if process.is_alive():
                process.terminate()
                process.join()
            process.close()


def percentiles(values):
    """Nearest rank；仅成功且有有效业务结果的请求进入耗时分布。"""
    sorted_values = sorted(values)
    if not sorted_values:
        return None
    return {f"p{p}": round(sorted_values[math.ceil(len(sorted_values) * p / 100) - 1], 2) for p in (50, 95, 99)}


def verify(case, result):
    if case == "hotels":
        rooms = result["items"]
        return bool(rooms) and all(
            r["city"] == "大理" and r["price"] <= 400 and r["stock"] > 0 and r["policy"]["free_cancel"]
            for r in rooms
        )
    if case == "orders":
        return result["total"] == 5 and {o["order_no"] for o in result["items"]} == {
            "XY1001",
            "XY1002",
            "XY1003",
            "XY1004",
            "XY3001",
        }
    if case == "itinerary":
        days = result["days"]
        names = [p["name"] for day in days for p in day["stops"]]
        return (
            len(days) == 3
            and all(day["stops"] for day in days)
            and len(names) == len(set(names))
            and sum(day["cost"] for day in days) == result["cost"] <= 1500
        )
    if case == "overview":
        report = result["analysis"]
        return (
            len(result["metrics"]) == 11
            and report["total"] == 239
            and sum(row["value"] for row in report["rows"]) == report["total"]
            and report["comparison"]["total"] > 0
        )
    if case == "knowledge":
        return (
            not result.get("note")
            and "18:00" in result["answer"]
            and any("普通房退订规则" in ref["document_name"] for ref in result["citations"])
        )
    return False


async def chat(client, headers, start):
    request_id = uuid4().hex
    first, event, answer, done = None, "", "", {}
    async with client.stream(
        "POST",
        "chat/stream",
        headers=headers,
        json={"message": "XY1001 可以免费取消吗？", "request_id": request_id},
    ) as response:
        response.raise_for_status()
        async for line in response.aiter_lines():
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                data = json.loads(line[5:])
                if event == "token" and data["delta"]:
                    if first is None:
                        first = (time.perf_counter() - start) * 1000
                    answer += data["delta"]
                elif event in {"error", "action"}:
                    raise ValueError("unexpected_event")
                elif event == "done":
                    done = data
    if (
        done.get("status") != "completed"
        or done.get("request_id") != request_id
        or done.get("intent") != "order"
        or first is None
        or "368.00" not in answer
    ):
        raise ValueError("invalid_stream")
    return first


async def sample(client, case, headers):
    start = time.perf_counter()
    try:
        first = None
        if case == "chat_sse":
            first = await chat(client, headers, start)
        else:
            if case == "hotels":
                response = await client.get(
                    "business/hotels",
                    headers=headers,
                    params={"day": "2027-01-15", "city": "大理", "max_price": 400, "free_cancel": True},
                )
            elif case == "orders":
                response = await client.get("business/orders", headers=headers)
            elif case == "itinerary":
                response = await client.post(
                    "trips/plan",
                    headers=headers,
                    json={
                        "city": "成都",
                        "days": 3,
                        "people": 2,
                        "budget": 1500,
                        "interests": ["亲子", "人文"],
                        "use_ai": False,
                    },
                )
            elif case == "overview":
                response = await client.get(
                    "stats/overview",
                    headers=headers,
                    params={"metric": "orders", "group": "hotel", "comparison": "环比"},
                )
            else:
                response = await client.post(
                    "rag/ask",
                    headers=headers,
                    json={"question": "普通房可以免费取消吗？", "room_kind": "standard"},
                )
            response.raise_for_status()
            if not verify(case, response.json()):
                return None, None, "invalid_result"
        return (time.perf_counter() - start) * 1000, first, None
    except httpx.HTTPStatusError as exc:
        return None, None, f"http_{exc.response.status_code}"
    except (httpx.RequestError, ValueError, TypeError, KeyError, IndexError) as exc:
        return None, None, type(exc).__name__


async def phase(client, case, headers, count, workers):
    jobs = iter(range(count))
    results = []

    async def worker():
        for _ in jobs:
            results.append(await sample(client, case, headers))

    start = time.perf_counter()
    await asyncio.gather(*(worker() for _ in range(workers)))
    duration = time.perf_counter() - start
    elapsed = [latency for latency, _, error in results if not error]
    errors = Counter(reason for _, _, reason in results if reason)
    return {
        "requests": len(results),
        "success": len(elapsed),
        "errors": dict(errors),
        "error_pct": round(100 * sum(errors.values()) / count, 3),
        "duration_s": round(duration, 4),
        "success_per_s": round(len(elapsed) / duration, 2),
        "latency_ms": percentiles(elapsed),
        **(
            {"first_token_ms": percentiles(first for _, first, error in results if not error)}
            if case == "chat_sse"
            else {}
        ),
    }


async def run(url, args):
    async with httpx.AsyncClient(
        base_url=url,
        trust_env=False,
        timeout=30,
        limits=httpx.Limits(max_connections=args.concurrency, max_keepalive_connections=args.concurrency),
    ) as client:
        credentials = {}
        for user in ("traveler", "operator"):
            response = await client.post("auth/login", json={"username": user, "password": "travel123"})
            token = response.raise_for_status().json()["access_token"]
            credentials[user] = {"Authorization": "Bearer " + token}
        report = {}
        for case in SCENARIOS:
            auth = credentials["operator" if case == "overview" else "traveler"]
            warmup = await phase(client, case, auth, args.warmup, args.concurrency)
            measured = await phase(client, case, auth, args.samples, args.concurrency)
            measured["warmup_errors"] = warmup["errors"]
            report[case] = measured
            print(case, json.dumps(measured), flush=True)
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=["baseline", "semantic"], default="baseline")
    parser.add_argument("--samples", type=int, default=100, help="每个场景的正式请求总数")
    parser.add_argument("--warmup", type=int, default=8, help="每个场景预热请求总数")
    parser.add_argument("--concurrency", type=int, default=4, help="闭环并发，范围 1 到 8")
    parser.add_argument("--output", type=Path, required=True, help="本机 JSON 文件")
    args = parser.parse_args()
    if not 1 <= args.concurrency <= 8 or not 1 <= args.samples <= 1000 or not 1 <= args.warmup <= 100:
        parser.error("请设置并发 1~8、正式请求 1~1000、预热请求 1~100")
    if (
        args.output.suffix.lower() != ".json"
        or args.output.is_symlink()
        or args.output.anchor.startswith(os.sep * 2)
    ):
        parser.error("请指定本机 JSON 文件")
    with isolated(args.profile) as (url, fixture):
        results = asyncio.run(run(url, args))
    report = {
        "timestamp_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "environment": {
            "os": platform.system(),
            "arch": platform.machine(),
            "logical_cpus": os.cpu_count(),
            "python": platform.python_version(),
            "packages": {
                name: version(name)
                for name in ("fastapi", "uvicorn", "sqlalchemy", "httpx", "chromadb", "onnxruntime")
            },
        },
        "mode": "loopback http, keep-alive, closed-loop, sequential scenarios",
        "fixture": {**fixture, "database": "temporary SQLite", "online_llm": False},
        "profile": args.profile,
        "workers": 1,
        "concurrency": args.concurrency,
        "samples_per_scenario": args.samples,
        "warmup_per_scenario": args.warmup,
        "results": results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return int(any(item["errors"] or item["warmup_errors"] for item in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
