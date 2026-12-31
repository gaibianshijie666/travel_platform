"""模拟酒店与订单。只向全新的独立演示库写入，重复启动不重置用户操作。"""

import random
from datetime import datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.common import now, today
from app.core.permissions import ROLES
from app.core.policy import select_policy
from app.core.security import hash_password
from app.models import AppUser, Document, Hotel, OrderRefund, Role, Room, TravelOrder, User

HOTELS = [
    ("大理", "听澜小筑", "洱海 · 才村码头", 4, 4.9, "湖景、早餐、亲子", 368),
    ("大理", "苍山行馆", "古城 · 人民路", 4, 4.8, "庭院、书房、可寄存", 298),
    ("大理", "风花里客栈", "喜洲 · 稻田边", 3, 4.6, "庭院、自行车、露台", 218),
    ("成都", "听澜小筑", "锦江 · 九眼桥", 4, 4.8, "江景、早餐、地铁", 338),
    ("成都", "竹影里酒店", "青羊 · 宽窄巷子", 5, 4.9, "亲子、花园、接站", 498),
    ("成都", "栖巷客舍", "武侯 · 锦里", 3, 4.5, "老街、洗衣房", 228),
    ("西安", "长安隐舍", "碑林 · 永宁门", 4, 4.8, "城墙景、地铁", 318),
    ("西安", "曲江别院", "雁塔 · 大雁塔", 5, 4.9, "亲子、早餐、庭院", 528),
    ("三亚", "汐海度假酒店", "亚龙湾 · 海岸", 5, 4.9, "海景、泳池、亲子", 688),
    ("三亚", "椰岛旅舍", "三亚湾 · 椰梦长廊", 3, 4.6, "海景、露台", 308),
    ("丽江", "云上雪山客栈", "束河 · 古镇", 4, 4.7, "雪山景、茶室", 328),
    ("丽江", "花溪小院", "大研 · 古城", 3, 4.6, "庭院、接站", 258),
]
CITIES = list(dict.fromkeys(h[0] for h in HOTELS))


def seed_accounts(db: Session) -> None:
    roles = {code: Role(code=code, name=name, permissions=perms) for code, (name, perms) in ROLES.items()}
    db.add_all(roles.values())
    travelers = [
        AppUser(nickname=name, phone=f"1390000{i:04d}")
        for i, name in enumerate(["林夏", "方舟"] + [f"旅客{i}" for i in range(3, 63)], 1)
    ]
    db.add_all(travelers)
    db.flush()
    for username, name, role, idx, city in [
        ("traveler", "林夏", "traveler", 0, ""),
        ("guest", "方舟", "traveler", 1, ""),
        ("operator", "程远", "operator", None, ""),
        ("dali", "叶青", "operator", None, "大理"),
        ("admin", "管理员", "admin", None, ""),
    ]:
        db.add(
            User(
                username=username,
                name=name,
                role_id=roles[role].id,
                scope_city=city,
                app_user_id=travelers[idx].id if idx is not None else None,
                password_hash=hash_password("travel123"),
            )
        )
    for city, name, address, stars, score, tags, price in HOTELS:
        hotel = Hotel(city=city, name=name, address=address, star_level=stars, score=score, tags=tags)
        db.add(hotel)
        db.flush()
        db.add_all(
            [
                Room(hotel_id=hotel.id, name="舒适大床房", kind="standard", price=price, stock=6),
                Room(hotel_id=hotel.id, name="限时特价房", kind="special", price=price - 80, stock=3),
            ]
        )
    db.flush()


def seed_orders(db: Session, *, expanded: bool = False) -> None:
    rng = random.Random(921)
    at = now()
    hotels = list(db.scalars(select(Hotel).order_by(Hotel.id)))
    rooms = {(r.hotel_id, r.kind): r for r in db.scalars(select(Room))}
    users = list(db.scalars(select(AppUser.id).order_by(AppUser.id)))
    docs = list(db.scalars(select(Document).where(Document.policy_code != "")))
    first = datetime.combine(today().replace(day=1), time())
    previous = first - timedelta(days=1)

    def make(
        no: str,
        h: int,
        u: int,
        created: datetime,
        days: int,
        kind: str = "standard",
        status: str = "paid",
        amount: int | None = None,
    ) -> TravelOrder:
        hotel = hotels[h]
        room = rooms[hotel.id, kind]
        applicable = [
            d
            for d in docs
            if d.valid_from <= created.date() and (not d.valid_to or created.date() <= d.valid_to)
        ]
        doc = select_policy(applicable, hotel, room)
        order = TravelOrder(
            order_no=no,
            app_user_id=users[u],
            hotel_id=hotel.id,
            room_id=room.id,
            policy_id=doc.id,
            city=hotel.city,
            status=status,
            amount=amount or room.price,
            created_at=created,
            paid_at=created,
            depart_date=created.date() + timedelta(days=days),
        )
        db.add(order)
        return order

    def refund(order: TravelOrder, suffix: str, amount: int, applied: datetime, paid: datetime | None) -> None:
        db.flush()
        db.add(
            OrderRefund(
                order_id=order.id,
                refund_no=f"R{suffix}",
                amount=Decimal(amount),
                reason="行程有变",
                applied_at=applied,
                created_at=applied,
                processing_at=applied + (paid - applied) / 2 if paid else None,
                processed_at=paid,
                status="refunded" if paid else "applied",
            )
        )

    make("XY1001", 0, 0, at - timedelta(days=1), 6)
    make("XY1002", 0, 0, at - timedelta(days=1), 6, kind="special")
    make("XY1003", 3, 0, at - timedelta(days=2), 12)
    make("XY1004", 6, 0, at - timedelta(days=8), 4, status="completed")
    make("XY2001", 1, 1, at - timedelta(days=1), 8)
    make("XY2002", 7, 1, at - timedelta(days=3), 12)
    cross = make("XY3001", 0, 0, previous - timedelta(days=3), 10, status="partial_refund")
    refund(cross, "3001A", 120, previous.replace(hour=19), min(first + timedelta(hours=9), at))
    refund(cross, "3001B", 30, previous.replace(hour=22), min(first + timedelta(hours=10), at))
    pending = make("XY4001", 0, 2, at - timedelta(days=1), 11)
    refund(pending, "4001", 80, at - timedelta(hours=1), None)
    for i in range(5100 if expanded else 640):
        created = at - timedelta(
            days=rng.randint(1, 125) if i < 640 else rng.randint(13, 730), hours=rng.randint(0, 20)
        )
        days = rng.randint(2, 11)
        active = created.date() + timedelta(days=days) >= today()
        repay = rng.random() < 0.13
        kind = "special" if not repay and rng.random() < 0.28 else "standard"
        status = "refunded" if repay else "paid" if active else "completed"
        order = make(
            f"YL{i + 10001}",
            rng.randrange(len(hotels)),
            rng.randrange(2, len(users)),
            created,
            days,
            kind,
            status,
        )
        if repay:
            refund(
                order,
                str(i + 10001),
                int(order.amount),
                created + timedelta(hours=1),
                min(at, created + timedelta(hours=rng.randint(4, 56))),
            )
    db.flush()
