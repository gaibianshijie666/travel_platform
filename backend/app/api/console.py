"""角色、运行参数及进程监测。第三方密钥只通过服务器环境注入。"""

import math
from collections import deque
from threading import Lock
from time import perf_counter
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import require_permission
from app.config import settings
from app.core.common import BusinessError
from app.core.db import SessionLocal, get_db, transaction
from app.core.permissions import ROLES, check_permission, current
from app.engines.biz.engine import close_card
from app.models import AppSettings, AuditLog, ChatTurn, KnowledgeIndex, PendingAction, Role, User

router = APIRouter(prefix="/console", tags=["管理控制台"])
admin = Depends(require_permission("system:manage"))
PERMISSIONS = {
    "reports:read": "经营看板及导出",
    "orders:manage": "订单与评价管理",
    "refunds:process": "处理退款",
    "inventory:manage": "酒店、房价与库存",
    "actions:confirm": "确认办理",
}
_started = perf_counter()
_lock = Lock()
_events = deque(maxlen=500)
_total = 0
_errors = 0


class Metrics:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            return await self.app(scope, receive, send)
        start = perf_counter()
        status = 500

        async def wrap(event):
            nonlocal status
            if event["type"] == "http.response.start":
                status = event["status"]
            await send(event)

        try:
            await self.app(scope, receive, wrap)
        finally:
            global _total, _errors
            with _lock:
                _total += 1
                _errors += int(status >= 500)
                _events.append((round((perf_counter() - start) * 1000, 1), status))


@router.get("/health")
def monitor(_: User = admin, db: Session = Depends(get_db)):
    with _lock:
        events = list(_events)
        total, errors = _total, _errors
    durations = sorted(t for t, _ in events)
    idx = db.get(KnowledgeIndex, 1)
    return dict(
        uptime=int(perf_counter() - _started),
        requests=total,
        errors=errors,
        sample=len(events),
        p95=durations[math.ceil(len(events) * 0.95) - 1] if events else None,
        client_errors=sum(400 <= status < 500 for _, status in events),
        running=db.scalar(select(func.count()).select_from(ChatTurn).where(ChatTurn.status == "running")),
        database=db.get_bind().dialect.name,
        embedding=idx.embedding if idx else "暂无索引",
        configured=bool(settings.llm_api_key),
        payment=settings.payment_mode,
        sms=settings.sms_enabled,
        series=durations and [t for t, _ in events[-30:]],
    )


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    service_notice: str = Field(max_length=160)
    allow_registration: bool
    jwt_expire_minutes: int = Field(ge=15, le=4320)
    model_enabled: bool
    web_enabled: bool
    llm_model: Literal["deepseek-flash", "deepseek-v4-pro"]
    model_timeout: int = Field(ge=5, le=60)
    reranker_backend: Literal["off", "auto", "bge-base"]


class Change(Options):
    revision: int = Field(ge=0)


def apply(options):
    validated = Options.model_validate(options)
    for k, v in validated.model_dump().items():
        setattr(settings, k, v)


def load_options():
    with SessionLocal() as db:
        row = db.get(AppSettings, 1)
        if row:
            apply(row.options)


@router.get("/options")
def options(_: User = admin, db: Session = Depends(get_db)):
    row = db.get(AppSettings, 1)
    return {"revision": row.revision if row else 0, **{k: getattr(settings, k) for k in Options.model_fields}}


@router.put("/options")
def configure(body: Change, user: User = admin):
    values = body.model_dump(exclude={"revision"})
    with transaction() as db:
        check_permission(current(db, user.id, lock=True), "system:manage")
        row = db.get(AppSettings, 1, with_for_update=True)
        if (row.revision if row else 0) != body.revision:
            raise HTTPException(409, "设置已变更，请刷新后再操作。")
        if not row:
            row = AppSettings(id=1, revision=0)
            db.add(row)
        row.revision += 1
        row.options = values
        db.add(
            AuditLog(
                user_id=user.id,
                action="system.configure",
                detail={"revision": row.revision, "fields": list(values)},
            )
        )
    apply(values)
    return {"revision": row.revision, **values}


class RoleInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    code: str = Field(pattern=r"^[a-z][a-z0-9_]{2,31}$")
    name: str = Field(min_length=1, max_length=48)
    permissions: list[str] = Field(min_length=1, max_length=len(PERMISSIONS))


@router.get("/roles")
def roles(_: User = admin, db: Session = Depends(get_db)):
    rows = db.execute(
        select(Role, func.count(User.id))
        .outerjoin(User, User.role_id == Role.id)
        .group_by(Role.id)
        .order_by(Role.id)
    )
    return {
        "permissions": PERMISSIONS,
        "items": [
            dict(code=r.code, name=r.name, permissions=r.permissions, builtin=r.code in ROLES, users=n)
            for r, n in rows
        ],
    }


def save_role(user, code, body):
    if code in ROLES or (body and (body.code in ROLES or (code and code != body.code))):
        raise BusinessError("内置角色和角色编码不可修改。")
    if body:
        rights = set(body.permissions)
        if rights - set(PERMISSIONS) or (
            "refunds:process" in rights and not {"orders:manage", "actions:confirm"} <= rights
        ):
            raise BusinessError("请核对权限，退款处理需要订单管理与确认办理。")
    try:
        with transaction() as db:
            check_permission(current(db, user.id, lock=True), "system:manage")
            role = db.scalar(select(Role).where(Role.code == (code or body.code)).with_for_update())
            if not code and role:
                raise HTTPException(409, "角色编码已存在。")
            if code and not role:
                raise HTTPException(404, "角色不存在。")
            subjects = (
                list(db.scalars(select(User).where(User.role_id == role.id).with_for_update())) if role else []
            )
            before = role.permissions if role else []
            if not body:
                if subjects:
                    raise BusinessError("角色仍有绑定账号，请先变更账号授权。")
                db.delete(role)
            else:
                if not role:
                    role = Role(code=body.code)
                    db.add(role)
                role.name = body.name
                role.permissions = sorted(rights)
                if set(before) != rights:
                    for subject in subjects:
                        subject.auth_version += 1
                        for card in db.scalars(
                            select(PendingAction)
                            .where(PendingAction.user_id == subject.id, PendingAction.status == "created")
                            .with_for_update()
                        ):
                            close_card(db, card, "invalidated", "角色权限变化，请重新办理。")
            db.add(
                AuditLog(
                    user_id=user.id,
                    action="role.save" if body else "role.delete",
                    detail={"code": role.code, "before": before, "after": role.permissions if body else []},
                )
            )
    except IntegrityError as exc:
        raise HTTPException(409, "角色已被使用或编码冲突。") from exc
    return {"ok": True}


@router.post("/roles")
def create_role(body: RoleInput, user: User = admin):
    return save_role(user, None, body)


@router.put("/roles/{code}")
def edit_role(code: str, body: RoleInput, user: User = admin):
    return save_role(user, code, body)


@router.delete("/roles/{code}")
def delete_role(code: str, user: User = admin):
    return save_role(user, code, None)
