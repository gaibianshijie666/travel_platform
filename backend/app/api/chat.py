"""SSE 对话、重连回读与幂等确认。断连只中断传输，不重新提交业务。"""

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db, transaction
from app.core.permissions import current
from app.engines.biz import engine as actions
from app.models import ChatSession, ChatTurn, PendingAction, User
from app.orchestrator import history

router = APIRouter(prefix="/chat", tags=["对话"])
log = logging.getLogger(__name__)
_jobs: set[asyncio.Task] = set()


class ChatRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    message: str = Field(min_length=1, max_length=1200)
    session_id: int | None = Field(None, gt=0)
    request_id: str = Field(default_factory=lambda: uuid4().hex, pattern=r"^[A-Za-z0-9_-]{8,64}$")


class Decision(BaseModel):
    decision: Literal["confirm", "reject"]


def frame(event: str, data: dict) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()


def _finished(task: asyncio.Task) -> None:
    _jobs.discard(task)
    if not task.cancelled() and (exc := task.exception()) and not isinstance(exc, HTTPException):
        log.error("Background chat failed: %s", type(exc).__name__)


async def _begin(body: ChatRequest, user: User, queue: asyncio.Queue):
    item, replay = await asyncio.to_thread(
        history.start, user.id, body.session_id, body.request_id, body.message, auth_version=user.auth_version
    )
    if replay:
        return item, None
    loop = asyncio.get_running_loop()

    def emit(delta: str) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, delta)

    job = asyncio.create_task(asyncio.to_thread(history.process, item, emit))
    _jobs.add(job)
    job.add_done_callback(lambda _: queue.put_nowait(None))
    job.add_done_callback(_finished)
    return item, job


@router.post("/stream")
async def chat(body: ChatRequest, user: User = Depends(get_current_user)) -> StreamingResponse:
    start = time.perf_counter()
    queue = asyncio.Queue()
    # 请求在登记事务提交前断线，线程仍会提交。保护登记和派发之间的衔接，避免留下无任务的 running。
    registration = asyncio.create_task(_begin(body, user, queue))
    _jobs.add(registration)
    registration.add_done_callback(_finished)
    item, job = await asyncio.shield(registration)
    replay = job is None
    sid = item["session_id"] if replay else item["sid"]

    async def stream() -> AsyncIterator[bytes]:
        yield frame("session", {"session_id": sid, "request_id": body.request_id, "replayed": replay})
        try:
            sent = ""
            latency = None
            if job:
                while True:
                    try:
                        delta = await asyncio.wait_for(queue.get(), timeout=10)
                    except TimeoutError:
                        yield b": ping\n\n"
                        continue
                    if delta is None:
                        break
                    if latency is None:
                        latency = round((time.perf_counter() - start) * 1000)
                    sent += delta
                    yield frame("token", {"delta": delta})
                turn = job.result()
            else:
                turn = item
            if latency is None:
                latency = round((time.perf_counter() - start) * 1000)
            # 模型流中断时用最终持久化的回执替换不完整的文本。
            if not turn["answer"].startswith(sent):
                yield frame("replace", {"answer": turn["answer"]})
                sent = turn["answer"]
            for pos in range(len(sent), len(turn["answer"]), 14):
                yield frame("token", {"delta": turn["answer"][pos : pos + 14]})
                await asyncio.sleep(0)
            if not replay:
                await asyncio.to_thread(history.first_byte, turn["id"], latency)
                turn["first_token_ms"] = latency
            if turn.get("citations"):
                yield frame("citation", {"citations": turn["citations"]})
            if turn.get("analysis"):
                yield frame("chart", {"analysis": turn["analysis"]})
            if turn.get("action"):
                yield frame("action", {"action": turn["action"]})
            yield frame(
                "data",
                {
                    key: turn[key]
                    for key in (
                        "itinerary",
                        "graph",
                        "orders",
                        "rooms",
                        "note",
                        "filters",
                        "suggestions",
                        "conflict",
                        "model_calls",
                    )
                    if key in turn
                },
            )
            yield frame(
                "done",
                {
                    key: turn[key]
                    for key in (
                        "id",
                        "intent",
                        "session_id",
                        "request_id",
                        "status",
                        "elapsed_ms",
                        "first_token_ms",
                    )
                },
            )
        except Exception:
            yield frame("error", {"message": "回复传输中断，请从历史会话查看处理结果。"})
            yield frame("done", {"session_id": sid, "request_id": body.request_id, "status": "failed"})

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.get("/sessions")
def sessions(
    user: User = Depends(get_current_user), db: Session = Depends(get_db), limit: int = Query(50, ge=1, le=200)
) -> list[dict]:
    items = db.scalars(
        select(ChatSession)
        .where(
            ChatSession.user_id == user.id,
            ChatSession.auth_version == user.auth_version,
            ChatSession.private_order.is_(False),
        )
        .order_by(ChatSession.updated_at.desc(), ChatSession.id.desc())
        .limit(limit)
    )
    return [{"id": s.id, "title": s.title, "updated_at": s.updated_at} for s in items]


@router.get("/sessions/{sid}")
def get_session(sid: int, user: User = Depends(get_current_user)) -> dict:
    with transaction() as db:
        actor = current(db, user.id, lock=True)
        s = history.chat_session(db, actor, sid)
        rows = db.execute(
            select(ChatTurn, PendingAction)
            .outerjoin(PendingAction, PendingAction.turn_id == ChatTurn.id)
            .where(ChatTurn.session_id == sid)
            .order_by(ChatTurn.id)
        )
        return {"id": s.id, "title": s.title, "turns": [history.serialize(db, t, a) for t, a in rows]}


@router.get("/requests/{request_id}")
def request_state(request_id: str, user: User = Depends(get_current_user)) -> dict:
    with transaction() as db:
        actor = current(db, user.id, lock=True)
        turn = db.scalar(
            select(ChatTurn).where(ChatTurn.user_id == actor.id, ChatTurn.request_id == request_id)
        )
        if not turn:
            raise HTTPException(404, "请求不存在。")
        history.chat_session(db, actor, turn.session_id)
        return history.one(db, turn)


@router.get("/actions/{action_id}")
def card(action_id: int, user: User = Depends(get_current_user)) -> dict:
    with transaction() as db:
        actor = current(db, user.id, lock=True)
        return actions.public_card(actions.load_card(db, actor, action_id))


@router.post("/actions/{action_id}/confirm")
def decide(action_id: int, body: Decision, user: User = Depends(get_current_user)) -> dict:
    return actions.confirm(user.id, action_id, body.decision)
