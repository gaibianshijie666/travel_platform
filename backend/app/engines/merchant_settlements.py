"""逐笔核账，平台线下凭据登记与商家确认分开，不触发资金划拨。"""

import hashlib
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.common import BusinessError, now
from app.core.db import transaction
from app.core.permissions import PermissionDenied
from app.engines.merchants import actor, authorize, log, reviewer
from app.models import OrderRefund, TravelOrder
from app.models.merchant import Merchant, MerchantEntry, MerchantHotel, MerchantSettlement


def outstanding(db, merchant):
    hotels = select(MerchantHotel.hotel_id).where(MerchantHotel.merchant_id == merchant.id)
    claimed = set(db.scalars(select(MerchantEntry.event).where(MerchantEntry.hotel_id.in_(hotels))))
    result = []
    for o in db.scalars(
        select(TravelOrder).where(TravelOrder.hotel_id.in_(hotels), TravelOrder.paid_at.is_not(None))
    ):
        event = f"paid:{o.id}"
        if event not in claimed:
            result.append(
                dict(
                    event=event,
                    order_no=o.order_no,
                    refund_no="",
                    hotel_id=o.hotel_id,
                    booked_at=o.paid_at,
                    amount=o.amount,
                )
            )
    for o, r in db.execute(
        select(TravelOrder, OrderRefund)
        .join(OrderRefund)
        .where(
            TravelOrder.hotel_id.in_(hotels),
            TravelOrder.paid_at.is_not(None),
            OrderRefund.status == "refunded",
            OrderRefund.processed_at.is_not(None),
        )
    ):
        event = f"refund:{r.id}"
        if event not in claimed:
            result.append(
                dict(
                    event=event,
                    order_no=o.order_no,
                    refund_no=r.refund_no,
                    hotel_id=o.hotel_id,
                    booked_at=r.processed_at,
                    amount=-r.amount,
                )
            )
    result.sort(key=lambda item: (item["booked_at"], item["event"]))
    signature = hashlib.sha256(
        "|".join(f"{row['event']}:{row['amount']}" for row in result).encode()
    ).hexdigest()
    return {"items": result, "amount": sum((r["amount"] for r in result), Decimal(0)), "signature": signature}


def history(db, user, admin=False):
    stmt = select(MerchantSettlement, Merchant.name).join(
        Merchant, Merchant.id == MerchantSettlement.merchant_id
    )
    pending = None
    if admin:
        reviewer(user)
    else:
        merchant = authorize(db, user)
        stmt = stmt.where(Merchant.id == merchant.id)
        pending = outstanding(db, merchant)
    bills = {}
    for batch, name in db.execute(stmt.order_by(MerchantSettlement.id.desc())):
        bills[batch.id] = dict(
            id=batch.id,
            name=name,
            amount=batch.amount,
            status=batch.status,
            reference=batch.reference,
            created_at=batch.created_at,
            recorded_at=batch.recorded_at,
            confirmed_at=batch.confirmed_at,
            items=[],
        )
    if bills:
        for line in db.scalars(
            select(MerchantEntry)
            .where(MerchantEntry.settlement_id.in_(bills))
            .order_by(MerchantEntry.booked_at)
        ):
            bills[line.settlement_id]["items"].append(
                dict(
                    event=line.event,
                    order_no=line.order_no,
                    refund_no=line.refund_no,
                    booked_at=line.booked_at,
                    amount=line.amount,
                    hotel_id=line.hotel_id,
                )
            )
    return {"outstanding": pending, "items": list(bills.values())}


def submit(user, signature):
    with transaction() as db:
        u = actor(db, user)
        merchant = authorize(db, u, lock=True)
        pending = outstanding(db, merchant)
        if not pending["items"] or signature != pending["signature"]:
            raise HTTPException(409, "未结流水已更新，请刷新后重新核对。")
        batch = MerchantSettlement(merchant_id=merchant.id, amount=pending["amount"])
        db.add(batch)
        db.flush()
        db.add_all(MerchantEntry(settlement_id=batch.id, **row) for row in pending["items"])
        log(
            db,
            u,
            merchant,
            "statement",
            settlement_id=batch.id,
            amount=str(batch.amount),
            count=len(pending["items"]),
        )
        return {"id": batch.id, "status": batch.status}


def advance(user, bid, reference=None):
    try:
        with transaction() as db:
            u = actor(db, user)
            if reference is not None:
                reviewer(u)
                if not reference.strip():
                    raise BusinessError("请填写线下结算凭据编号。")
                merchant = None
            else:
                merchant = authorize(db, u, lock=True)
            batch = db.get(MerchantSettlement, bid, with_for_update=True)
            if not batch or (merchant and merchant.id != batch.merchant_id):
                raise PermissionDenied("找不到可操作的对账单。")
            if batch.status != ("recorded" if merchant else "pending"):
                raise HTTPException(409, "对账单状态已变化，请刷新。")
            if merchant:
                batch.status = "settled"
                batch.confirmed_at = now()
            else:
                merchant = db.get(Merchant, batch.merchant_id)
                batch.status = "recorded"
                batch.recorded_at = now()
                batch.recorded_by = u.id
                batch.reference = reference.strip()
            log(db, u, merchant, "settlement." + batch.status, settlement_id=bid, amount=str(batch.amount))
            return {"id": batch.id, "status": batch.status}
    except IntegrityError as exc:
        raise HTTPException(409, "凭据编号已登记，请核对。") from exc
