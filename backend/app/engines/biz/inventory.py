"""酒店与房型维护。与下单共用酒店、房型行锁，日历变更和审计在同一事务提交。"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.common import BusinessError, money, today
from app.core.db import transaction
from app.core.permissions import PermissionDenied, check_permission, current
from app.engines import merchants
from app.engines.biz import service
from app.models import AuditLog, Hotel, HotelSale, Role, Room, RoomNight, RoomSale, TravelOrder, User
from app.models.merchant import MerchantHotel


def _hotel_info(hotel, sale):
    return dict(
        id=hotel.id,
        name=hotel.name,
        city=hotel.city,
        address=hotel.address,
        star_level=hotel.star_level,
        score=hotel.score,
        tags=hotel.tags.split("、") if hotel.tags else [],
        active=sale.active if sale else True,
        revision=sale.revision if sale else 1,
    )


def _room_info(room, sale):
    return dict(
        id=room.id,
        name=room.name,
        kind=room.policy_kind,
        price=float(room.price),
        stock=room.stock,
        active=sale.active if sale else True,
        revision=sale.revision if sale else 1,
    )


def _overrides(night):
    return dict(
        price_override=float(night.price) if night and night.price is not None else None,
        stock_override=night.stock if night else None,
    )


def _scope(actor, city):
    if actor.scope_city and city != actor.scope_city:
        raise PermissionDenied("该城市不在当前账号的库存管理范围内。")


def listing(db: Session, actor: User, day: date, city: str, keyword: str, *, merchant: bool = False) -> dict:
    service.validate_day(day)
    if merchant:
        owner = merchants.authorize(db, actor)
        scope = Hotel.id.in_(select(MerchantHotel.hotel_id).where(MerchantHotel.merchant_id == owner.id))
    else:
        check_permission(actor, "inventory:manage")
        scope = Hotel.city == actor.scope_city if actor.scope_city else True
    if city:
        _scope(actor, city)
    cities = (
        [actor.scope_city]
        if actor.scope_city
        else list(db.scalars(select(Hotel.city).where(scope).distinct().order_by(Hotel.city)))
    )
    stmt = select(Hotel, HotelSale).outerjoin(HotelSale, HotelSale.hotel_id == Hotel.id).where(scope)
    if actor.scope_city or city:
        stmt = stmt.where(Hotel.city == (actor.scope_city or city))
    if keyword:
        by_room = select(Room.hotel_id).where(Room.name.contains(keyword, autoescape=True))
        stmt = stmt.where(
            or_(
                Hotel.name.contains(keyword, autoescape=True),
                Hotel.address.contains(keyword, autoescape=True),
                Hotel.tags.contains(keyword, autoescape=True),
                Hotel.id.in_(by_room),
            )
        )
    result = {h.id: {**_hotel_info(h, sale), "rooms": []} for h, sale in db.execute(stmt.order_by(Hotel.id))}
    if result:
        sold = service.free_stock(db, day)
        rooms = (
            select(Room, RoomSale, RoomNight)
            .outerjoin(RoomSale, RoomSale.room_id == Room.id)
            .outerjoin(RoomNight, (RoomNight.room_id == Room.id) & (RoomNight.day == day))
            .where(Room.hotel_id.in_(result))
            .order_by(Room.hotel_id, Room.id)
        )
        for room, sale, night in db.execute(rooms):
            hotel = result[room.hotel_id]
            info = _room_info(room, sale)
            total = service.nightly_stock(room, night)
            count = sold.get(room.id, 0)
            info.update(
                day_price=float(service.nightly_price(room, day, night)),
                day_stock=total,
                sold=count,
                available=max(total - count, 0) if hotel["active"] and info["active"] else 0,
                **_overrides(night),
            )
            hotel["rooms"].append(info)
    return {"items": list(result.values()), "cities": cities, "day": day}


@contextmanager
def _writer(actor: User, merchant: bool) -> Iterator[tuple[Session, int | None]]:
    with transaction() as db:
        user = current(db, actor.id, lock=True)
        if user.auth_version != actor.auth_version or user.scope_city != actor.scope_city:
            raise PermissionDenied("账号权限已变化，请重新登录。")
        if merchant:
            yield db, merchants.authorize(db, user, lock=True).id
        else:
            check_permission(user, "inventory:manage")
            yield db, None


def _hotel(db, actor, hotel_id, owner):
    if (
        owner is not None
        and db.scalar(select(MerchantHotel.merchant_id).where(MerchantHotel.hotel_id == hotel_id)) != owner
    ):
        raise PermissionDenied("该酒店不属于当前商家。")
    hotel = db.get(Hotel, hotel_id, with_for_update=True)
    if not hotel:
        raise HTTPException(404, "酒店不存在。")
    _scope(actor, hotel.city)
    return hotel


def _room(db, actor, room_id, owner):
    # 此处只读取不可修改的归属编号；依次锁定酒店和房型后再读取其余字段。
    hotel_id = db.scalar(select(Room.hotel_id).where(Room.id == room_id))
    if not hotel_id:
        raise HTTPException(404, "房型不存在。")
    hotel = _hotel(db, actor, hotel_id, owner)
    room = db.get(Room, room_id, with_for_update=True)
    if not room or room.hotel_id != hotel.id:
        raise HTTPException(404, "房型不存在。")
    return hotel, room


def _sale(db, target, expected):
    is_hotel = isinstance(target, Hotel)
    model = HotelSale if is_hotel else RoomSale
    sale = db.get(model, target.id, with_for_update=True)
    if not sale:
        key = {"hotel_id": target.id} if is_hotel else {"room_id": target.id}
        sale = model(**key, active=True, revision=1)
        db.add(sale)
    if sale.revision != expected:
        raise HTTPException(409, "资料已被更新，请刷新后重新核对。")
    return sale


def _audit(db, actor, event, hotel, sale, before, after, room=None):
    detail = {
        "hotel_id": hotel.id,
        "hotel_name": hotel.name,
        "city": hotel.city,
        "before": before,
        "after": after,
    }
    if room:
        detail["room_id"] = room.id
        detail["room_name"] = room.name
    db.add(AuditLog(user_id=actor.id, action=f"inventory.{event}", detail=detail))
    return {"id": room.id if room else hotel.id, "revision": sale.revision}


def save_hotel(
    actor: User,
    *,
    name: str,
    city: str,
    address: str,
    star_level: int,
    score: float,
    tags: list[str],
    active: bool,
    hotel_id: int | None = None,
    revision: int | None = None,
    merchant: bool = False,
):
    _scope(actor, city)
    labels = "、".join(dict.fromkeys(tags))
    if len(labels) > 256:
        raise BusinessError("标签总长度（含分隔符）不能超过 256 个字符。")
    with _writer(actor, merchant) as (db, owner):
        # 旧库没有城市+店名唯一约束。仅创建和改名时，先锁一条稳定的运营角色行，
        # 再锁酒店并按修订号复核，避免不同操作员在 MySQL READ COMMITTED 下同时通过查重。
        if db.get_bind().dialect.name == "mysql" and (
            hotel_id is None or db.scalar(select(Hotel.name).where(Hotel.id == hotel_id)) != name
        ):
            db.execute(select(Role.id).where(Role.code == "operator").with_for_update()).scalar_one()
        other = select(Hotel.id).where(Hotel.city == city, Hotel.name == name)
        if hotel_id is not None:
            hotel = _hotel(db, actor, hotel_id, owner)
            if city != hotel.city:
                raise BusinessError("酒店所属城市不可修改。")
            sale = _sale(db, hotel, revision)
            before = _hotel_info(hotel, sale)
            other = other.where(Hotel.id != hotel.id)
        else:
            hotel = Hotel(city=city)
            before = None
        if db.scalar(other):
            raise BusinessError("该城市已有同名酒店。")
        if before and hotel.name != name:
            service.freeze_names(db, hotel)
        hotel.name, hotel.address, hotel.star_level, hotel.score, hotel.tags = (
            name,
            address,
            star_level,
            score,
            labels,
        )
        if before:
            sale.revision += 1
            sale.active = active
        else:
            db.add(hotel)
            db.flush()
            sale = HotelSale(hotel_id=hotel.id, revision=1, active=active)
            db.add(sale)
            if owner is not None:
                db.add(MerchantHotel(hotel_id=hotel.id, merchant_id=owner))
        event = "hotel.update" if before else "hotel.create"
        return _audit(db, actor, event, hotel, sale, before, _hotel_info(hotel, sale))


def _reserved(db, room_id, start, end=None):
    stmt = select(TravelOrder.depart_date, func.count(TravelOrder.id)).where(
        TravelOrder.room_id == room_id,
        TravelOrder.depart_date >= start,
        TravelOrder.status.not_in(["cancelled", "refunded"]),
    )
    if end:
        stmt = stmt.where(TravelOrder.depart_date <= end)
    counts = dict(db.execute(stmt.group_by(TravelOrder.depart_date).order_by(TravelOrder.depart_date)).all())
    for day, qty in service.payment_holds(db, room_id, start, end).items():
        counts[day] = counts.get(day, 0) + qty
    return counts


def _check_stock(day, stock, sold):
    if stock < sold:
        raise BusinessError(f"{day} 已售 {sold} 间，当日总库存不能低于已售量。")


def save_room(
    actor: User,
    *,
    name: str,
    kind: str,
    price: Decimal,
    stock: int,
    active: bool,
    hotel_id: int | None = None,
    room_id: int | None = None,
    revision: int | None = None,
    merchant: bool = False,
):
    price = money(price)
    if price > Decimal("99999969.99"):
        raise BusinessError("基础房价应不超过 99999969.99 元，以包含周末加价。")
    with _writer(actor, merchant) as (db, owner):
        if room_id is not None:
            hotel, room = _room(db, actor, room_id, owner)
            sale = _sale(db, room, revision)
            if room.policy_kind != kind:
                raise BusinessError("已创建房型的退订类别不可更改。")
            before = _room_info(room, sale)
            if stock != room.stock:
                start = today()
                overridden = set(
                    db.scalars(
                        select(RoomNight.day).where(
                            RoomNight.room_id == room.id, RoomNight.day >= start, RoomNight.stock.is_not(None)
                        )
                    )
                )
                for day, count in _reserved(db, room.id, start).items():
                    if day not in overridden:
                        _check_stock(day, stock, count)
        else:
            hotel = _hotel(db, actor, hotel_id, owner)
            room = Room(hotel_id=hotel.id, kind=f"{kind}-{uuid4().hex[:12]}")
            before = None
        other = select(Room.id).where(Room.hotel_id == hotel.id, Room.name == name)
        if before:
            other = other.where(Room.id != room.id)
        if db.scalar(other):
            raise BusinessError("该酒店已有同名房型。")
        if before and room.name != name:
            service.freeze_names(db, hotel, room)
        room.name, room.price, room.stock = name, price, stock
        if before:
            sale.active = active
            sale.revision += 1
        else:
            db.add(room)
            db.flush()
            sale = RoomSale(room_id=room.id, revision=1, active=active)
            db.add(sale)
        event = "room.update" if before else "room.create"
        return _audit(db, actor, event, hotel, sale, before, _room_info(room, sale), room)


def calendar(
    actor: User, room_id: int, *, start: date, end: date, revision: int, merchant: bool = False, **changes
):
    service.validate_day(start)
    service.validate_day(end)
    days = (end - start).days + 1
    if not 1 <= days <= 31:
        raise BusinessError("请按先后顺序选择日期，每次最多覆盖 31 天。")
    if not changes or changes.keys() - {"price", "stock"}:
        raise BusinessError("请至少修改一项房价或库存。")
    if changes.get("price") is not None:
        changes["price"] = money(changes["price"])
    with _writer(actor, merchant) as (db, owner):
        hotel, room = _room(db, actor, room_id, owner)
        sale = _sale(db, room, revision)
        nights = {
            n.day: n
            for n in db.scalars(
                select(RoomNight)
                .where(RoomNight.room_id == room_id, RoomNight.day.between(start, end))
                .order_by(RoomNight.day)
                .with_for_update()
            )
        }
        sold = _reserved(db, room_id, start, end) if "stock" in changes else {}
        before = {"revision": sale.revision, "dates": {}}
        after = {"revision": sale.revision + 1, "dates": {}}
        for offset in range(days):
            day = start + timedelta(days=offset)
            night = nights.get(day)
            before["dates"][day.isoformat()] = _overrides(night)
            price = changes.get("price", night.price if night else None)
            stock = changes.get("stock", night.stock if night else None)
            if "stock" in changes:
                _check_stock(day, stock if stock is not None else room.stock, sold.get(day, 0))
            if stock is None and price is None:
                if night:
                    db.delete(night)
                night = None
            else:
                if not night:
                    night = RoomNight(room_id=room_id, day=day)
                    db.add(night)
                night.price, night.stock = price, stock
            after["dates"][day.isoformat()] = _overrides(night)
        sale.revision += 1
        return _audit(db, actor, "room.calendar", hotel, sale, before, after, room)
