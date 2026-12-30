from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Integer
from sqlalchemy.orm import Mapped, mapped_column

from app.core.common import now
from app.core.db import Base

BigIntPK = BigInteger().with_variant(Integer, "sqlite")


class IdMixin:
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)


class TimestampMixin(IdMixin):
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


__all__ = ["Base", "IdMixin", "TimestampMixin"]
