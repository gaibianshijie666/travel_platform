"""房型按晚销售，订单保存成交时的适用条款，到账与申请分离。"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, ForeignKey, Index, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class Hotel(TimestampMixin, Base):
    __tablename__ = "hotel"
    name: Mapped[str] = mapped_column(String(128))
    city: Mapped[str] = mapped_column(String(32), index=True)
    address: Mapped[str] = mapped_column(String(256))
    star_level: Mapped[int]
    score: Mapped[float]
    tags: Mapped[str] = mapped_column(String(256))


class Room(TimestampMixin, Base):
    __tablename__ = "room"
    __table_args__ = (UniqueConstraint("hotel_id", "kind"),)
    hotel_id: Mapped[int] = mapped_column(ForeignKey("hotel.id"))
    kind: Mapped[str] = mapped_column(String(24))
    name: Mapped[str] = mapped_column(String(64))
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    stock: Mapped[int] = mapped_column(default=3)

    @property
    def policy_kind(self) -> str:
        # 旧库有 (hotel_id, kind) 唯一约束。新增同类房型的后缀只在存储层使用。
        return self.kind.partition("-")[0]


class AppUser(TimestampMixin, Base):
    __tablename__ = "app_user"
    nickname: Mapped[str] = mapped_column(String(64))
    phone: Mapped[str] = mapped_column(String(20))


class TravelOrder(TimestampMixin, Base):
    __tablename__ = "travel_order"
    __table_args__ = (
        Index("idx_order_city_time", "city", "created_at"),
        Index("idx_order_user", "app_user_id", "created_at"),
        Index("idx_room_inventory", "room_id", "depart_date", "status"),
    )
    order_no: Mapped[str] = mapped_column(String(32), unique=True)
    app_user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    hotel_id: Mapped[int] = mapped_column(ForeignKey("hotel.id"))
    room_id: Mapped[int] = mapped_column(ForeignKey("room.id"))
    policy_id: Mapped[int] = mapped_column(ForeignKey("document.id"))
    city: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(24), index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    depart_date: Mapped[date] = mapped_column(Date)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime)
    revision: Mapped[int] = mapped_column(default=1)


class OrderRefund(TimestampMixin, Base):
    __tablename__ = "order_refund"
    __table_args__ = (Index("idx_refund_order", "order_id", "status"),)
    order_id: Mapped[int] = mapped_column(ForeignKey("travel_order.id"))
    refund_no: Mapped[str] = mapped_column(String(32), unique=True)
    origin: Mapped[str] = mapped_column(String(24), default="apply_refund")
    reason: Mapped[str] = mapped_column(String(256), default="")
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    status: Mapped[str] = mapped_column(String(16), default="applied")
    applied_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    processing_at: Mapped[datetime | None] = mapped_column(DateTime)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
