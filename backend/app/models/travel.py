"""账户级主动保存的结构化偏好与行程快照。"""

from sqlalchemy import JSON, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class TravelPreference(TimestampMixin, Base):
    __tablename__ = "travel_preference"
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id"), unique=True)
    values_json: Mapped[dict] = mapped_column(JSON)


class SavedTrip(TimestampMixin, Base):
    __tablename__ = "saved_trip"
    __table_args__ = (UniqueConstraint("user_id", "fingerprint"),)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id"))
    fingerprint: Mapped[str] = mapped_column(String(64))
    snapshot: Mapped[dict] = mapped_column(JSON)
