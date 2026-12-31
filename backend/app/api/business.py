from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.common import BusinessError, today
from app.core.db import get_db, transaction
from app.core.permissions import check_permission, current
from app.engines.biz import engine, service
from app.engines.nl2sql.engine import METRICS
from app.models import Hotel, HotelSale, PendingAction, Room, RoomSale, User

router = APIRouter(prefix="/business", tags=["酒店与订单"])


class Preview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["book_room", "cancel_order", "apply_refund", "start_refund", "finish_refund", "reject_refund"]
    order_id: int | None = Field(default=None, gt=0)
    room_id: int | None = Field(default=None, gt=0)
    day: date | None = None
    refund_id: int | None = Field(default=None, gt=0)
    amount: Decimal | None = Field(default=None, gt=0, max_digits=10, decimal_places=2)
    reason: str = Field(default="", max_length=200)


@router.get("/destinations")
def destinations(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict]:
    stmt = select(Hotel).order_by(Hotel.id)
    if user.scope_city and "orders:manage" in user.permissions:
        stmt = stmt.where(Hotel.city == user.scope_city)
    if "orders:manage" not in user.permissions:
        # 管理端仍需用停售酒店筛选历史订单；游客端只列有上架房型的目的地。
        available = (
            select(Room.id)
            .outerjoin(RoomSale, RoomSale.room_id == Room.id)
            .where(Room.hotel_id == Hotel.id, RoomSale.active.is_not(False))
        )
        stmt = stmt.outerjoin(HotelSale, HotelSale.hotel_id == Hotel.id).where(
            HotelSale.active.is_not(False), available.exists()
        )
    return [{"id": h.id, "city": h.city, "name": h.name} for h in db.scalars(stmt)]


@router.get("/hotels")
def hotels(
    day: date | None = None,
    city: str = Query("", max_length=32),
    keyword: str = Query("", max_length=128),
    max_price: float | None = Query(None, gt=0, le=99999999),
    free_cancel: bool = False,
    star_level: int = Query(0, ge=0, le=5),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return {
        "items": service.search_hotels(
            db,
            day=day or today() + timedelta(days=3),
            city=city,
            keyword=keyword.strip(),
            max_price=max_price,
            free_cancel=free_cancel,
            star_level=star_level,
        )
    }


@router.get("/orders")
def orders(
    order_no: str = Query("", max_length=32),
    status: str = "",
    city: str = "",
    hotel_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    refund_status: str = "",
    upcoming: bool = False,
    metric: str = "",
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    if metric:
        check_permission(user, "reports:read")
        if metric not in METRICS or not date_from or not date_to:
            raise BusinessError("请提供有效的经营指标和日期范围。")
    result = service.list_orders(
        db,
        user,
        order_no=order_no.strip().upper(),
        status=status,
        city=city,
        hotel_id=hotel_id,
        date_from=date_from,
        date_to=date_to,
        refund_status=refund_status,
        page=page,
        size=size,
        upcoming=upcoming,
        time_field=METRICS[metric].date_field if metric else "created_at",
    )
    if metric:
        result["basis"] = METRICS[metric].name + "，" + METRICS[metric].definition
    return result


@router.get("/orders/{order_id}")
def order_detail(order_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    try:
        order = service.require_order(db, user, order_id=order_id)
    except BusinessError as exc:
        raise HTTPException(404, str(exc)) from exc
    return service.detail(db, user, order)


@router.post("/orders/{order_id}/select")
def select_order(order_id: int, user: User = Depends(get_current_user)) -> dict:
    with transaction() as db:
        actor = current(db, user.id, lock=True)
        order = service.require_order(db, actor, order_id=order_id)
        session = engine.get_session(db, actor, None)
        engine.invalidate(db, session, except_order=order.id)
        session.context = {"order_id": order.id}
        return service.detail(db, actor, order)


@router.post("/actions")
def preview(body: Preview, user: User = Depends(get_current_user)) -> dict:
    return engine.prepare(user.id, **body.model_dump())


@router.get("/actions")
def pending(user: User = Depends(get_current_user)) -> list[dict]:
    with transaction() as db:
        actor = current(db, user.id, lock=True)
        ids = list(
            db.scalars(
                select(PendingAction.id).where(
                    PendingAction.user_id == actor.id, PendingAction.status == "created"
                )
            )
        )
        cards = [engine.load_card(db, actor, action_id) for action_id in ids]
        return [engine.public_card(a) for a in cards if a.status == "created"]
