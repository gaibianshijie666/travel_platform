"""在授权范围内查询订单与房态。酒店数据按一间一晚展示。"""

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, insert, or_, select
from sqlalchemy.orm import Session

from app.core.common import BusinessError, money, redact, today
from app.core.permissions import order_scope
from app.core.policy import ROOM_KINDS, effective, evaluate, select_policy
from app.models import (
    AppUser,
    Document,
    Hotel,
    HotelSale,
    MoneyFlow,
    OrderNames,
    OrderRefund,
    Room,
    RoomNight,
    RoomSale,
    TravelOrder,
    User,
)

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


def payment_holds(db: Session, room_id: int, start: date, end: date | None = None) -> dict[date, int]:
    from app.models.operations import OPEN_FLOWS, MoneyFlow

    stmt = select(MoneyFlow.day, func.count()).where(
        MoneyFlow.room_id == room_id, MoneyFlow.day >= start, MoneyFlow.state.in_(OPEN_FLOWS)
    )
    if end:
        stmt = stmt.where(MoneyFlow.day <= end)
    return dict(db.execute(stmt.group_by(MoneyFlow.day)).all())


def free_stock(db: Session, day: date) -> dict[int, int]:
    reserved = (
        select(TravelOrder.room_id, func.count())
        .where(TravelOrder.depart_date == day, TravelOrder.status.not_in(["cancelled", "refunded"]))
        .group_by(TravelOrder.room_id)
    )
    from app.models.operations import OPEN_FLOWS, MoneyFlow

    result = {rid: n for rid, n in db.execute(reserved)}
    held = (
        select(MoneyFlow.room_id, func.count())
        .where(MoneyFlow.day == day, MoneyFlow.state.in_(OPEN_FLOWS))
        .group_by(MoneyFlow.room_id)
    )
    for rid, n in db.execute(held):
        result[rid] = result.get(rid, 0) + n
    return result


def nightly_price(room: Room, day: date, night: RoomNight | None = None) -> Decimal:
    # 日历价是最终价，不叠加周末加价。
    if night and night.price is not None:
        return night.price
    return room.price + (Decimal("30.00") if day.weekday() in (4, 5) else 0)


def nightly_stock(room: Room, night: RoomNight | None = None) -> int:
    return night.stock if night and night.stock is not None else room.stock


def room_category(kind: str):
    return or_(Room.kind == kind, Room.kind.startswith(kind + "-", autoescape=True))


def freeze_names(db: Session, hotel: Hotel, room: Room | None = None) -> None:
    """酒店已加锁。旧库订单仅在首次更名前补记名称，避免改写后来的历史。"""
    stmt = (
        select(TravelOrder.id, Room.name)
        .join(Room, Room.id == TravelOrder.room_id)
        .outerjoin(OrderNames, OrderNames.order_id == TravelOrder.id)
        .where(TravelOrder.hotel_id == hotel.id, OrderNames.order_id.is_(None))
    )
    if room:
        stmt = stmt.where(TravelOrder.room_id == room.id)
    for batch in db.execute(stmt).partitions(500):
        db.execute(
            insert(OrderNames),
            [dict(order_id=key, hotel_name=hotel.name, room_name=name) for key, name in batch],
        )


def room_card(
    hotel: Hotel, room: Room, doc: Document, day: date, sold: int, night: RoomNight | None = None
) -> dict:
    return {
        "room_id": room.id,
        "room_name": room.name,
        "kind": room.policy_kind,
        "kind_name": ROOM_KINDS[room.policy_kind],
        "hotel_id": hotel.id,
        "hotel_name": hotel.name,
        "address": hotel.address,
        "city": hotel.city,
        "star_level": hotel.star_level,
        "tags": hotel.tags.split("、") if hotel.tags else [],
        "score": hotel.score,
        "price": float(nightly_price(room, day, night)),
        "stock": max(nightly_stock(room, night) - sold, 0),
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
    stmt = (
        select(Hotel, Room, RoomNight)
        .join(Room, Room.hotel_id == Hotel.id)
        .outerjoin(HotelSale, HotelSale.hotel_id == Hotel.id)
        .outerjoin(RoomSale, RoomSale.room_id == Room.id)
        .outerjoin(RoomNight, (RoomNight.room_id == Room.id) & (RoomNight.day == day))
        .where(HotelSale.active.is_not(False), RoomSale.active.is_not(False))
        .order_by(Hotel.score.desc(), Hotel.id, Room.price.desc(), Room.id)
    )
    if city:
        stmt = stmt.where(Hotel.city == city)
    if keyword:
        stmt = stmt.where(
            Hotel.name.contains(keyword, autoescape=True)
            | Hotel.tags.contains(keyword, autoescape=True)
            | Room.name.contains(keyword, autoescape=True)
            | Hotel.address.contains(keyword, autoescape=True)
        )
    if star_level:
        stmt = stmt.where(Hotel.star_level >= star_level)
    if room_kind:
        stmt = stmt.where(room_category(room_kind))
    sold = free_stock(db, day)
    policies = effective(db, today(), policies_only=True)
    result = []
    for hotel, room, night in db.execute(stmt):
        try:
            doc = select_policy(policies, hotel, room)
        except BusinessError:
            continue
        card = room_card(hotel, room, doc, day, sold.get(room.id, 0), night)
        if card["stock"] < 1 or (free_cancel and not card["policy"]["free_cancel"]):
            continue
        if max_price is not None and nightly_price(room, day, night) > money(max_price):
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


def order_row(
    order: TravelOrder, hotel: Hotel, room: Room, latest: OrderRefund | None, names: OrderNames | None = None
) -> dict:
    return {
        "order_id": order.id,
        "order_no": order.order_no,
        "city": order.city,
        "hotel_id": hotel.id,
        "hotel_name": names.hotel_name if names else hotel.name,
        "room_name": names.room_name if names else room.name,
        "kind": room.policy_kind,
        "kind_name": ROOM_KINDS[room.policy_kind],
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
        select(TravelOrder, Hotel, Room, OrderRefund, OrderNames)
        .outerjoin(OrderNames, OrderNames.order_id == TravelOrder.id)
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
    ):
        if value:
            stmt = stmt.where(column == value)
    if room_kind:
        stmt = stmt.where(room_category(room_kind))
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
    row = order_row(order, hotel, room, records[0] if records else None, db.get(OrderNames, order.id))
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
            "payment_channel": db.scalar(
                select(MoneyFlow.channel).where(
                    MoneyFlow.order_id == order.id, MoneyFlow.kind == "pay", MoneyFlow.state == "success"
                )
            ),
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
