"""测试在导入应用之前锁定全新临时库，绝不使用 .env 指定的数据库或在线模型。"""

import json
import os
import sqlite3
import tempfile
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

_work = tempfile.TemporaryDirectory(prefix="xingyu-tests-")
os.environ.update(
    DATA_DIR=_work.name,
    DATABASE_URL="",
    DATABASE_URL_READONLY="",
    PAYMENT_MODE="demo",
    SMS_ENABLED="false",
    LLM_API_KEY="",
    DEMO_ENABLED="true",
    VECTOR_STORE="sql",
    EMBEDDING_BACKEND="features",
    JWT_SECRET=uuid4().hex + uuid4().hex,
)

from app.bootstrap import initialize
from app.core import common
from app.core.db import engine, readonly_engine
from app.main import app


@pytest.fixture(scope="session")
def business_clock() -> Iterator[None]:
    # 只固定业务日期。JWT 有效期、SSE 和请求耗时仍按系统时钟测量。
    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            instant = datetime(2026, 12, 28, 4, 0, tzinfo=UTC)
            return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)

    with patch.object(common, "datetime", Frozen):
        yield


@pytest.fixture(scope="session")
def snapshot(business_clock) -> Iterator[sqlite3.Connection]:
    initialize()
    assert Path(engine.url.database).is_relative_to(_work.name)
    engine.dispose()
    backup = sqlite3.connect(":memory:")
    source = sqlite3.connect(engine.url.database)
    source.backup(backup)
    source.close()
    yield backup
    backup.close()
    engine.dispose()
    readonly_engine.dispose()
    _work.cleanup()


@pytest.fixture(autouse=True)
def clean(snapshot: sqlite3.Connection) -> None:
    engine.dispose()
    readonly_engine.dispose()
    db = sqlite3.connect(engine.url.database)
    snapshot.backup(db)
    db.close()


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def tokens(snapshot: sqlite3.Connection) -> dict:
    result = {}
    with TestClient(app) as client:
        for account in ("traveler", "guest", "operator", "admin", "dali"):
            response = client.post("/api/auth/login", json={"username": account, "password": "travel123"})
            assert response.status_code == 200
            result[account] = {"Authorization": "Bearer " + response.json()["access_token"]}
    return result


class API:
    def __init__(self, client: TestClient, tokens: dict):
        self.client = client
        self.tokens = tokens

    def get(self, path: str, actor: str = "traveler", code: int = 200, **params) -> dict:
        res = self.client.get("/api/" + path, headers=self.tokens[actor], params=params)
        assert res.status_code == code, res.text[:600]
        return res.json()

    def post(self, path: str, body: dict, actor: str = "traveler", code: int = 200) -> dict:
        res = self.client.post("/api/" + path, json=body, headers=self.tokens[actor])
        assert res.status_code == code, res.text[:600]
        return res.json()

    def order(self, no: str = "XY1001", actor: str = "traveler") -> dict:
        items = self.get("business/orders", actor, order_no=no)["items"]
        assert len(items) == 1
        return self.get("business/orders/" + str(items[0]["order_id"]), actor)

    def preview(
        self, kind: str = "cancel_order", actor: str = "traveler", no: str = "XY1001", code: int = 200, **kwargs
    ) -> dict:
        order_id = self.order(no, actor)["order"]["order_id"]
        return self.post("business/actions", dict(kind=kind, order_id=order_id, **kwargs), actor, code)

    def confirm(self, card: dict, actor: str = "traveler", decision: str = "confirm", code: int = 200) -> dict:
        return self.post(f"chat/actions/{card['action_id']}/confirm", {"decision": decision}, actor, code)

    def chat(self, text: str, actor: str = "traveler", sid: int | None = None, rid: str | None = None) -> dict:
        rid = rid or uuid4().hex
        response = self.client.post(
            "/api/chat/stream",
            json=dict(message=text, session_id=sid, request_id=rid),
            headers=self.tokens[actor],
        )
        assert response.status_code == 200, response.text[:500]
        events = [
            (p.splitlines()[0][7:], json.loads(p.splitlines()[1][6:]))
            for p in response.text.strip().split("\n\n")
            if p.startswith("event:")
        ]
        assert (
            events[0][0] == "session" and events[-1][0] == "done" and events[-1][1]["status"] == "completed"
        ), events
        stored = self.get("chat/requests/" + rid, actor)
        assert stored["answer"] == "".join(data["delta"] for k, data in events if k == "token")
        assert stored["first_token_ms"] is not None
        stored["replayed"] = events[0][1]["replayed"]
        return stored


@pytest.fixture
def api(client: TestClient, tokens: dict) -> API:
    return API(client, tokens)
