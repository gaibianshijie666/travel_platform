from collections.abc import Callable

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import settings
from app.core.db import SessionLocal
from app.core.permissions import check_permission
from app.core.security import decode_token
from app.models import User

bearer = HTTPBearer(auto_error=False)


def get_current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> User:
    if not credentials:
        raise HTTPException(401, "请先登录。")
    try:
        payload = decode_token(credentials.credentials)
    except ValueError as exc:
        raise HTTPException(401, "登录已过期，请重新登录。") from exc
    with SessionLocal() as db:
        user = db.get(User, payload["user_id"])
        if not user or not user.is_active or user.auth_version != payload["version"]:
            raise HTTPException(401, "账号权限已变化，请重新登录。")
        if settings.payment_mode == "live":
            from app.api.auth import SHARED

            if user.username.lower() in SHARED:
                raise HTTPException(401, "渠道支付环境不允许演示身份。")
        return user


def require_permission(permission: str) -> Callable[..., User]:
    def authorize(user: User = Depends(get_current_user)) -> User:
        check_permission(user, permission)
        return user

    return authorize
