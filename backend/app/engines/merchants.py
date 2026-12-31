"""商家身份与订单范围。所有权由服务端账户绑定和商家酒店关联共同决定。"""

import warnings
from datetime import date, timedelta
from io import BytesIO

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.common import BusinessError, now, redact
from app.core.db import transaction
from app.core.permissions import PermissionDenied, check_permission, current
from app.engines.biz import service
from app.models import AuditLog, Hotel, OrderNames, OrderRefund, Room, TravelOrder, User
from app.models.merchant import Merchant, MerchantHotel

MAX_BYTES = 5 * 1024 * 1024


def personal(user):
    from app.api.auth import shared_account

    return (
        user.is_active and user.role.code == "traveler" and bool(user.app_user_id) and not shared_account(user)
    )


def authorize(db: Session, user: User, *, lock=False):
    if not personal(user):
        raise PermissionDenied("请使用个人游客账号办理商家业务。")
    stmt = select(Merchant).where(Merchant.user_id == user.id, Merchant.status == "approved")
    merchant = db.scalar(stmt.with_for_update() if lock else stmt)
    if not merchant:
        raise PermissionDenied("商家入驻通过审核后才能使用工作台。")
    return merchant


def actor(db, user):
    fresh = current(db, user.id, lock=True)
    if fresh.auth_version != user.auth_version:
        raise PermissionDenied("账号权限已变更，请重新登录。")
    return fresh


def reviewer(user):
    check_permission(user, "merchants:review")
    if user.scope_city:
        raise PermissionDenied("仅平台管理员可以审核商家。")


def merchant_order(db, user, order_id, *, lock=False):
    merchant = authorize(db, user, lock=lock)
    stmt = (
        select(TravelOrder)
        .join(MerchantHotel, MerchantHotel.hotel_id == TravelOrder.hotel_id)
        .where(MerchantHotel.merchant_id == merchant.id, TravelOrder.id == order_id)
    )
    order = db.scalar(stmt.with_for_update() if lock else stmt)
    if not order:
        raise PermissionDenied("该订单不属于当前商家。")
    if order.app_user_id == user.app_user_id:
        raise PermissionDenied("本人预订的退款请由平台处理。")
    return order


def log(db, user, merchant, event, **details):
    db.add(
        AuditLog(user_id=user.id, action="merchant." + event, detail={"merchant_id": merchant.id, **details})
    )


def validate_file(raw: bytes):
    from PIL import Image, ImageOps
    from pypdf import PdfReader

    if not raw or len(raw) > MAX_BYTES:
        raise HTTPException(413, "资质文件不能为空且不能超过 5 MB。")
    try:
        if raw.startswith(b"%PDF-"):
            with PdfReader(BytesIO(raw), strict=True) as pdf:
                if pdf.is_encrypted or not 1 <= len(pdf.pages) <= 10:
                    raise BusinessError("请上传未加密的 1 至 10 页资质 PDF。")
            return "application/pdf", raw
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(raw), formats=["JPEG", "PNG"]) as image:
                if image.width * image.height > 16_000_000 or getattr(image, "is_animated", False):
                    raise BusinessError("请上传不超过 1600 万像素的静态图片。")
                fmt = image.format
                flattened = ImageOps.exif_transpose(image).convert("RGB" if fmt == "JPEG" else "RGBA")
                output = BytesIO()
                flattened.info.clear()
                flattened.save(output, fmt, quality=92)
        data = output.getvalue()
        if len(data) > MAX_BYTES:
            raise HTTPException(413, "图片处理后超过 5 MB，请缩小图片。")
        return Image.MIME[fmt], data
    except (BusinessError, HTTPException):
        raise
    except Exception as exc:
        raise BusinessError("资质文件无效，请选择清晰的 JPG、PNG 或 PDF。") from exc


def describe(m):
    return dict(
        id=m.id,
        name=m.name,
        contact=m.contact,
        phone=m.phone,
        license_no=m.license_no,
        status=m.status,
        reason=m.reason,
        revision=m.revision,
        created_at=m.created_at,
        reviewed_at=m.reviewed_at,
    )


def apply(user, values, raw):
    if not personal(user):
        raise PermissionDenied("请先注册个人游客账号。")
    mime, proof = validate_file(raw)
    with transaction() as db:
        u = actor(db, user)
        if not personal(u):
            raise PermissionDenied("请使用个人游客账号。")
        m = db.scalar(select(Merchant).where(Merchant.user_id == u.id).with_for_update())
        if m:
            if m.status != "rejected" or values.revision != m.revision:
                raise HTTPException(409, "已有申请或申请状态已变化，请刷新后查看。")
            m.revision += 1
        else:
            m = Merchant(user_id=u.id)
            db.add(m)
        m.name, m.contact, m.phone, m.license_no = (
            values.name,
            values.contact,
            values.phone,
            values.license_no.upper(),
        )
        m.license_type, m.qualification = mime, proof
        m.reason, m.status, m.created_at = "", "pending", now()
        m.reviewer_id = m.reviewed_at = None
        db.flush()
        log(db, u, m, "apply", revision=m.revision)
        return describe(m)


def review(user, mid, decision, reason, revision):
    if decision == "rejected" and not reason.strip():
        raise BusinessError("请填写未通过的原因及补充要求。")
    try:
        with transaction() as db:
            u = actor(db, user)
            reviewer(u)
            m = db.get(Merchant, mid, with_for_update=True)
            if m is None:
                raise HTTPException(404, "找不到申请。")
            if m.user_id == u.id:
                raise PermissionDenied("不能审核本人的申请。")
            if m.status != "pending" or revision != m.revision:
                raise HTTPException(409, "申请已更新，请刷新后核对。")
            m.status, m.reason, m.reviewer_id, m.reviewed_at = decision, reason.strip(), u.id, now()
            m.approved_license = m.license_no if decision == "approved" else None
            m.revision += 1
            log(db, u, m, "review", decision=decision, revision=m.revision)
            return describe(m)
    except IntegrityError as exc:
        raise HTTPException(409, "营业资质编号已被其他商家使用，请核实。") from exc


def orders(db, user, order_no, status, page, size):
    m = authorize(db, user)
    stmt = (
        select(TravelOrder, Hotel, Room, OrderNames)
        .join(MerchantHotel, MerchantHotel.hotel_id == TravelOrder.hotel_id)
        .join(Hotel, Hotel.id == TravelOrder.hotel_id)
        .join(Room, Room.id == TravelOrder.room_id)
        .outerjoin(OrderNames, OrderNames.order_id == TravelOrder.id)
        .where(MerchantHotel.merchant_id == m.id)
    )
    if order_no:
        stmt = stmt.where(TravelOrder.order_no.contains(order_no.strip(), autoescape=True))
    if status:
        stmt = stmt.where(TravelOrder.id.in_(select(OrderRefund.order_id).where(OrderRefund.status == status)))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    group = db.execute(stmt.order_by(TravelOrder.id.desc()).limit(size).offset((page - 1) * size)).all()
    by_order = {}
    if group:
        for refund in db.scalars(
            select(OrderRefund)
            .where(OrderRefund.order_id.in_([row[0].id for row in group]))
            .order_by(OrderRefund.id.desc())
        ):
            by_order.setdefault(refund.order_id, []).append(refund)
    items = []
    for order, hotel, room, names in group:
        records = by_order.get(order.id, [])
        item = service.order_row(order, hotel, room, records[0] if records else None, names)
        item["self_booked"] = order.app_user_id == user.app_user_id
        item["refunds"] = [
            dict(
                id=r.id,
                refund_no=r.refund_no,
                amount=float(r.amount),
                origin=r.origin,
                status=r.status,
                status_label=service.REFUND_LABELS.get(r.status, r.status),
                reason=redact(r.reason),
                applied_at=r.applied_at,
            )
            for r in records
        ]
        items.append(item)
    return {"items": items, "total": total}


def stats(db, user, start: date, end: date):
    if start > end or (end - start).days > 365 or end == date.max:
        raise BusinessError("请选择不超过 366 天的完整日期范围。")
    merchant = authorize(db, user)
    stop = end + timedelta(days=1)
    hotels = {
        h.id: dict(id=h.id, name=h.name, city=h.city, orders=0, revenue=0, refunds=0, refunded=0)
        for h in db.scalars(select(Hotel).join(MerchantHotel).where(MerchantHotel.merchant_id == merchant.id))
    }
    for hotel, count, paid in db.execute(
        select(TravelOrder.hotel_id, func.count(), func.sum(TravelOrder.amount))
        .where(TravelOrder.hotel_id.in_(hotels), TravelOrder.paid_at >= start, TravelOrder.paid_at < stop)
        .group_by(TravelOrder.hotel_id)
    ):
        hotels[hotel].update(orders=count, revenue=float(paid))
    for hotel, count, refund in db.execute(
        select(TravelOrder.hotel_id, func.count(), func.sum(OrderRefund.amount))
        .join(OrderRefund)
        .where(
            TravelOrder.hotel_id.in_(hotels),
            OrderRefund.status == "refunded",
            OrderRefund.processed_at >= start,
            OrderRefund.processed_at < stop,
        )
        .group_by(TravelOrder.hotel_id)
    ):
        hotels[hotel].update(refunds=count, refunded=float(refund))
    totals = {
        k: round(sum(h[k] for h in hotels.values()), 2) for k in ("orders", "revenue", "refunds", "refunded")
    }
    return dict(**totals, net=round(totals["revenue"] - totals["refunded"], 2), items=list(hotels.values()))
