"""新表与旧演示库兼容。没有配置记录的酒店和房型按在售处理。"""

from datetime import date
from decimal import Decimal

from sqlalchemy import ForeignKey, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class HotelSale(Base):
    __tablename__ = "hotel_sale"
    hotel_id: Mapped[int] = mapped_column(ForeignKey("hotel.id"), primary_key=True)
    active: Mapped[bool] = mapped_column(default=True)
    revision: Mapped[int] = mapped_column(default=1)


class RoomSale(Base):
    __tablename__ = "room_sale"
    room_id: Mapped[int] = mapped_column(ForeignKey("room.id"), primary_key=True)
    active: Mapped[bool] = mapped_column(default=True)
    revision: Mapped[int] = mapped_column(default=1)


class RoomNight(Base):
    __tablename__ = "room_night"
    room_id: Mapped[int] = mapped_column(ForeignKey("room.id"), primary_key=True)
    day: Mapped[date] = mapped_column(primary_key=True, index=True)
    price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    stock: Mapped[int | None]


class OrderNames(Base):
    """新订单成交时记录，存量订单在相关酒店或房型首次改名前补记。"""

    __tablename__ = "order_names"
    order_id: Mapped[int] = mapped_column(ForeignKey("travel_order.id"), primary_key=True)
    hotel_name: Mapped[str] = mapped_column(String(128))
    room_name: Mapped[str] = mapped_column(String(64))
