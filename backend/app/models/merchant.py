"""商家不继承平台角色。资质按权限单独读取，不挂载静态路径。"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, LargeBinary, Numeric, String
from sqlalchemy.dialects.mysql import MEDIUMBLOB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class Merchant(TimestampMixin, Base):
    __tablename__ = "merchant"
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id"), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    contact: Mapped[str] = mapped_column(String(50))
    phone: Mapped[str] = mapped_column(String(24))
    license_no: Mapped[str] = mapped_column(String(40))
    license_type: Mapped[str] = mapped_column(String(32))
    qualification: Mapped[bytes] = mapped_column(
        LargeBinary().with_variant(MEDIUMBLOB(), "mysql"), deferred=True
    )
    status: Mapped[str] = mapped_column(String(16), default="pending")
    revision: Mapped[int] = mapped_column(default=1)
    reason: Mapped[str] = mapped_column(String(300), default="")
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime)
    reviewer_id: Mapped[int | None] = mapped_column(ForeignKey("user.id"))
    approved_license: Mapped[str | None] = mapped_column(String(40), unique=True)


class MerchantHotel(Base):
    __tablename__ = "merchant_hotel"
    hotel_id: Mapped[int] = mapped_column(ForeignKey("hotel.id"), primary_key=True)
    merchant_id: Mapped[int] = mapped_column(ForeignKey("merchant.id"), index=True)


class MerchantSettlement(TimestampMixin, Base):
    __tablename__ = "merchant_settlement"
    merchant_id: Mapped[int] = mapped_column(ForeignKey("merchant.id"), index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    status: Mapped[str] = mapped_column(String(16), default="pending")
    reference: Mapped[str | None] = mapped_column(String(80), unique=True)
    recorded_at: Mapped[datetime | None] = mapped_column(DateTime)
    recorded_by: Mapped[int | None] = mapped_column(ForeignKey("user.id"))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime)


class MerchantEntry(Base):
    """交易标识固定为支付或退款类别加原表主键，禁止跨账单重复纳入。"""

    __tablename__ = "merchant_entry"
    event: Mapped[str] = mapped_column(String(40), primary_key=True)
    settlement_id: Mapped[int] = mapped_column(ForeignKey("merchant_settlement.id"), index=True)
    order_no: Mapped[str] = mapped_column(String(64))
    refund_no: Mapped[str] = mapped_column(String(64), default="")
    hotel_id: Mapped[int] = mapped_column(ForeignKey("hotel.id"))
    booked_at: Mapped[datetime] = mapped_column(DateTime)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
