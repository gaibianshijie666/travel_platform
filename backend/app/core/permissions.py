"""不可从客户端传入范围。所有入口都按当前账号拼接订单条件。"""

from sqlalchemy import false, select, true
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.models import TravelOrder, User

ROLES = {
    "traveler": ("游客", ["orders:own", "actions:confirm", "hotels:book"]),
    "operator": (
        "运营人员",
        ["orders:manage", "inventory:manage", "actions:confirm", "refunds:process", "reports:read"],
    ),
    "admin": (
        "管理员",
        [
            "orders:manage",
            "inventory:manage",
            "actions:confirm",
            "refunds:process",
            "reports:read",
            "documents:write",
            "audit:read",
            "users:manage",
            "merchants:review",
            "system:manage",
        ],
    ),
}


class PermissionDenied(Exception):
    pass


def check_permission(user: User | None, permission: str) -> None:
    if not user or not user.is_active or permission not in user.permissions:
        raise PermissionDenied("当前账号无权执行此操作。")


def current(db: Session, uid: int, *, lock: bool = False) -> User:
    stmt = select(User).where(User.id == uid)
    if lock:
        stmt = stmt.with_for_update(of=User)
    user = db.scalar(stmt)
    if not user or not user.is_active:
        raise PermissionDenied("账号不可用，请重新登录。")
    return user


def order_scope(user: User) -> ColumnElement[bool]:
    if "orders:manage" in user.permissions:
        return TravelOrder.city == user.scope_city if user.scope_city else true()
    if "orders:own" in user.permissions and user.app_user_id:
        return TravelOrder.app_user_id == user.app_user_id
    return false()
