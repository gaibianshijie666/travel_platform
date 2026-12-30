"""每个账号的请求号唯一。先登记再编排，断线可从请求、会话或动作编号恢复。"""

import logging
import time
from collections.abc import Callable
from datetime import timedelta

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import llm
from app.core.common import BusinessError, now, redact
from app.core.db import transaction
from app.core.permissions import PermissionDenied, current
from app.engines.biz import engine as actions
from app.models import AuditLog, ChatSession, ChatTurn, PendingAction, User
from app.orchestrator.graph import graph

log = logging.getLogger(__name__)


def chat_session(db: Session, user: User, sid: int) -> ChatSession:
    item = db.get(ChatSession, sid)
    if not item or item.user_id != user.id or item.auth_version != user.auth_version or item.private_order:
        raise HTTPException(404, "找不到可访问的会话。")
    return item


def _timeout(turn: ChatTurn) -> None:
    if turn.status == "running" and turn.created_at < now() - timedelta(minutes=3):
        turn.status = "interrupted"
        turn.answer = "上次回复中断。请先检查下方确认卡或订单状态。"


def serialize(db: Session, turn: ChatTurn, action: PendingAction | None = None) -> dict:
    _timeout(turn)
    payload = dict(turn.payload)
    if action:
        if action.status == "created" and action.expires_at <= now():
            actions.close_card(db, action, "expired", "确认已过期，请重新试算。")
        payload["action"] = actions.public_card(action)
    return {
        "id": turn.id,
        "session_id": turn.session_id,
        "request_id": turn.request_id,
        "message": turn.message,
        "answer": turn.answer,
        "intent": turn.intent,
        "status": turn.status,
        "created_at": turn.created_at.isoformat(),
        "elapsed_ms": turn.elapsed_ms,
        "first_token_ms": turn.first_token_ms,
        **payload,
    }


def one(db: Session, turn: ChatTurn) -> dict:
    card = db.scalar(select(PendingAction).where(PendingAction.turn_id == turn.id).with_for_update())
    return serialize(db, turn, card)


def start(uid: int, sid: int | None, request_id: str, message: str) -> tuple[dict, bool]:
    with transaction() as db:
        user = current(db, uid, lock=True)
        prior = db.scalar(select(ChatTurn).where(ChatTurn.user_id == uid, ChatTurn.request_id == request_id))
        if prior:
            chat_session(db, user, prior.session_id)
            if (sid and prior.session_id != sid) or prior.message != message:
                raise HTTPException(409, "请求编号已用于另一条消息。")
            return one(db, prior), True
        if sid is None:
            session = ChatSession(user_id=uid, auth_version=user.auth_version, title=redact(message[:60]))
            db.add(session)
            db.flush()
        else:
            session = chat_session(db, user, sid)
            last = db.scalar(
                select(ChatTurn).where(ChatTurn.session_id == sid).order_by(ChatTurn.id.desc()).limit(1)
            )
            if last:
                _timeout(last)
                if last.status == "running":
                    raise HTTPException(409, "当前会话还有处理中消息，请稍后刷新。")
        turn = ChatTurn(user_id=uid, session_id=session.id, request_id=request_id, message=message)
        session.updated_at = now()
        db.add(turn)
        db.flush()
        return {
            "uid": uid,
            "sid": session.id,
            "tid": turn.id,
            "message": message,
            "context": session.context,
        }, False


def process(state: dict, sink: Callable[[str], None] | None = None) -> dict:
    started = time.perf_counter()
    status = "completed"
    try:
        with llm.observe(sink) as calls:
            result = graph.invoke(state)
        if calls:
            result["payload"]["model_calls"] = calls
            if result["intent"] != "web" and not all(c["ok"] for c in calls):
                result["note"] = "DeepSeek 本次未完整响应，已使用可核实的规则或资料。"
        if result.get("note"):
            result["payload"]["note"] = result["note"] + result["payload"].get("note", "")
    except (BusinessError, PermissionDenied) as exc:
        result = {"answer": str(exc), "intent": "clarify", "payload": {}, "context": state["context"]}
    except Exception:
        log.exception("Chat processing failed for turn %s", state["tid"])
        status = "failed"
        result = {
            "answer": "本轮处理未完成，请核对订单或确认卡状态。",
            "intent": "clarify",
            "payload": {},
            "context": state["context"],
        }
    with transaction() as db:
        user = current(db, state["uid"], lock=True)
        session = chat_session(db, user, state["sid"])
        turn = db.get(ChatTurn, state["tid"])
        if turn.status != "running":
            return one(db, turn)
        session.updated_at = now()
        session.context = result["context"]
        turn.answer, turn.intent, turn.status = result["answer"], result["intent"], status
        turn.payload = jsonable_encoder({k: v for k, v in result["payload"].items() if k != "action"})
        turn.elapsed_ms = round((time.perf_counter() - started) * 1000)
        db.add(
            AuditLog(
                user_id=state["uid"],
                session_id=session.id,
                action="chat.reply",
                result=status,
                detail={"intent": turn.intent, "request_id": turn.request_id, "turn_id": turn.id},
            )
        )
        return one(db, turn)


def first_byte(tid: int, latency: int) -> None:
    with transaction() as db:
        turn = db.get(ChatTurn, tid)
        if turn and turn.first_token_ms is None:
            turn.first_token_ms = latency
