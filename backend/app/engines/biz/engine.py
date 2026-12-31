"""预览、确认、撤回与回放。每次提交都在锁内重新获得用户、房态或订单及退款。"""

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.core.common import BusinessError, money, now, redact, today
from app.core.db import transaction
from app.core.permissions import PermissionDenied, check_permission, current
from app.core.policy import effective, evaluate, select_policy
from app.engines import guest
from app.engines.biz import service
from app.models import (
    AuditLog,
    ChatSession,
    ChatTurn,
    Document,
    Hotel,
    HotelSale,
    OrderNames,
    OrderRefund,
    PendingAction,
    Room,
    RoomNight,
    RoomSale,
    TravelOrder,
    User,
)
from app.models.operations import MoneyFlow

LABELS = {
    "book_room": "模拟预订",
    "cancel_order": "取消订单",
    "apply_refund": "申请退款",
    "start_refund": "受理退款",
    "finish_refund": "确认模拟到账",
    "reject_refund": "驳回退款",
}
PROCESS = {"start_refund", "finish_refund", "reject_refund"}


def authorize(user: User, kind: str, *, merchant: bool = False) -> None:
    if kind not in LABELS:
        raise BusinessError("不支持该操作。")
    check_permission(user, "actions:confirm")
    if merchant and kind not in PROCESS:
        raise PermissionDenied("商家只能处理本店退款。")
    if kind in PROCESS and not merchant:
        check_permission(user, "refunds:process")
    if kind == "book_room":
        check_permission(user, "hotels:book")
        if not user.app_user_id:
            raise PermissionDenied("账号未绑定旅客。")


def snapshot(
    db: Session,
    user: User,
    kind: str,
    *,
    order_id: int | None = None,
    room_id: int | None = None,
    day: date | None = None,
    amount: Decimal | str | None = None,
    refund_id: int | None = None,
    merchant: bool = False,
    coupon_id: int | None = None,
) -> dict:
    """只从标识重新计算。来自浏览器或模型的报价、用户 ID 和政策版本均不可信。"""
    authorize(user, kind, merchant=merchant)
    if coupon_id and kind != "book_room":
        raise BusinessError("优惠券只能用于预订。")
    if kind == "book_room":
        if not day or not room_id:
            raise BusinessError("请选择入住日期和房型。")
        service.validate_day(day)
        # 与管理端一致，先锁酒店再锁房型，避免并发改价或下架跨过预订终审。
        hotel_id = db.scalar(select(Room.hotel_id).where(Room.id == room_id))
        if hotel_id is None:
            raise BusinessError("房型不存在。")
        hotel = db.get(Hotel, hotel_id, with_for_update=True)
        room = db.get(Room, room_id, with_for_update=True)
        if not hotel or not room or room.hotel_id != hotel.id:
            raise BusinessError("房型已变更，请重新选择。")
        hotel_sale = db.get(HotelSale, hotel.id)
        room_sale = db.get(RoomSale, room.id)
        if (hotel_sale and not hotel_sale.active) or (room_sale and not room_sale.active):
            raise BusinessError("酒店或房型已下架，请重新选择。")
        night = db.get(RoomNight, (room.id, day))
        doc = select_policy(effective(db, today(), policies_only=True), hotel, room)
        if service.free_stock(db, day).get(room.id, 0) >= service.nightly_stock(room, night):
            raise BusinessError("该房型当日已订满，请更换日期或房型。")
        price = service.nightly_price(room, day, night)
        quote = guest.quote_coupon(db, user.id, coupon_id, hotel, price, lock=True)
        price = quote["payable"]
        names = None
        extra = {
            "app_user_id": user.app_user_id,
            "price": str(price),
            "impact": f"模拟支付 ¥{price:.2f}，一间一晚，不会产生实际扣款。",
        }
        if coupon_id:
            extra.update(
                coupon_id=coupon_id,
                coupon_name=quote["coupon_name"],
                discount=str(quote["discount"]),
                original_price=str(price + quote["discount"]),
            )
        if settings.payment_mode == "live":
            extra.update(live=True, impact=f"确认后需扫码支付 ¥{price:.2f}，支付成功才会生成订单。")
    else:
        if merchant:
            from app.engines.merchants import merchant_order

            order = merchant_order(db, user, order_id, lock=True)
        else:
            order = service.require_order(db, user, order_id=order_id, lock=True)
        names = db.get(OrderNames, order.id)
        day = order.depart_date
        room = db.get(Room, order.room_id)
        hotel = db.get(Hotel, order.hotel_id)
        doc = db.get(Document, order.policy_id)
        records = service.refunds(db, order, lock=True)
        remaining = service.balance(order, records)
        extra = {
            "order_id": order.id,
            "order_no": order.order_no,
            "order_status": order.status,
            "revision": order.revision,
            "price": str(order.amount),
            "app_user_id": order.app_user_id,
            "balance": str(remaining),
        }
        if merchant:
            extra["merchant"] = True
        if kind in PROCESS:
            item = next((r for r in records if r.id == refund_id), None)
            if not item or item.status != ("processing" if kind == "finish_refund" else "applied"):
                raise BusinessError("退款状态已变化，请刷新订单。")
            if item.amount > remaining or item.amount <= 0:
                raise BusinessError("退款金额已变化，请核对原订单。")
            if kind == "reject_refund" and item.origin == "cancel_order":
                raise BusinessError("订单已取消，不能驳回关联退款。")
            extra.update(
                refund_id=item.id,
                refund_no=item.refund_no,
                refund_status=item.status,
                refund_amount=str(item.amount),
                origin=item.origin,
                impact={
                    "start_refund": "进入处理阶段，尚未到账。",
                    "reject_refund": "申请被驳回，不会划款。",
                    "finish_refund": "记录模拟到账，不会向真实账户转账。",
                }[kind],
            )
            if kind == "finish_refund":
                source = db.scalar(
                    select(MoneyFlow).where(
                        MoneyFlow.order_id == order.id, MoneyFlow.kind == "pay", MoneyFlow.state == "success"
                    )
                )
                if source:
                    extra.update(
                        live=True,
                        channel=source.channel,
                        impact=f"将通过原支付渠道提交真实退款 ¥{item.amount:.2f}。",
                    )
        else:
            if order.status not in ("paid", "partial_refund") or remaining <= 0:
                raise BusinessError("当前订单状态不支持取消或退款。")
            if any(r.status in ("applied", "processing") for r in records):
                raise BusinessError("已有退款申请，请查看原申请进度，不要重复办理。")
            terms = evaluate(doc, day)
            if not terms["free_cancel"]:
                raise BusinessError(terms["hint"])
            requested = remaining if kind == "cancel_order" or amount is None else money(amount)
            if requested > remaining:
                raise BusinessError(f"本次最多可退 ¥{remaining:.2f}。")
            impact = (
                "取消入住并提交退款申请" if kind == "cancel_order" else "提交退款申请，到账后按累计金额更新订单"
            )
            extra.update(refund_amount=str(requested), impact=f"{impact}，本次手续费 ¥0.00，提交不代表到账。")
    policy = evaluate(doc, day)
    return {
        **extra,
        "hotel_id": hotel.id,
        "hotel_name": names.hotel_name if names else hotel.name,
        "city": hotel.city,
        "room_id": room.id,
        "room_name": names.room_name if names else room.name,
        "depart_date": day.isoformat(),
        "policy_id": doc.id,
        "version": doc.version,
        "policy_code": doc.policy_code,
        "policy_name": doc.name,
        "policy_hash": doc.file_hash,
        "policy_hint": policy["hint"] if kind not in PROCESS else "按照已提交的退款申请处理。",
    }


def action_label(kind, params):
    if params.get("live"):
        return "预订并支付" if kind == "book_room" else "原路退款"
    return LABELS[kind]


def public_card(action: PendingAction) -> dict:
    return {
        "action_id": action.id,
        "action_type": action.action_type,
        "label": action_label(action.action_type, action.params),
        "summary": action.summary,
        "status": action.status,
        "created_at": action.created_at.isoformat(),
        "expires_at": action.expires_at.isoformat(),
        "receipt": action.result,
        "session_id": action.session_id,
        "params": {k: v for k, v in action.params.items() if k not in {"app_user_id", "policy_hash"}},
    }


def audit(db: Session, action: PendingAction, event: str, result: str = "ok", **detail: object) -> None:
    p = action.params
    linked = (action.result or {}).get("result") or {}
    db.add(
        AuditLog(
            user_id=action.user_id,
            session_id=action.session_id,
            action_id=action.id,
            order_no=linked.get("order_no", p.get("order_no", "")),
            action=event,
            result=result,
            detail={
                "kind": action.action_type,
                "order_before": p.get("order_status"),
                "refund_before": p.get("refund_status"),
                "hotel_name": p["hotel_name"],
                "policy_id": p["policy_id"],
                "version": p["version"],
                "amount": p.get("refund_amount", p["price"]),
                **detail,
            },
        )
    )


def close_card(db: Session, action: PendingAction, status: str, message: str) -> dict:
    action.status = status
    action.result = {"action_id": action.id, "status": status, "message": message, "result": None}
    audit(db, action, f"action.{status}", status, message=message)
    return action.result


def invalidate(db: Session, session: ChatSession, *, except_order: int | None = None) -> None:
    """具体换单跨对话和管理页生效。未选定新订单时，只清除当前会话的旧卡。"""
    stmt = select(PendingAction).where(
        PendingAction.user_id == session.user_id, PendingAction.status == "created"
    )
    if except_order is None:
        stmt = stmt.where(PendingAction.session_id == session.id)
    else:
        stmt = stmt.where(PendingAction.order_id.is_not(None))
    for action in db.scalars(stmt.with_for_update()):
        if except_order is None or action.order_id != except_order:
            close_card(db, action, "invalidated", "已切换订单或重新试算，这张确认卡已失效。")


def get_session(db: Session, user: User, session_id: int | None) -> ChatSession:
    stmt = select(ChatSession).where(
        ChatSession.user_id == user.id, ChatSession.auth_version == user.auth_version
    )
    if session_id:
        session = db.scalar(stmt.where(ChatSession.id == session_id).with_for_update())
        if not session:
            raise PermissionDenied("无法访问该会话。")
    else:
        session = db.scalar(stmt.where(ChatSession.private_order.is_(True)).with_for_update())
        if not session:
            session = ChatSession(
                user_id=user.id, auth_version=user.auth_version, private_order=True, title="订单办理"
            )
            db.add(session)
            db.flush()
    return session


def prepare(
    uid: int,
    kind: str,
    *,
    session_id: int | None = None,
    turn_id: int | None = None,
    reason: str = "",
    **kwargs,
) -> dict:
    with transaction() as db:
        user = current(db, uid, lock=True)
        authorize(user, kind, merchant=kwargs.get("merchant", False))
        session = get_session(db, user, session_id)
        if turn_id:
            turn = db.get(ChatTurn, turn_id)
            if not turn or turn.session_id != session.id or turn.status != "running":
                raise BusinessError("当前对话已结束，请重新发起。")
        params = snapshot(db, user, kind, **kwargs)
        params["reason"] = redact(reason.strip())[:200]
        if params.get("order_id"):
            invalidate(db, session, except_order=params["order_id"])
            db.flush()
        invalidate(db, session)
        session.context = {**session.context, "order_id": params.get("order_id")}
        amount = params.get("refund_amount", params["price"])
        action = PendingAction(
            user_id=uid,
            session_id=session.id,
            turn_id=turn_id,
            order_id=params.get("order_id"),
            action_type=kind,
            params=params,
            status="created",
            expires_at=now() + timedelta(minutes=10),
            summary=f"{action_label(kind, params)} · {params['hotel_name']} · ¥{amount}",
        )
        db.add(action)
        db.flush()
        audit(db, action, "action.create")
        return public_card(action)


def _execute(db: Session, action: PendingAction, params: dict) -> dict:
    kind = action.action_type
    at = now()
    item = None
    if kind == "book_room":
        order = TravelOrder(
            order_no=f"XY{at:%y%m%d}{action.id:07d}",
            app_user_id=params["app_user_id"],
            hotel_id=params["hotel_id"],
            city=params["city"],
            room_id=params["room_id"],
            depart_date=date.fromisoformat(params["depart_date"]),
            amount=Decimal(params["price"]),
            policy_id=params["policy_id"],
            status="paid",
            paid_at=at,
        )
        db.add(order)
        db.flush()
        db.add(OrderNames(order_id=order.id, hotel_name=params["hotel_name"], room_name=params["room_name"]))
        action.order_id = order.id
        if params.get("coupon_id"):
            guest.hold_coupon(db, action.user_id, params["coupon_id"], order.id, params["discount"])
            guest.redeem_coupon(db, order.id)
        message = "支付成功，已加入我的订单。" if params.get("live") else "模拟预订成功，已加入我的订单。"
    else:
        order = db.get(TravelOrder, action.order_id)
        order.revision += 1
        if kind in PROCESS:
            item = db.get(OrderRefund, params["refund_id"])
            if kind == "start_refund":
                item.status, item.processing_at = "processing", at
                message = "已受理，正在处理退款。"
            elif kind == "reject_refund":
                item.status, item.processed_at = "rejected", at
                message = "已驳回此次退款申请。"
            else:
                item.status, item.processed_at = "refunded", at
                if order.status != "cancelled":
                    order.status = "refunded" if item.amount == Decimal(params["balance"]) else "partial_refund"
                message = (
                    f"原路退款成功 ¥{item.amount:.2f}。"
                    if params.get("live")
                    else f"已记录模拟到账 ¥{item.amount:.2f}。"
                )
        else:
            item = OrderRefund(
                order_id=order.id,
                refund_no=f"RF{at:%y%m%d}{action.id:07d}",
                origin=kind,
                amount=Decimal(params["refund_amount"]),
                reason=action.params["reason"],
                status="applied",
                applied_at=at,
            )
            db.add(item)
            if kind == "cancel_order":
                order.status = "cancelled"
            message = (
                "订单已取消，" if kind == "cancel_order" else ""
            ) + "退款申请已提交，等待受理，尚未到账。"
    result = {"order_id": order.id, "order_no": order.order_no, "order_status": order.status}
    if item:
        result.update(refund_no=item.refund_no, refund_status=item.status, refund_amount=str(item.amount))
    action.status = "confirmed"
    action.executed_at = at
    action.result = {"action_id": action.id, "status": "succeeded", "message": message, "result": result}
    audit(
        db,
        action,
        "action.confirm",
        order_after=order.status,
        refund_after=result.get("refund_status"),
        refund_no=result.get("refund_no"),
        confirmed_at=at.isoformat(),
    )
    return action.result


def load_card(db: Session, user: User, action_id: int) -> PendingAction:
    action = db.scalar(
        select(PendingAction)
        .where(PendingAction.id == action_id, PendingAction.user_id == user.id)
        .with_for_update()
    )
    if not action or db.get(ChatSession, action.session_id).auth_version != user.auth_version:
        raise PermissionDenied("这张确认卡不属于当前账号或权限已变化。")
    merchant = action.params.get("merchant", False)
    authorize(user, action.action_type, merchant=merchant)
    if merchant:
        from app.engines.merchants import merchant_order

        merchant_order(db, user, action.order_id)
    if action.status == "created" and action.expires_at <= now():
        close_card(db, action, "expired", "确认已超过 10 分钟，请重新核对价格和条款。")
    return action


def confirm(uid: int, action_id: int, decision: str) -> dict:
    if decision not in {"confirm", "reject"}:
        raise BusinessError("请选择确认或撤回。")
    with transaction() as db:
        user = current(db, uid, lock=True)
        action = load_card(db, user, action_id)
        if action.status != "created":
            audit(db, action, "action.replay", "replayed", previous=action.status, decision=decision)
            return {**action.result, "replayed": True}
        if decision == "reject":
            return close_card(db, action, "rejected", "已撤回本次办理，订单未发生变更。")
        p = action.params
        try:
            fresh = snapshot(
                db,
                user,
                action.action_type,
                order_id=action.order_id,
                room_id=p["room_id"],
                day=date.fromisoformat(p["depart_date"]),
                amount=p.get("refund_amount"),
                refund_id=p.get("refund_id"),
                coupon_id=p.get("coupon_id"),
                merchant=p.get("merchant", False),
            )
        except BusinessError as exc:
            return close_card(db, action, "invalidated", str(exc))
        if fresh != {key: val for key, val in p.items() if key != "reason"}:
            return close_card(
                db, action, "invalidated", "订单状态、价格或条款发生变化，请核对最新条件后重新办理。"
            )
        if action.expires_at <= now():
            return close_card(db, action, "expired", "确认已过期，请重新核对。")
        if fresh.get("live"):
            raise BusinessError("请在收银台完成渠道确认。")
        return _execute(db, action, fresh)
