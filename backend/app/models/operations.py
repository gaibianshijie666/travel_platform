"""运营配置、手机号验证和渠道交易。仅保存交易标识及状态，不保存密钥或验证码原文。"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import JSON, ForeignKey, Index, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.common import now
from app.models.base import Base, TimestampMixin


class AppSettings(TimestampMixin, Base):
    __tablename__ = "app_settings"
    revision: Mapped[int] = mapped_column(default=1)
    options: Mapped[dict] = mapped_column(JSON, default=dict)


class PhoneBinding(TimestampMixin, Base):
    __tablename__ = "phone_binding"
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id"), unique=True)
    phone: Mapped[str] = mapped_column(String(20), unique=True)


class SmsChallenge(TimestampMixin, Base):
    __tablename__ = "sms_challenge"
    target: Mapped[str] = mapped_column(String(64), unique=True)
    purpose: Mapped[str] = mapped_column(String(10))
    subject: Mapped[int]
    digest: Mapped[str] = mapped_column(String(64))
    expires: Mapped[datetime]
    attempts: Mapped[int] = mapped_column(default=0)
    used: Mapped[bool] = mapped_column(default=False)
    sent_at: Mapped[datetime] = mapped_column(default=now)
    sent_count: Mapped[int] = mapped_column(default=1)


OPEN_FLOWS = ("creating", "pending", "unknown")


class MoneyFlow(TimestampMixin, Base):
    __tablename__ = "money_flow"
    __table_args__ = (Index("idx_flow_stock", "room_id", "day", "state"),)
    ref: Mapped[str] = mapped_column(String(32), unique=True)
    channel: Mapped[str] = mapped_column(String(12))
    kind: Mapped[str] = mapped_column(String(12))
    state: Mapped[str] = mapped_column(String(16), default="creating")
    action_id: Mapped[int] = mapped_column(ForeignKey("pending_action.id"), unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id"), index=True)
    room_id: Mapped[int | None] = mapped_column(ForeignKey("room.id"))
    day: Mapped[date | None]
    order_id: Mapped[int | None] = mapped_column(ForeignKey("travel_order.id"), index=True)
    refund_id: Mapped[int | None] = mapped_column(ForeignKey("order_refund.id"), unique=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    provider_id: Mapped[str] = mapped_column(String(128), default="")
    qr: Mapped[str] = mapped_column(String(2048), default="")
    updated_at: Mapped[datetime] = mapped_column(default=now, onupdate=now)
