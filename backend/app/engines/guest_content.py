"""图片解码、评价审核和适用范围校验。"""

import re
from io import BytesIO

from fastapi import HTTPException
from PIL import Image, ImageOps
from sqlalchemy import select

from app.core.common import BusinessError, redact, today
from app.core.permissions import PermissionDenied, check_permission, current
from app.models import Hotel, OrderRefund
from app.models.guest import GuestImage, HotelReview


def writer(db, actor, permission):
    user = current(db, actor.id, lock=True)
    check_permission(user, permission)
    if user.auth_version != actor.auth_version:
        raise PermissionDenied("账号状态已变更，请重新登录。")
    return user


def hotel_scope(actor, hotel):
    if not hotel or (actor.scope_city and actor.scope_city != hotel.city):
        raise HTTPException(404, "未找到可操作的酒店。")


def clean(value):
    value = value.strip()
    if not value or not value.replace("\n", "").replace("\r", "").isprintable():
        raise BusinessError("请填写有效文字。")
    if value != redact(value) or re.search(r"@|https?://|(?:\d[ -]?){10,}|(?:XY|YL)\d{4,}", value, re.I):
        raise BusinessError("请去掉联系方式、订单号、链接或长号码。")
    return value


def picture(file, *, avatar=False):
    raw = file.file.read(4 * 1024 * 1024 + 1)
    if len(raw) > 4 * 1024 * 1024:
        raise BusinessError("单张图片不能超过 4 MB。")
    try:
        with Image.open(BytesIO(raw), formats=["JPEG", "PNG", "WEBP"]) as image:
            if image.width * image.height > 16_000_000 or getattr(image, "is_animated", False):
                raise BusinessError("请上传不超过 1600 万像素的静态图片。")
            image.thumbnail((320, 320) if avatar else (1280, 1280))
            frame = ImageOps.exif_transpose(image).convert("RGBA")
            rgb = Image.new("RGB", frame.size, "white")
            rgb.paste(frame, mask=frame.getchannel("A"))
            if avatar:
                side = min(rgb.size)
                rgb = ImageOps.fit(rgb, (side, side))
            output = BytesIO()
            rgb.save(output, format="JPEG", quality=85)
            return output.getvalue()
    except BusinessError:
        raise
    except (Image.DecompressionBombError, OSError, ValueError, SyntaxError, OverflowError) as exc:
        raise BusinessError("图片无效，请使用 JPG、PNG 或 WebP 静态图片。") from exc


def can_review(db, order):
    completed = order.status == "completed" or (
        order.status in {"paid", "partial_refund"} and order.paid_at and order.depart_date < today()
    )
    return bool(
        completed
        and not db.scalar(
            select(OrderRefund.id)
            .where(OrderRefund.order_id == order.id, OrderRefund.status.in_(["applied", "processing"]))
            .limit(1)
        )
    )


def review_items(db, stmt, *, private=False):
    rows = db.execute(stmt.order_by(HotelReview.id.desc()).limit(100)).all()
    images = {}
    if rows:
        for iid, rid in db.execute(
            select(GuestImage.id, GuestImage.review_id)
            .where(GuestImage.review_id.in_([r.id for r, h in rows]))
            .order_by(GuestImage.id)
        ):
            images.setdefault(rid, []).append(iid)
    result = []
    for r, h in rows:
        item = dict(
            id=r.id,
            hotel_id=h.id,
            city=h.city,
            hotel_name=h.name,
            content=r.content,
            rating=r.rating,
            created_at=r.created_at,
            images=images.get(r.id, []),
            reply=r.reply,
        )
        if private:
            item.update(status=r.status, reason=r.reason, revision=r.revision)
        result.append(item)
    return result


def review_query():
    return select(HotelReview, Hotel).join(Hotel, Hotel.id == HotelReview.hotel_id)
