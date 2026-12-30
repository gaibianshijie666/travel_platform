"""通用数据、可追溯的知识版本、会话与审计。"""

from datetime import date, datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.mysql import MEDIUMTEXT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.common import now
from app.models.base import Base, IdMixin, TimestampMixin


class Role(TimestampMixin, Base):
    __tablename__ = "role"
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(64))
    permissions: Mapped[list] = mapped_column(JSON)


class User(TimestampMixin, Base):
    __tablename__ = "user"
    username: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(64))
    password_hash: Mapped[str] = mapped_column(String(256))
    role_id: Mapped[int] = mapped_column(ForeignKey("role.id"))
    app_user_id: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"), unique=True)
    scope_city: Mapped[str] = mapped_column(String(32), default="")
    is_active: Mapped[bool] = mapped_column(default=True)
    auth_version: Mapped[int] = mapped_column(default=1)
    role: Mapped[Role] = relationship(lazy="joined", innerjoin=True)

    @property
    def permissions(self) -> list[str]:
        values = self.role.permissions if self.role and self.is_active else []
        if not isinstance(values, list) or not all(isinstance(item, str) for item in values):
            return []
        return values


class Document(TimestampMixin, Base):
    __tablename__ = "document"
    __table_args__ = (UniqueConstraint("series", "version"),)
    series: Mapped[str] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(default=1)
    name: Mapped[str] = mapped_column(String(160))
    body: Mapped[str] = mapped_column(Text().with_variant(MEDIUMTEXT(), "mysql"))
    source: Mapped[str] = mapped_column(String(255))
    file_hash: Mapped[str] = mapped_column(String(64))
    city: Mapped[str] = mapped_column(String(32), default="")
    hotel_id: Mapped[int | None] = mapped_column(ForeignKey("hotel.id"))
    room_kind: Mapped[str] = mapped_column(String(24), default="")
    policy_code: Mapped[str] = mapped_column(String(24), default="")
    valid_from: Mapped[date]
    valid_to: Mapped[date | None]
    chunk_count: Mapped[int] = mapped_column(default=0)


class KnowledgeIndex(TimestampMixin, Base):
    __tablename__ = "knowledge_index"
    generation: Mapped[str] = mapped_column(String(32), default="")
    embedding: Mapped[str] = mapped_column(String(128), default="")
    store: Mapped[str] = mapped_column(String(16), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Chunk(IdMixin, Base):
    __tablename__ = "chunk"
    __table_args__ = (UniqueConstraint("generation", "document_id", "chunk_index"),)
    generation: Mapped[str] = mapped_column(String(32))
    document_id: Mapped[int] = mapped_column(ForeignKey("document.id"))
    chunk_index: Mapped[int]
    heading_path: Mapped[str] = mapped_column(String(512))
    line: Mapped[int]
    content: Mapped[str] = mapped_column(Text)
    vector: Mapped[list | None] = mapped_column(JSON)


class Keyword(Base):
    __tablename__ = "keyword"
    term: Mapped[str] = mapped_column(String(48), primary_key=True)
    chunk_id: Mapped[int] = mapped_column(
        ForeignKey("chunk.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    weight: Mapped[int]


class ChatSession(TimestampMixin, Base):
    __tablename__ = "chat_session"
    __table_args__ = (Index("ix_chat_user_time", "user_id", "updated_at"),)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id"))
    auth_version: Mapped[int] = mapped_column(default=1)
    title: Mapped[str] = mapped_column(String(128))
    context: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    private_order: Mapped[bool] = mapped_column(default=False)


class ChatTurn(TimestampMixin, Base):
    __tablename__ = "chat_turn"
    __table_args__ = (UniqueConstraint("user_id", "request_id"), Index("ix_turn_session", "session_id", "id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id"))
    session_id: Mapped[int] = mapped_column(ForeignKey("chat_session.id"))
    request_id: Mapped[str] = mapped_column(String(64))
    message: Mapped[str] = mapped_column(Text)
    intent: Mapped[str] = mapped_column(String(24), default="")
    status: Mapped[str] = mapped_column(String(24), default="running")
    answer: Mapped[str] = mapped_column(Text, default="")
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    elapsed_ms: Mapped[int] = mapped_column(default=0)
    first_token_ms: Mapped[int | None]


class PendingAction(TimestampMixin, Base):
    __tablename__ = "pending_action"
    __table_args__ = (Index("idx_pending_user_status", "user_id", "status"),)
    session_id: Mapped[int] = mapped_column(ForeignKey("chat_session.id"))
    turn_id: Mapped[int | None] = mapped_column(ForeignKey("chat_turn.id"), unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id"))
    order_id: Mapped[int | None] = mapped_column(ForeignKey("travel_order.id"), index=True)
    action_type: Mapped[str] = mapped_column(String(32))
    params: Mapped[dict] = mapped_column(JSON)
    summary: Mapped[str] = mapped_column(String(512))
    status: Mapped[str] = mapped_column(String(32), default="created")
    result: Mapped[dict | None] = mapped_column(JSON)
    expires_at: Mapped[datetime]
    executed_at: Mapped[datetime | None]


class AuditLog(TimestampMixin, Base):
    __tablename__ = "audit_log"
    __table_args__ = (Index("idx_audit_order_time", "order_no", "created_at"),)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id"))
    session_id: Mapped[int | None] = mapped_column(ForeignKey("chat_session.id"))
    action_id: Mapped[int | None] = mapped_column(ForeignKey("pending_action.id"))
    order_no: Mapped[str] = mapped_column(String(32), default="")
    action: Mapped[str] = mapped_column(String(64))
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[str] = mapped_column(String(24), default="ok")
