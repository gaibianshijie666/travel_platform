"""支付指令先持久化，网络调用在事务外；只有渠道查单成功才成交。"""

import asyncio
import base64
import logging
import secrets
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO

import qrcode
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from app.api.auth import SHARED
from app.api.deps import get_current_user
from app.config import settings
from app.core.common import BusinessError, now
from app.core.db import SessionLocal, transaction
from app.core.permissions import PermissionDenied, current
from app.engines import gateways, guest
from app.engines.biz import engine
from app.models import Hotel, MoneyFlow, PendingAction, Room, User
from app.models.operations import OPEN_FLOWS

router = APIRouter(prefix="/payments", tags=["收银台"])


def public(flow):
    info = dict(
        ref=flow.ref,
        kind=flow.kind,
        channel=flow.channel,
        state=flow.state,
        amount=str(flow.amount),
        action_id=flow.action_id,
        order_id=flow.order_id,
        created_at=flow.created_at,
    )
    if flow.qr and flow.state == "pending":
        buf = BytesIO()
        qrcode.make(flow.qr).save(buf, format="PNG")
        info["qr"] = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    return info


def charge(db, order_id):
    return db.scalar(
        select(MoneyFlow).where(
            MoneyFlow.order_id == order_id, MoneyFlow.kind == "pay", MoneyFlow.state == "success"
        )
    )


def ticket(db, flow):
    if flow.kind == "pay":
        return gateways.Ticket(flow.channel, flow.ref, flow.amount)
    paid = charge(db, flow.order_id)
    if not paid:
        raise BusinessError("缺少原支付凭证。")
    return gateways.Ticket(flow.channel, flow.ref, flow.amount, paid.ref, paid.amount, paid.provider_id)


def owned(db, ref, user):
    flow = db.scalar(select(MoneyFlow).where(MoneyFlow.ref == ref))
    if not flow or (user and user.id != flow.user_id):
        raise HTTPException(404, "未找到交易。")
    return flow


def finish(ref, state, identity="", qr=""):
    with transaction() as db:
        target = owned(db, ref, None)
        action = db.get(PendingAction, target.action_id, with_for_update=True)
        flow = db.scalar(
            select(MoneyFlow)
            .where(MoneyFlow.id == target.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if flow.state not in OPEN_FLOWS:
            return public(flow)
        if state == "success":
            if not identity:
                raise BusinessError("交易回执缺少渠道单号。")
            if flow.kind == "pay":
                db.get(Hotel, action.params["hotel_id"], with_for_update=True)
                db.get(Room, flow.room_id, with_for_update=True)
                guest.unreserve_coupon(db, action.id)
            else:
                from app.models import OrderRefund, TravelOrder

                db.get(TravelOrder, flow.order_id, with_for_update=True)
                item = db.get(OrderRefund, flow.refund_id, with_for_update=True)
                if item.status != "processing" or item.amount != flow.amount or item.order_id != flow.order_id:
                    raise BusinessError("请核对退款状态。")
            engine._execute(db, action, action.params)
            flow.order_id = action.order_id
            flow.state, flow.provider_id, flow.qr = "success", identity, ""
        elif state == "closed" and flow.kind == "pay":
            guest.unreserve_coupon(db, action.id)
            flow.state, flow.qr = "closed", ""
            engine.close_card(db, action, "invalidated", "渠道交易已关闭，未生成预订。")
        elif qr:
            flow.state, flow.qr = "pending", qr
        elif flow.state == "creating" or state == "pending":
            flow.state = state
        flow.updated_at = now()
        return public(flow)


def reconcile(ref, user=None, cancel=False):
    with SessionLocal() as db:
        flow = owned(db, ref, user)
        if flow.state not in OPEN_FLOWS:
            return public(flow)
        t = ticket(db, flow)
    try:
        status, ident = gateways.query(t)
        if cancel and not t.original and status == "pending":
            gateways.close(t)
            status, ident = gateways.query(t)
    except Exception:
        return finish(ref, "unknown")
    return finish(ref, status, ident)


def reconcile_backlog():
    """进程重启后查未决单。只查询，绝不依据本地时间释放或重发付款。"""
    with SessionLocal() as db:
        refs = list(
            db.scalars(
                select(MoneyFlow.ref)
                .where(MoneyFlow.state.in_(OPEN_FLOWS), MoneyFlow.updated_at <= now() - timedelta(seconds=45))
                .order_by(MoneyFlow.updated_at, MoneyFlow.id)
                .limit(20)
            )
        )
    for ref in refs:
        try:
            reconcile(ref)
        except Exception as exc:
            logging.getLogger(__name__).warning("渠道查单等待重试 %s", type(exc).__name__)


async def watch_payments(stop):
    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), timeout=60)
        except TimeoutError:
            try:
                await asyncio.to_thread(reconcile_backlog)
            except Exception as exc:
                logging.getLogger(__name__).warning("渠道同步中断 %s", type(exc).__name__)


class Start(BaseModel):
    model_config = ConfigDict(extra="forbid")
    channel: str


@router.post("/begin/{action_id}")
def start(action_id: int, body: Start, actor: User = Depends(get_current_user)):
    if actor.username in SHARED:
        raise PermissionDenied("共享演示账号不能发起真实交易。")
    if settings.demo_enabled or settings.payment_mode != "live" or body.channel not in gateways.channels():
        raise BusinessError("该渠道未启用或配置不完整。")
    with transaction() as db:
        user = current(db, actor.id, lock=True)
        if user.auth_version != actor.auth_version:
            raise PermissionDenied("账号状态已变化。")
        action = engine.load_card(db, user, action_id)
        existing = db.scalar(select(MoneyFlow).where(MoneyFlow.action_id == action_id))
        if existing:
            return public(existing)
        p = action.params
        if (
            action.status != "created"
            or not p.get("live")
            or action.action_type not in {"book_room", "finish_refund"}
        ):
            raise BusinessError("请重新核对确认卡。")
        fresh = engine.snapshot(
            db,
            user,
            action.action_type,
            order_id=action.order_id,
            room_id=p["room_id"],
            day=date.fromisoformat(p["depart_date"]),
            refund_id=p.get("refund_id"),
            coupon_id=p.get("coupon_id"),
            merchant=p.get("merchant", False),
        )
        if fresh != {k: v for k, v in p.items() if k != "reason"} or action.expires_at <= now():
            raise BusinessError("价格、条款或有效期已变化，请重新发起预览。")
        paying = action.action_type == "book_room"
        if not paying:
            if body.channel != p["channel"]:
                raise BusinessError("仅支持原路退款。")
            if db.scalar(select(MoneyFlow.id).where(MoneyFlow.refund_id == p["refund_id"])):
                raise BusinessError("该退款已提交，请在交易记录中核对。")
        flow = MoneyFlow(
            ref=("P" if paying else "R") + secrets.token_hex(14),
            channel=body.channel,
            action_id=action.id,
            user_id=user.id,
            order_id=action.order_id,
            kind="pay" if paying else "refund",
            room_id=p["room_id"] if paying else None,
            day=date.fromisoformat(p["depart_date"]) if paying else None,
            amount=Decimal(p["price"] if paying else p["refund_amount"]),
            refund_id=p.get("refund_id"),
        )
        db.add(flow)
        if paying:
            guest.reserve_coupon(db, user.id, p.get("coupon_id"), action.id)
        action.status = "processing"
        action.result = {
            "action_id": action.id,
            "status": "processing",
            "message": "渠道处理中，请到交易记录核对。",
            "result": None,
        }
        db.flush()
        engine.audit(db, action, "payment.begin", "processing", ref=flow.ref, channel=flow.channel)
        t = ticket(db, flow)
    try:
        qr = gateways.submit(t, now() + timedelta(minutes=10))
        if paying and (
            not isinstance(qr, str) or not qr.startswith(("weixin://", "https://")) or len(qr) > 1800
        ):
            raise ValueError("invalid QR")
    except Exception:
        return finish(flow.ref, "unknown")
    return finish(flow.ref, "pending", qr=qr) if paying else reconcile(flow.ref)


@router.get("")
def history(user: User = Depends(get_current_user)):
    with SessionLocal() as db:
        rows = db.scalars(
            select(MoneyFlow).where(MoneyFlow.user_id == user.id).order_by(MoneyFlow.id.desc()).limit(100)
        )
        return [public(f) for f in rows]


@router.post("/{ref}/refresh")
def refresh(ref: str, user: User = Depends(get_current_user)):
    return reconcile(ref, user)


@router.post("/{ref}/close")
def cancel(ref: str, user: User = Depends(get_current_user)):
    return reconcile(ref, user, True)


@router.post("/notify/wechat")
async def wechat(request: Request):
    try:
        raw = await request.body()
        data = gateways.client("wechat").callback(dict(request.headers), raw)["resource"]
        ref = data.get("out_refund_no") or data["out_trade_no"]
        result = await asyncio.to_thread(reconcile, ref)
        if result["channel"] != "wechat" or result["state"] not in ("success", "closed"):
            raise ValueError
    except Exception as exc:
        raise HTTPException(400, "未能核实渠道交易。") from exc
    return {"code": "SUCCESS", "message": "成功"}


@router.post("/notify/alipay")
async def alipay(request: Request):
    try:
        values = dict(await request.form())
        signature = values.pop("sign")
        if values.get("app_id") != settings.alipay_app_id or not gateways.client("alipay").verify(
            values, signature
        ):
            raise ValueError
        result = await asyncio.to_thread(reconcile, values["out_trade_no"])
        if result["channel"] != "alipay" or result["state"] not in ("success", "closed"):
            raise ValueError
    except Exception as exc:
        raise HTTPException(400, "未能核实渠道交易。") from exc
    return PlainTextResponse("success")
