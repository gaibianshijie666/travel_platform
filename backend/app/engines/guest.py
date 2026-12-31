"""领券和订单优惠生命周期。报价不占券，支付时与订单共用调用者的事务。"""

from decimal import Decimal

from sqlalchemy import select

from app.core.common import BusinessError, money, now, today
from app.models import AuditLog, Hotel, TravelOrder, User
from app.models.guest import ClaimedCoupon, Coupon


def _owned(db, uid, coupon_id, *, lock=True):
    stmt = select(ClaimedCoupon).where(ClaimedCoupon.user_id == uid, ClaimedCoupon.id == coupon_id)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    claim = db.scalar(stmt)
    if not claim:
        raise BusinessError("未找到可使用的优惠券。")
    return claim


def _usable(db, claim):
    if claim.status != "available":
        raise BusinessError("优惠券正在使用或已核销，请重新选择。")
    campaign = db.get(Coupon, claim.coupon_id)
    # 停发只限制新领取，已领取的券仍按原期限履约。
    if not campaign or not campaign.start <= today() <= campaign.end:
        raise BusinessError("优惠券不在有效期内。")
    return campaign


def quote_coupon(db, uid: int, coupon_id: int | None, hotel: Hotel, amount: Decimal, *, lock=False):
    amount = money(amount)
    if coupon_id is None:
        return dict(coupon_id=None, coupon_name="", discount=Decimal("0.00"), payable=amount)
    claim = _owned(db, uid, coupon_id, lock=lock)
    campaign = _usable(db, claim)
    if (campaign.hotel_id and campaign.hotel_id != hotel.id) or campaign.city != hotel.city:
        raise BusinessError("优惠券不适用于这家酒店。")
    if amount < campaign.threshold or amount <= campaign.discount:
        raise BusinessError("当前房价未满足优惠券使用条件。")
    return dict(
        coupon_id=claim.id,
        coupon_name=campaign.name,
        discount=campaign.discount,
        payable=amount - campaign.discount,
    )


def reserve_coupon(db, uid, coupon_id, action_id):
    if coupon_id is None:
        return
    claim = _owned(db, uid, coupon_id)
    if claim.action_id == action_id and claim.status == "reserved":
        return
    _usable(db, claim)
    claim.action_id = action_id
    claim.status = "reserved"
    db.flush()


def unreserve_coupon(db, action_id):
    if action_id is None:
        return
    claim = db.scalar(select(ClaimedCoupon).where(ClaimedCoupon.action_id == action_id).with_for_update())
    if claim and claim.status == "reserved":
        claim.action_id = None
        claim.status = "available"
        db.flush()


def hold_coupon(db, uid, coupon_id, order_id, discount):
    if coupon_id is None:
        return
    claim = _owned(db, uid, coupon_id)
    if claim.order_id == order_id and claim.status in ("held", "redeemed"):
        return
    order = db.get(TravelOrder, order_id)
    campaign = db.get(Coupon, claim.coupon_id)
    buyer = db.get(User, uid)
    if not order or not buyer or order.app_user_id != buyer.app_user_id:
        raise BusinessError("订单与领券人不匹配。")
    if claim.status != "available" or not campaign or money(discount) != campaign.discount:
        raise BusinessError("券状态或优惠金额已变化，请重新核对。")
    if (
        campaign.city != order.city
        or campaign.hotel_id not in (None, order.hotel_id)
        or order.amount + campaign.discount < campaign.threshold
    ):
        raise BusinessError("订单与优惠券使用条件不匹配。")
    claim.status = "held"
    claim.order_id = order_id
    claim.discount = campaign.discount
    db.flush()


def _held(db, order_id):
    return db.scalar(
        select(ClaimedCoupon)
        .where(ClaimedCoupon.order_id == order_id, ClaimedCoupon.status == "held")
        .with_for_update()
    )


def redeem_coupon(db, order_id):
    if order_id is None:
        return
    claim = _held(db, order_id)
    if claim:
        claim.status = "redeemed"
        claim.redeemed_at = now()
        db.add(
            AuditLog(
                user_id=claim.user_id,
                action="coupon.redeem",
                order_no=db.get(TravelOrder, order_id).order_no,
                detail={"coupon_id": claim.coupon_id, "claim_id": claim.id, "discount": str(claim.discount)},
            )
        )
        db.flush()


def release_coupon(db, order_id):
    if order_id is None:
        return
    claim = _held(db, order_id)
    if claim:
        claim.status = "available"
        claim.order_id = None
        claim.discount = None
        db.flush()
