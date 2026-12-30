"""在授权范围内查询订单与房态。酒店数据按一间一晚展示。"""

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.common import BusinessError, money, redact, today
from app.core.permissions import order_scope
from app.core.policy import ROOM_KINDS, effective, evaluate, select_policy
from app.models import AppUser, Document, Hotel, OrderRefund, Room, TravelOrder, User

ORDER_LABELS = {
    "paid": "已支付",
    "cancelled": "已取消",
    "completed": "已完成",
    "partial_refund": "部分退款",
    "refunded": "已退款",
}
REFUND_LABELS = {
    "applied": "申请已提交",
    "processing": "退款处理中",
    "refunded": "已到账",
    "rejected": "已驳回",
}


def free_stock(db: Session, day: date) -> dict[int, int]:
    reserved = (
        select(TravelOrder.room_id, func.count())
        .where(TravelOrder.depart_date == day, TravelOrder.status.not_in(["cancelled", "refunded"]))
        .group_by(TravelOrder.room_id)
    )
    return {rid: n for rid, n in db.execute(reserved)}


def nightly_price(room: Room, day: date) -> Decimal:
    return room.price + (Decimal("30.00") if day.weekday() in (4, 5) else 0)


def room_card(hotel: Hotel, room: Room, doc: Document, day: date, sold: int) -> dict:
    return {
        "room_id": room.id,
        "room_name": room.name,
        "kind": room.kind,
        "kind_name": ROOM_KINDS[room.kind],
        "hotel_id": hotel.id,
        "hotel_name": hotel.name,
        "address": hotel.address,
        "city": hotel.city,
        "star_level": hotel.star_level,
        "tags": hotel.tags.split("、"),
        "score": hotel.score,
        "price": float(nightly_price(room, day)),
        "stock": max(room.stock - sold, 0),
        "depart_date": day.isoformat(),
        "policy": evaluate(doc, day),
    }


def validate_day(day: date) -> None:
    if not today() <= day <= today() + timedelta(days=365):
        raise BusinessError("请选择今天至未来 365 天内的入住日期。")


def search_hotels(
    db: Session,
    *,
    day: date,
    city: str = "",
    keyword: str = "",
    max_price: float | None = None,
    free_cancel: bool = False,
    star_level: int = 0,
    room_kind: str = "",
) -> list[dict]:
    validate_day(day)
    stmt = select(Hotel, Room).join(Room).order_by(Hotel.score.desc(), Hotel.id, Room.price.desc())
    if city:
        stmt = stmt.where(Hotel.city == city)
    if keyword:
        stmt = stmt.where(
            Hotel.name.contains(keyword, autoescape=True) | Hotel.tags.contains(keyword, autoescape=True)
        )
    if star_level:
        stmt = stmt.where(Hotel.star_level >= star_level)
    if room_kind:
        stmt = stmt.where(Room.kind == room_kind)
    sold = free_stock(db, day)
    policies = effective(db, today(), policies_only=True)
    result = []
    for hotel, room in db.execute(stmt):
        try:
            doc = select_policy(policies, hotel, room)
        except BusinessError:
            continue
        card = room_card(hotel, room, doc, day, sold.get(room.id, 0))
        if card["stock"] < 1 or (free_cancel and not card["policy"]["free_cancel"]):
            continue
        if max_price is not None and nightly_price(room, day) > money(max_price):
            continue
        result.append(card)
    return result


def require_order(
    db: Session, user: User, *, order_no: str = "", order_id: int | None = None, lock: bool = False
) -> TravelOrder:
    stmt = select(TravelOrder).where(order_scope(user))
    if order_id:
        stmt = stmt.where(TravelOrder.id == order_id)
    elif order_no:
        stmt = stmt.where(TravelOrder.order_no == order_no)
    else:
        raise BusinessError("请选择需要核对的订单。")
    if lock:
        stmt = stmt.with_for_update()
    order = db.scalar(stmt)
    if not order:
        raise BusinessError("没有找到可访问的订单，请核对订单号。")
    return order


def order_row(order: TravelOrder, hotel: Hotel, room: Room, latest: OrderRefund | None) -> dict:
    return {
        "order_id": order.id,
        "order_no": order.order_no,
        "city": order.city,
        "hotel_id": hotel.id,
        "hotel_name": hotel.name,
        "room_name": room.name,
        "kind": room.kind,
        "kind_name": ROOM_KINDS[room.kind],
        "depart_date": order.depart_date.isoformat(),
        "status": order.status,
        "status_label": ORDER_LABELS[order.status],
        "refund_status": latest.status if latest else "",
        "refund_label": REFUND_LABELS[latest.status] if latest else "",
        "amount": float(order.amount),
        "created_at": order.created_at.isoformat(),
    }


def list_orders(
    db: Session,
    user: User,
    *,
    order_no: str = "",
    status: str = "",
    city: str = "",
    hotel_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    refund_status: str = "",
    page: int = 1,
    size: int = 20,
    upcoming: bool = False,
    depart_date: date | None = None,
    room_kind: str = "",
    time_field: str = "created_at",
) -> dict:
    if date_to == date.max or date_from and date_to and date_from > date_to:
        raise BusinessError("开始日期不能晚于结束日期。")
    last_id = (
        select(func.max(OrderRefund.id)).where(OrderRefund.order_id == TravelOrder.id).correlate(TravelOrder)
    )
    stmt = (
        select(TravelOrder, Hotel, Room, OrderRefund)
        .join(Hotel, TravelOrder.hotel_id == Hotel.id)
        .join(Room, TravelOrder.room_id == Room.id)
        .outerjoin(
            OrderRefund,
            (OrderRefund.order_id == TravelOrder.id) & (OrderRefund.id == last_id.scalar_subquery()),
        )
        .where(order_scope(user))
    )
    for value, column in (
        (order_no, TravelOrder.order_no),
        (status, TravelOrder.status),
        (city, TravelOrder.city),
        (hotel_id, TravelOrder.hotel_id),
        (refund_status, OrderRefund.status),
        (depart_date, TravelOrder.depart_date),
        (room_kind, Room.kind),
    ):
        if value:
            stmt = stmt.where(column == value)
    # 对照报表时筛选命中该时段的订单，避免一单多笔退款导致订单列表重复。
    if time_field in ("applied_at", "processed_at"):
        stamp = OrderRefund.applied_at if time_field == "applied_at" else OrderRefund.processed_at
        matching = select(OrderRefund.order_id).where(stamp >= date_from, stamp < date_to + timedelta(days=1))
        if time_field == "processed_at":
            matching = matching.where(OrderRefund.status == "refunded")
        stmt = stmt.where(TravelOrder.id.in_(matching))
    else:
        stamp = TravelOrder.paid_at if time_field == "paid_at" else TravelOrder.created_at
        if date_from:
            stmt = stmt.where(stamp >= date_from)
        if date_to:
            stmt = stmt.where(stamp < date_to + timedelta(days=1))
    if upcoming:
        stmt = stmt.where(
            TravelOrder.depart_date >= today(), TravelOrder.status.in_(["paid", "partial_refund"])
        )
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    order_by = TravelOrder.depart_date.asc() if upcoming else TravelOrder.created_at.desc()
    tie_breaker = TravelOrder.id.asc() if upcoming else TravelOrder.id.desc()
    rows = db.execute(stmt.order_by(order_by, tie_breaker).offset((page - 1) * size).limit(size))
    return {"total": total, "items": [order_row(*row) for row in rows]}


def refunds(db: Session, order: TravelOrder, *, lock: bool = False) -> list[OrderRefund]:
    stmt = select(OrderRefund).where(OrderRefund.order_id == order.id).order_by(OrderRefund.id.desc())
    return list(db.scalars(stmt.with_for_update() if lock else stmt))


def balance(order: TravelOrder, records: list[OrderRefund]) -> Decimal:
    return order.amount - sum((r.amount for r in records if r.status == "refunded"), Decimal(0))


def detail(db: Session, user: User, order: TravelOrder) -> dict:
    hotel = db.get(Hotel, order.hotel_id)
    room = db.get(Room, order.room_id)
    traveler = db.get(AppUser, order.app_user_id)
    records = refunds(db, order)
    row = order_row(order, hotel, room, records[0] if records else None)
    terms = evaluate(db.get(Document, order.policy_id), order.depart_date)
    active = next((r for r in records if r.status in ("applied", "processing")), None)
    remaining = balance(order, records)
    blocked = ""
    if active:
        blocked = "已有退款在处理中，请查看下方进度。"
    elif order.status not in ("paid", "partial_refund") or remaining <= 0:
        blocked = f"订单{ORDER_LABELS[order.status]}，无法再次办理。"
    elif not terms["free_cancel"]:
        blocked = terms["hint"]
    return {
        "order": {
            **row,
            "contact_name": traveler.nickname[:1] + "**",
            "contact_phone": redact(traveler.phone),
            "paid_at": order.paid_at,
            "policy": terms,
            "balance": float(remaining),
            "blocked": blocked,
            "can_apply": not blocked and "actions:confirm" in user.permissions,
        },
        "refunds": [
            {
                "refund_id": r.id,
                "refund_no": r.refund_no,
                "amount": float(r.amount),
                "status": r.status,
                "status_label": REFUND_LABELS[r.status],
                "origin": r.origin,
                "reason": redact(r.reason),
                "applied_at": r.applied_at,
                "processing_at": r.processing_at,
                "processed_at": r.processed_at,
            }
            for r in records
        ],
    }
