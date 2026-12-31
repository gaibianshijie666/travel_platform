"""个人游客入驻、资质审核、商家独立管理和线下对账。"""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_permission
from app.api.inventory import CalendarInput, HotelInput, HotelUpdate, Key, RoomInput, RoomUpdate
from app.core.common import BusinessError, today
from app.core.db import get_db, transaction
from app.core.permissions import PermissionDenied
from app.engines import merchant_settlements as bills
from app.engines import merchants as shop
from app.engines.biz import engine, inventory
from app.models import User
from app.models.merchant import Merchant

router = APIRouter(prefix="/merchants", tags=["商家经营"])
Actor = Annotated[User, Depends(get_current_user)]
Admin = Annotated[User, Depends(require_permission("merchants:review"))]
DB = Annotated[Session, Depends(get_db)]


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Application(Schema):
    name: str = Field(min_length=2, max_length=120)
    contact: str = Field(min_length=1, max_length=50)
    phone: str = Field(pattern=r"^\+?[0-9 -]{7,23}$")
    license_no: str = Field(pattern=r"^[A-Za-z0-9-]{6,40}$")
    revision: int | None = Field(default=None, gt=0)


class Review(Schema):
    decision: Literal["approved", "rejected"]
    revision: int = Field(gt=0)
    reason: str = Field(default="", max_length=300)


class Process(Schema):
    kind: Literal["start_refund", "reject_refund", "finish_refund"]
    order_id: int = Field(gt=0, le=2**63 - 1)
    refund_id: int = Field(gt=0, le=2**63 - 1)


class Statement(Schema):
    signature: str = Field(pattern="^[a-f0-9]{64}$")


class Record(Schema):
    reference: str = Field(min_length=1, max_length=80)


@router.get("/me")
def profile(user: Actor, db: DB):
    allowed = shop.personal(user)
    m = db.scalar(select(Merchant).where(Merchant.user_id == user.id)) if allowed else None
    return dict(eligible=allowed, merchant=shop.describe(m) if m else None)


@router.post("/apply")
def apply(
    user: Actor,
    name: str = Form(...),
    contact: str = Form(...),
    phone: str = Form(...),
    license_no: str = Form(...),
    revision: int | None = Form(None),
    file: UploadFile = File(...),
):
    try:
        form = Application(name=name, contact=contact, phone=phone, license_no=license_no, revision=revision)
    except ValidationError as exc:
        raise BusinessError("请核实商家名称、联系人、联系电话和资质编号。") from exc
    if sum(c.isdigit() for c in form.phone) < 7:
        raise BusinessError("请填写有效的联系电话。")
    return shop.apply(user, form, file.file.read(shop.MAX_BYTES + 1))


@router.get("/review")
def applications(user: Admin, db: DB):
    shop.reviewer(user)
    rows = db.scalars(select(Merchant).order_by(Merchant.created_at.desc(), Merchant.id.desc()))
    return {"items": [shop.describe(m) for m in rows]}


@router.get("/{merchant_id}/qualification")
def qualification(merchant_id: Key, user: Actor):
    with transaction() as db:
        u = shop.actor(db, user)
        m = db.get(Merchant, merchant_id)
        if not m:
            raise HTTPException(404, "找不到资质文件。")
        if u.id != m.user_id:
            shop.reviewer(u)
        elif not shop.personal(u):
            raise PermissionDenied("当前账号不可读取该文件。")
        shop.log(db, u, m, "qualification.read", revision=m.revision)
        suffix = {"application/pdf": "pdf", "image/png": "png", "image/jpeg": "jpg"}[m.license_type]
        return Response(
            m.qualification,
            media_type=m.license_type,
            headers={
                "Content-Disposition": f'attachment; filename="license-{m.id}-v{m.revision}.{suffix}"',
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "sandbox",
            },
        )


@router.post("/{merchant_id}/review")
def decide(merchant_id: Key, body: Review, user: Admin):
    return shop.review(user, merchant_id, **body.model_dump())


@router.get("/inventory/hotels")
def hotels(
    user: Actor,
    db: DB,
    day: date | None = None,
    city: str = Query("", max_length=32),
    keyword: str = Query("", max_length=128),
):
    return inventory.listing(db, user, day or today(), city.strip(), keyword.strip(), merchant=True)


@router.post("/inventory/hotels")
def new_hotel(body: HotelInput, user: Actor):
    return inventory.save_hotel(user, merchant=True, **body.model_dump())


@router.put("/inventory/hotels/{hotel_id}")
def hotel(hotel_id: Key, body: HotelUpdate, user: Actor):
    return inventory.save_hotel(user, merchant=True, hotel_id=hotel_id, **body.model_dump())


@router.post("/inventory/hotels/{hotel_id}/rooms")
def new_room(hotel_id: Key, body: RoomInput, user: Actor):
    return inventory.save_room(user, merchant=True, hotel_id=hotel_id, **body.model_dump())


@router.put("/inventory/rooms/{room_id}")
def room(room_id: Key, body: RoomUpdate, user: Actor):
    return inventory.save_room(user, merchant=True, room_id=room_id, **body.model_dump())


@router.put("/inventory/rooms/{room_id}/calendar")
def calendar(room_id: Key, body: CalendarInput, user: Actor):
    return inventory.calendar(user, room_id, merchant=True, **body.model_dump(exclude_unset=True))


@router.get("/orders")
def orders(
    user: Actor,
    db: DB,
    order_no: str = Query("", max_length=32),
    status: Literal["", "applied", "processing", "refunded", "rejected"] = "",
    page: int = Query(1, ge=1, le=10000000),
    size: int = Query(20, ge=1, le=100),
):
    return shop.orders(db, user, order_no, status, page, size)


@router.post("/actions")
def prepare(body: Process, user: Actor):
    return engine.prepare(user.id, merchant=True, **body.model_dump())


@router.get("/stats")
def stats(user: Actor, db: DB, start: date | None = None, end: date | None = None):
    return shop.stats(db, user, start or today().replace(day=1), end or today())


@router.get("/settlements")
def statements(user: Actor, db: DB):
    return bills.history(db, user)


@router.get("/review/settlements")
def review_statements(user: Admin, db: DB):
    return bills.history(db, user, True)


@router.post("/settlements")
def request_settlement(body: Statement, user: Actor):
    return bills.submit(user, body.signature)


@router.post("/settlements/{bill_id}/record")
def record(bill_id: Key, body: Record, user: Admin):
    return bills.advance(user, bill_id, body.reference)


@router.post("/settlements/{bill_id}/confirm")
def confirm(bill_id: Key, user: Actor):
    return bills.advance(user, bill_id)
