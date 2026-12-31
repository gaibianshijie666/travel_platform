"""个人资料、审核图片与优惠券按平台账号隔离，订单按旅客绑定核验。"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, ForeignKey, Index, LargeBinary, Numeric, String, UniqueConstraint
from sqlalchemy.dialects.mysql import MEDIUMBLOB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class GuestProfile(TimestampMixin, Base):
    __tablename__ = "guest_profile"
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id"), unique=True)
    home_city: Mapped[str] = mapped_column(String(32), default="")
    bio: Mapped[str] = mapped_column(String(160), default="")
    avatar: Mapped[bytes | None] = mapped_column(
        LargeBinary().with_variant(MEDIUMBLOB(), "mysql"), deferred=True
    )
    avatar_version: Mapped[int] = mapped_column(default=0)


class HotelReview(TimestampMixin, Base):
    __tablename__ = "hotel_review"
    __table_args__ = (Index("idx_hotel_review_public", "hotel_id", "status", "created_at"),)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id"), index=True)
    hotel_id: Mapped[int] = mapped_column(ForeignKey("hotel.id"))
    order_id: Mapped[int] = mapped_column(ForeignKey("travel_order.id"), unique=True)
    rating: Mapped[int]
    content: Mapped[str] = mapped_column(String(600))
    status: Mapped[str] = mapped_column(String(20), default="pending")
    reason: Mapped[str] = mapped_column(String(200), default="")
    reply: Mapped[str] = mapped_column(String(400), default="")
    revision: Mapped[int] = mapped_column(default=1)


class GuestImage(TimestampMixin, Base):
    __tablename__ = "guest_image"
    review_id: Mapped[int] = mapped_column(ForeignKey("hotel_review.id"), index=True)
    content: Mapped[bytes] = mapped_column(LargeBinary().with_variant(MEDIUMBLOB(), "mysql"), deferred=True)


class Coupon(TimestampMixin, Base):
    __tablename__ = "coupon"
    creator_id: Mapped[int] = mapped_column(ForeignKey("user.id"))
    name: Mapped[str] = mapped_column(String(64))
    city: Mapped[str] = mapped_column(String(32), index=True)
    hotel_id: Mapped[int | None] = mapped_column(ForeignKey("hotel.id"))
    threshold: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    discount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    quantity: Mapped[int]
    issued: Mapped[int] = mapped_column(default=0)
    start: Mapped[date] = mapped_column(Date)
    end: Mapped[date] = mapped_column(Date)
    active: Mapped[bool] = mapped_column(default=True)


class ClaimedCoupon(TimestampMixin, Base):
    __tablename__ = "claimed_coupon"
    __table_args__ = (UniqueConstraint("user_id", "coupon_id"),)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id"))
    coupon_id: Mapped[int] = mapped_column(ForeignKey("coupon.id"), index=True)
    status: Mapped[str] = mapped_column(String(16), default="available")
    action_id: Mapped[int | None] = mapped_column(ForeignKey("pending_action.id"), unique=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("travel_order.id"), unique=True)
    discount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    redeemed_at: Mapped[datetime | None] = mapped_column(DateTime)
