"""故障注入只使用 conftest 提供的临时库，不访问在线模型。"""

import asyncio
import threading
from contextlib import contextmanager
from datetime import timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from app.api import chat
from app.core.common import now
from app.core.db import SessionLocal, transaction
from app.models import AuditLog, ChatSession, ChatTurn, PendingAction, User
from app.orchestrator import history


def traveler():
    with SessionLocal() as db:
        return db.scalar(select(User).where(User.username == "traveler"))


def test_disconnect_before_registration_and_replay(api, monkeypatch):
    # 客户端在登记事务返回之前消失，后台仍须且只须运行一次。
    started, release = threading.Event(), threading.Event()
    original = history.start
    user = traveler()
    body = chat.ChatRequest(message="取消订单 XY1001", request_id="drop-before-reply")

    def blocking(*args, **kwargs):
        result = original(*args, **kwargs)
        started.set()
        assert release.wait(10)
        return result

    async def simulate():
        with monkeypatch.context() as patch:
            patch.setattr(history, "start", blocking)
            request = asyncio.create_task(chat.chat(body, user))
            try:
                assert await asyncio.to_thread(started.wait, 5)
                request.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await request
                assert api.get("chat/requests/" + body.request_id)["status"] == "running"
            finally:
                release.set()
            while chat._jobs:
                await asyncio.gather(*tuple(chat._jobs))

    asyncio.run(simulate())
    saved = api.get("chat/requests/" + body.request_id)
    response = api.client.post("/api/chat/stream", headers=api.tokens["traveler"], json=body.model_dump())
    assert saved["status"] == "completed"
    assert '"replayed": true' in response.text and "event: action" in response.text
    assert saved == api.get("chat/requests/" + body.request_id)
    assert saved["first_token_ms"] is None
    assert api.order()["order"]["status"] == "paid"
    with SessionLocal() as db:
        assert db.scalar(select(func.count(PendingAction.id))) == 1


def test_disconnect_after_session_frame_does_not_cancel_job(api, monkeypatch):
    user = traveler()
    body = chat.ChatRequest(message="你好", request_id="close-after-session")
    started, release = threading.Event(), threading.Event()
    original = history.process

    def wait_for_disconnect(state, sink):
        started.set()
        assert release.wait(10)
        return original(state, sink)

    async def disconnect():
        response = await chat.chat(body, user)
        try:
            assert await asyncio.to_thread(started.wait, 5)
            assert (await anext(response.body_iterator)).startswith(b"event: session")
            await response.body_iterator.aclose()
        finally:
            release.set()
        await asyncio.gather(*tuple(chat._jobs))

    monkeypatch.setattr(history, "process", wait_for_disconnect)
    asyncio.run(disconnect())
    saved = api.get("chat/requests/" + body.request_id)
    assert saved["status"] == "completed" and saved["answer"]
    assert not chat._jobs


@pytest.mark.parametrize("commit", [False, True])
def test_receipt_failure_never_repeats_business(api, monkeypatch, commit):
    state, _ = history.start(traveler().id, None, "db-interruption", "取消订单 XY1001")
    failed = False

    @contextmanager
    def flaky():
        nonlocal failed
        if failed:
            with transaction() as db:
                yield db
            return
        failed = True
        with transaction() as db:
            yield db
            if not commit:
                raise SQLAlchemyError("simulate transaction rollback")
        raise SQLAlchemyError("simulate lost commit response")

    monkeypatch.setattr(history, "transaction", flaky)
    result = history.process(state)
    assert failed and result["status"] == ("completed" if commit else "interrupted")
    prior, replay = history.start(state["uid"], None, "db-interruption", state["message"])
    assert replay and prior["action"] == result["action"]
    api.get("chat/requests/db-interruption", "guest", 404)
    with SessionLocal() as db:
        assert db.scalar(select(func.count(PendingAction.id))) == 1
        assert db.scalar(select(func.count(AuditLog.id)).where(AuditLog.action == "action.create")) == 1
    assert api.order()["order"]["status"] == "paid"
    assert api.chat("你好", sid=state["sid"])["status"] == "completed"


def test_restart_expiration_and_late_task(api, monkeypatch):
    uid = traveler().id
    old, _ = history.start(uid, None, "stale-on-restart", "取消订单 XY1001")
    recent, _ = history.start(uid, None, "still-working", "你好")
    with transaction() as db:
        db.get(ChatTurn, old["tid"]).created_at = now() - timedelta(minutes=4)
    assert history.recover_stale() == 1
    assert history.recover_stale() == 0
    assert api.get("chat/requests/still-working")["status"] == "running"
    assert api.get("chat/requests/stale-on-restart")["status"] == "interrupted"
    new = api.chat("大理的酒店400元以内", sid=old["sid"])
    monkeypatch.setattr(
        history.graph,
        "invoke",
        lambda _: dict(intent="chitchat", payload={}, context={"last": "old"}, answer="迟到的答复"),
    )
    assert history.process(old)["status"] == "interrupted"
    with SessionLocal() as db:
        assert db.get(ChatSession, old["sid"]).context["last"] == new["intent"]
    assert api.get("chat/requests/stale-on-restart")["answer"] == history.INTERRUPTED
    assert history.process(recent)["status"] == "completed"


def test_timeout_during_inference_and_expired_identity(api, monkeypatch):
    user = traveler()
    state, _ = history.start(user.id, None, "late-job-123", "你好")

    def late(_):
        with transaction() as db:
            db.get(ChatTurn, state["tid"]).created_at = now() - history.TURN_TIMEOUT
        return dict(intent="chitchat", payload={}, context={"last": "late"}, answer="迟到的答复")

    monkeypatch.setattr(history.graph, "invoke", late)
    assert history.process(state)["status"] == "interrupted"
    with transaction() as db:
        db.get(User, user.id).auth_version += 1
    with pytest.raises(HTTPException) as exc:
        history.start(user.id, None, "rejected-version", "你好", auth_version=user.auth_version)
    assert exc.value.status_code == 401
    with SessionLocal() as db:
        assert db.scalar(select(func.count(ChatTurn.id))) == 1


def test_latency_failure_does_not_discard_reply(api, monkeypatch):
    def fail():
        raise SQLAlchemyError("private telemetry failure")

    original = history.first_byte

    def faulty_metric(*args):
        with monkeypatch.context() as patch:
            patch.setattr(history, "transaction", fail)
            original(*args)

    monkeypatch.setattr(history, "first_byte", faulty_metric)
    response = api.client.post(
        "/api/chat/stream",
        headers=api.tokens["traveler"],
        json={"message": "你好", "request_id": "missing-metric"},
    )
    assert response.status_code == 200 and "event: error" not in response.text
    saved = api.get("chat/requests/missing-metric")
    assert saved["status"] == "completed" and saved["answer"]
    assert saved["first_token_ms"] is None


def test_model_failure_becomes_terminal_and_never_reinvoked(api, monkeypatch):
    calls = []

    def fail(_):
        calls.append(1)
        raise RuntimeError("private error detail")

    monkeypatch.setattr(history.graph, "invoke", fail)
    for _ in range(2):
        response = api.client.post(
            "/api/chat/stream",
            headers=api.tokens["traveler"],
            json={"message": "你好", "request_id": "broken-model"},
        )
        assert "private error detail" not in response.text
        assert api.get("chat/requests/broken-model")["status"] == "failed"
    assert len(calls) == 1
