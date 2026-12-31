"""授权变更会吊销旧令牌、隔离旧会话，并使该账号的待确认卡片失效。"""

from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.auth import profile
from app.api.deps import require_permission
from app.core.common import BusinessError
from app.core.db import get_db, transaction
from app.core.permissions import check_permission, current
from app.engines.biz.engine import close_card
from app.models import AuditLog, Hotel, PendingAction, Role, User

router = APIRouter(prefix="/admin", tags=["权限与审计"])


@router.get("/users")
def users(_: User = Depends(require_permission("users:manage")), db: Session = Depends(get_db)) -> dict:
    return {
        "items": [
            {**profile(u), "is_active": u.is_active, "bound": bool(u.app_user_id)}
            for u in db.scalars(select(User).order_by(User.id))
        ],
        "roles": [
            {"name": r.name, "code": r.code, "permissions": r.permissions}
            for r in db.scalars(select(Role).order_by(Role.id))
        ],
    }


class Grant(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: str
    is_active: bool
    scope_city: str = Field(default="", max_length=32)


@router.put("/users/{uid}")
def grant(uid: int, body: Grant, actor: User = Depends(require_permission("users:manage"))) -> dict:
    if actor.id == uid:
        raise BusinessError("不能变更自己的管理权限。")
    with transaction() as db:
        check_permission(current(db, actor.id, lock=True), "users:manage")
        subject = db.scalar(select(User).where(User.id == uid).with_for_update())
        if not subject:
            raise HTTPException(404, "账号不存在。")
        role = db.scalar(select(Role).where(Role.code == body.role).with_for_update())
        if not role or (body.role == "traveler") != bool(subject.app_user_id):
            raise BusinessError("游客和工作人员账号请分开使用。")
        if body.scope_city and (
            body.role in {"traveler", "admin"}
            or not db.scalar(select(Hotel.id).where(Hotel.city == body.scope_city).limit(1))
        ):
            raise BusinessError("运营城市无效。")
        before = [subject.role.code, subject.scope_city, subject.is_active]
        after = [role.code, body.scope_city, body.is_active]
        if before != after:
            subject.role, subject.scope_city, subject.is_active = role, body.scope_city, body.is_active
            subject.auth_version += 1
            for action in db.scalars(
                select(PendingAction)
                .where(PendingAction.user_id == uid, PendingAction.status == "created")
                .with_for_update()
            ):
                close_card(db, action, "invalidated", "账号权限发生变化，需重新发起。")
            db.add(
                AuditLog(
                    user_id=actor.id,
                    action="user.grant",
                    detail={"subject": subject.username, "before": before, "after": after},
                )
            )
        return profile(subject)


@router.get("/audit")
def audit(
    order_no: str = "",
    date_from: date | None = None,
    date_to: date | None = None,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    _: User = Depends(require_permission("audit:read")),
    db: Session = Depends(get_db),
) -> dict:
    if date_from and date_to and date_from > date_to:
        raise BusinessError("开始日期不能晚于结束日期。")
    stmt = select(AuditLog, User.username).join(User, User.id == AuditLog.user_id)
    if order_no:
        stmt = stmt.where(AuditLog.order_no == order_no.strip().upper())
    if date_from:
        stmt = stmt.where(AuditLog.created_at >= date_from)
    if date_to:
        stmt = stmt.where(AuditLog.created_at < date_to + timedelta(days=1))
    count = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.execute(stmt.order_by(AuditLog.id.desc()).offset((page - 1) * size).limit(size))
    return {
        "total": count,
        "items": [
            {
                "id": row.id,
                "username": name,
                "order_no": row.order_no,
                "session_id": row.session_id,
                "action_id": row.action_id,
                "action": row.action,
                "result": row.result,
                "detail": row.detail,
                "created_at": row.created_at,
            }
            for row, name in rows
        ],
    }
