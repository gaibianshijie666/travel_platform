"""游客个人资料、住后点评、运营审核及领券中心。"""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_permission
from app.core.common import BusinessError, today
from app.core.db import get_db, transaction
from app.engines.biz.service import require_order
from app.engines.guest_content import (
    can_review,
    clean,
    hotel_scope,
    picture,
    review_items,
    review_query,
    writer,
)
from app.models import AppUser, AuditLog, Hotel, User
from app.models.guest import ClaimedCoupon, Coupon, GuestImage, GuestProfile, HotelReview

router = APIRouter(prefix="/guest", tags=["个人中心与运营"])
Buyer = Annotated[User, Depends(require_permission("orders:own"))]
Manager = Annotated[User, Depends(require_permission("orders:manage"))]
Actor = Annotated[User, Depends(get_current_user)]
DB = Annotated[Session, Depends(get_db)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Profile(Input):
    name: str = Field(min_length=1, max_length=32)
    home_city: str = Field(default="", max_length=32)
    bio: str = Field(default="", max_length=160)


class Moderation(Input):
    status: Literal["approved", "rejected"]
    reason: str = Field(default="", max_length=200)
    revision: int = Field(gt=0)


class Reply(Input):
    reply: str = Field(min_length=1, max_length=400)
    revision: int = Field(gt=0)


class Offer(Input):
    name: str = Field(min_length=1, max_length=64)
    city: str = Field(min_length=1, max_length=32)
    hotel_id: int | None = Field(default=None, gt=0)
    threshold: Decimal = Field(ge=0, max_digits=10, decimal_places=2)
    discount: Decimal = Field(gt=0, max_digits=10, decimal_places=2)
    quantity: int = Field(gt=0, le=100000)
    start: date
    end: date


class Toggle(Input):
    active: bool = Field(strict=True)


def profile(db, user, create=False):
    item = db.scalar(select(GuestProfile).where(GuestProfile.user_id == user.id))
    if item is None and create:
        item = GuestProfile(user_id=user.id)
        db.add(item)
        db.flush()
    return item


def display(user, item):
    return dict(
        name=user.name,
        username=user.username,
        home_city=item.home_city if item else "",
        bio=item.bio if item else "",
        avatar_url=f"/api/guest/avatar/{user.id}?v={item.avatar_version}"
        if item and item.avatar_version
        else "",
    )


@router.get("/profile")
def read_profile(actor: Buyer, db: DB):
    return display(actor, profile(db, actor))


@router.put("/profile")
def edit_profile(actor: Buyer, body: Profile):
    with transaction() as db:
        user = writer(db, actor, "orders:own")
        item = profile(db, user, True)
        user.name = clean(body.name)
        if user.app_user_id:
            db.get(AppUser, user.app_user_id).nickname = user.name
        item.home_city = clean(body.home_city) if body.home_city else ""
        item.bio = clean(body.bio) if body.bio else ""
        db.add(AuditLog(user_id=user.id, action="guest.profile"))
        return display(user, item)


def change_avatar(actor, content):
    with transaction() as db:
        user = writer(db, actor, "orders:own")
        item = profile(db, user, True)
        item.avatar = content
        item.avatar_version = item.avatar_version + 1 if content else 0
        db.add(AuditLog(user_id=user.id, action="guest.avatar", detail={"uploaded": bool(content)}))
        return display(user, item)


@router.put("/avatar")
def upload_avatar(actor: Buyer, file: UploadFile):
    return change_avatar(actor, picture(file, avatar=True))


@router.delete("/avatar")
def remove_avatar(actor: Buyer):
    return change_avatar(actor, None)


def jpeg(raw):
    return Response(
        raw,
        media_type="image/jpeg",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/avatar/{uid}")
def avatar(actor: Buyer, uid: int, db: DB):
    row = profile(db, actor) if actor.id == uid else None
    if not row or not row.avatar:
        raise HTTPException(404, "未设置头像。")
    return jpeg(row.avatar)


@router.get("/orders/{oid}/review")
def my_order_review(actor: Buyer, oid: int, db: DB):
    order = require_order(db, actor, order_id=oid)
    items = review_items(
        db,
        review_query().where(HotelReview.order_id == order.id, HotelReview.user_id == actor.id),
        private=True,
    )
    row = items[0] if items else None
    return {"review": row, "eligible": can_review(db, order) and (not row or row["status"] == "rejected")}


@router.post("/orders/{oid}/review")
def add_review(
    actor: Buyer,
    oid: int,
    rating: Annotated[int, Form(ge=1, le=5)],
    content: Annotated[str, Form(min_length=1, max_length=600)],
    images: Annotated[list[UploadFile] | None, File()] = None,
):
    if len(images or []) > 3:
        raise BusinessError("每条评价最多上传 3 张图片。")
    text = clean(content)
    photos = [picture(f) for f in images or []]
    with transaction() as db:
        user = writer(db, actor, "orders:own")
        order = require_order(db, user, order_id=oid, lock=True)
        if not can_review(db, order):
            raise BusinessError("请在离店后且退款处理结束后评价已入住的订单。")
        item = db.scalar(select(HotelReview).where(HotelReview.order_id == oid).with_for_update())
        if item:
            if item.user_id != actor.id or item.status != "rejected":
                raise HTTPException(409, "本订单已有评价，请勿重复提交。")
            db.execute(delete(GuestImage).where(GuestImage.review_id == item.id))
            item.revision += 1
        else:
            item = HotelReview(user_id=actor.id, order_id=oid, hotel_id=order.hotel_id)
            db.add(item)
        item.rating, item.content, item.status, item.reason, item.reply = rating, text, "pending", "", ""
        db.flush()
        db.add_all([GuestImage(review_id=item.id, content=img) for img in photos])
        db.add(
            AuditLog(
                user_id=actor.id,
                action="review.submit",
                order_no=order.order_no,
                detail={"review_id": item.id, "images": len(photos)},
            )
        )
        return {"id": item.id, "status": item.status}


@router.get("/reviews")
def published(actor: Actor, db: DB, hotel_id: int = Query(gt=0)):
    stmt = review_query().where(HotelReview.status == "approved", HotelReview.hotel_id == hotel_id)
    if actor.scope_city:
        stmt = stmt.where(Hotel.city == actor.scope_city)
    return review_items(db, stmt)


@router.get("/my-reviews")
def my_reviews(actor: Buyer, db: DB):
    return review_items(db, review_query().where(HotelReview.user_id == actor.id), private=True)


@router.get("/images/{ident}")
def image(actor: Actor, ident: int, db: DB):
    row = db.execute(
        select(GuestImage, HotelReview, Hotel)
        .join(HotelReview, HotelReview.id == GuestImage.review_id)
        .join(Hotel, Hotel.id == HotelReview.hotel_id)
        .where(GuestImage.id == ident)
    ).one_or_none()
    if not row:
        raise HTTPException(404, "图片不可用。")
    photo, item, hotel = row
    hotel_scope(actor, hotel)
    if item.status != "approved" and actor.id != item.user_id and "orders:manage" not in actor.permissions:
        raise HTTPException(404, "图片不可用。")
    return jpeg(photo.content)


@router.get("/manage/reviews")
def review_queue(actor: Manager, db: DB, status: Literal["pending", "approved", "rejected"] = "pending"):
    stmt = review_query().where(HotelReview.status == status)
    if actor.scope_city:
        stmt = stmt.where(Hotel.city == actor.scope_city)
    return review_items(db, stmt, private=True)


def review_action(actor, ident, body):
    with transaction() as db:
        user = writer(db, actor, "orders:manage")
        item = db.get(HotelReview, ident, with_for_update=True)
        if not item:
            raise HTTPException(404, "未找到评价。")
        hotel_scope(user, db.get(Hotel, item.hotel_id))
        if item.revision != body.revision:
            raise HTTPException(409, "评价已变化，请刷新后再操作。")
        if isinstance(body, Reply):
            if item.status != "approved":
                raise BusinessError("仅可回复已通过的评价。")
            item.reply = clean(body.reply)
            action = "review.reply"
        else:
            if item.status != "pending" and not (item.status == "approved" and body.status == "rejected"):
                raise BusinessError("请刷新后核实审核状态。")
            item.reason = clean(body.reason) if body.status == "rejected" else ""
            item.status = body.status
            item.reply = ""
            action = "review.moderate"
        item.revision += 1
        db.add(
            AuditLog(
                user_id=user.id,
                action=action,
                detail={"review_id": ident, "hotel_id": item.hotel_id, "status": item.status},
            )
        )
        return {"id": ident, "status": item.status, "revision": item.revision}


@router.put("/manage/reviews/{ident}")
def moderate(ident: int, actor: Manager, body: Moderation):
    return review_action(actor, ident, body)


@router.put("/manage/reviews/{ident}/reply")
def reply(ident: int, actor: Manager, body: Reply):
    return review_action(actor, ident, body)


def info(c, h):
    return dict(
        id=c.id,
        name=c.name,
        city=c.city,
        hotel_id=c.hotel_id,
        hotel_name=h.name if h else "",
        threshold=float(c.threshold),
        discount=float(c.discount),
        quantity=c.quantity,
        issued=c.issued,
        start=c.start,
        end=c.end,
        active=c.active,
    )


@router.get("/manage/coupons")
def management(actor: Manager, db: DB):
    stmt = select(Coupon, Hotel).outerjoin(Hotel, Hotel.id == Coupon.hotel_id)
    if actor.scope_city:
        stmt = stmt.where(Coupon.city == actor.scope_city)
    used = dict(
        db.execute(
            select(ClaimedCoupon.coupon_id, func.count())
            .where(
                ClaimedCoupon.status == "redeemed",
                ClaimedCoupon.coupon_id.in_(stmt.with_only_columns(Coupon.id)),
            )
            .group_by(ClaimedCoupon.coupon_id)
        ).all()
    )
    return [
        {**info(c, h), "redeemed": used.get(c.id, 0)} for c, h in db.execute(stmt.order_by(Coupon.id.desc()))
    ]


@router.post("/manage/coupons")
def issue(body: Offer, actor: Manager):
    if body.threshold > 0 and body.discount >= body.threshold:
        raise BusinessError("减免金额应小于门槛，零门槛优惠券除外。")
    if body.end < body.start or body.end < today() or body.start < today():
        raise BusinessError("请从今天起设置有效的领用日期。")
    if actor.scope_city and actor.scope_city != body.city:
        raise HTTPException(403, "不在当前账号的城市范围内。")
    with transaction() as db:
        user = writer(db, actor, "orders:manage")
        if user.scope_city and user.scope_city != body.city:
            raise HTTPException(403, "不在当前账号的城市范围内。")
        stmt = select(Hotel).where(Hotel.city == body.city)
        if body.hotel_id:
            stmt = stmt.where(Hotel.id == body.hotel_id)
        if not db.scalar(stmt.limit(1)):
            raise BusinessError("请核对城市与酒店。")
        item = Coupon(**body.model_dump(exclude={"name"}), name=clean(body.name), creator_id=user.id)
        db.add(item)
        db.flush()
        db.add(
            AuditLog(
                user_id=user.id,
                action="coupon.issue",
                detail={"coupon_id": item.id, "city": item.city, "quantity": item.quantity},
            )
        )
        return {"id": item.id}


@router.put("/manage/coupons/{ident}")
def availability(ident: int, actor: Manager, body: Toggle):
    with transaction() as db:
        user = writer(db, actor, "orders:manage")
        item = db.get(Coupon, ident, with_for_update=True)
        if not item or user.scope_city and item.city != user.scope_city:
            raise HTTPException(404, "未找到优惠券。")
        if item.end < today() and body.active:
            raise BusinessError("已结束的活动不能重新发放。")
        item.active = body.active
        db.add(
            AuditLog(
                user_id=user.id, action="coupon.toggle", detail={"coupon_id": item.id, "active": item.active}
            )
        )
        return {"active": item.active}


@router.get("/coupons")
def coupons(actor: Buyer, db: DB):
    stmt = (
        select(Coupon, Hotel, ClaimedCoupon)
        .outerjoin(Hotel, Hotel.id == Coupon.hotel_id)
        .outerjoin(ClaimedCoupon, (ClaimedCoupon.coupon_id == Coupon.id) & (ClaimedCoupon.user_id == actor.id))
        .where(
            ClaimedCoupon.id.is_not(None)
            | (
                Coupon.active.is_(True)
                & (Coupon.start <= today())
                & (Coupon.end >= today())
                & (Coupon.issued < Coupon.quantity)
            )
        )
    )
    items = []
    for c, h, claim in db.execute(stmt.order_by(Coupon.id.desc())):
        status = claim.status if claim else "claimable"
        if status == "available" and c.end < today():
            status = "expired"
        items.append({**info(c, h), "claim_id": claim.id if claim else None, "status": status})
    return items


@router.post("/coupons/{ident}/claim")
def claim_coupon(actor: Buyer, ident: int):
    with transaction() as db:
        user = writer(db, actor, "orders:own")
        coupon = db.get(Coupon, ident, with_for_update=True)
        if not coupon:
            raise HTTPException(404, "未找到优惠券。")
        prior = db.scalar(
            select(ClaimedCoupon).where(ClaimedCoupon.coupon_id == ident, ClaimedCoupon.user_id == user.id)
        )
        if prior:
            return {"id": prior.id, "existing": True}
        if not coupon.active or not coupon.start <= today() <= coupon.end or coupon.issued >= coupon.quantity:
            raise BusinessError("优惠券尚未开放、已过期或已领完。")
        row = ClaimedCoupon(user_id=user.id, coupon_id=ident)
        coupon.issued += 1
        db.add(row)
        db.flush()
        db.add(
            AuditLog(user_id=user.id, action="coupon.claim", detail={"coupon_id": ident, "claim_id": row.id})
        )
        return {"id": row.id, "existing": False}
