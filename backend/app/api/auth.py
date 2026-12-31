from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.config import settings
from app.core.common import BusinessError, today
from app.core.db import get_db, transaction
from app.core.permissions import current
from app.core.security import create_token, hash_password, verify_password
from app.engines.biz.engine import close_card
from app.engines.gateways import channels
from app.engines.rag import rerank
from app.engines.rag.store import BGE_MODEL
from app.models import (
    AppUser,
    AuditLog,
    ChatSession,
    ChatTurn,
    GuestProfile,
    KnowledgeIndex,
    PendingAction,
    Role,
    User,
)

router = APIRouter(prefix="/auth", tags=["身份与环境"])
SHARED = {"traveler", "guest", "operator", "dali", "admin"}


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class Registration(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{3,31}$")
    name: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=8, max_length=128)


class PasswordChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


def registration_open() -> bool:
    return bool(settings.allow_registration and (settings.demo_enabled or settings.payment_mode == "live"))


def shared_account(user: User) -> bool:
    return bool(settings.demo_enabled and user.username in SHARED)


def password_digest(password: str) -> str:
    if len(password.strip()) < 8:
        raise BusinessError("密码去掉首尾空格后至少需要 8 个字符。")
    return hash_password(password)


def profile(user: User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "name": user.name,
        "role": user.role.code,
        "role_name": user.role.name,
        "scope_city": user.scope_city,
        "permissions": user.permissions,
        "can_change_password": not shared_account(user),
    }


@router.get("/mode")
def mode(db: Session = Depends(get_db)) -> dict:
    index = db.get(KnowledgeIndex, 1)
    labels = {BGE_MODEL: "BGE-M3 · 1024 维（本地）", "zh-features-v1": "字词特征向量 · 768 维"}
    embedding = labels.get(index.embedding, "未知编码器") if index and index.generation else "待建立索引"
    if (
        index
        and index.embedding == BGE_MODEL
        and not all((settings.bge_dir / name).is_file() for name in ("model_int8.onnx", "tokenizer.json"))
    ):
        embedding = "BGE-M3 权重缺失，使用关键词检索"
    return {
        "demo": settings.demo_enabled and settings.payment_mode != "live",
        "allow_registration": registration_open(),
        "model": ("DeepSeek V4.1 Flash" if settings.llm_model == "deepseek-flash" else "DeepSeek V4 Pro")
        if settings.model_available
        else "",
        "notice": settings.service_notice,
        "payment_mode": settings.payment_mode,
        "payment_channels": channels(),
        "alipay_sandbox": settings.alipay_sandbox,
        "sms_enabled": settings.sms_enabled,
        "web_enabled": settings.web_enabled,
        "model_id": settings.llm_model if settings.model_available else "",
        "thinking": False,
        "embedding": embedding,
        "reranker": rerank.MODEL if index and rerank.enabled(index.embedding) else "",
        "today": today(),
    }


@router.post("/login")
def login(body: LoginRequest, db: Session = Depends(get_db)) -> dict:
    user = db.scalar(select(User).where(User.username == body.username.strip()))
    if (
        not user
        or not user.is_active
        or (settings.payment_mode == "live" and user.username.lower() in SHARED)
        or not verify_password(body.password, user.password_hash)
    ):
        raise HTTPException(401, "账号或密码不正确，或账号已停用。")
    return signed_in(user)


def signed_in(user: User) -> dict:
    return {
        "access_token": create_token(user.id, user.auth_version),
        "token_type": "bearer",
        "user": profile(user),
    }


@router.post("/register")
def register(body: Registration) -> dict:
    if not registration_open():
        raise HTTPException(403, "当前环境未开放游客注册。")
    if body.username.lower() in SHARED:
        raise HTTPException(409, "该账号不可用，请更换。")
    name = body.name.strip()
    if not name or not name.isprintable():
        raise BusinessError("请填写有效昵称。")
    digest = password_digest(body.password)
    try:
        with transaction() as db:
            role = db.scalar(select(Role).where(Role.code == "traveler"))
            if role is None:
                raise HTTPException(503, "游客角色尚未初始化。")
            if db.scalar(select(User.id).where(func.lower(User.username) == body.username.lower())):
                raise HTTPException(409, "该账号已存在，请换一个账号或直接登录。")
            traveler = AppUser(nickname=name, phone="")
            db.add(traveler)
            db.flush()
            user = User(
                username=body.username,
                name=name,
                role=role,
                app_user_id=traveler.id,
                password_hash=digest,
                scope_city="",
            )
            db.add(user)
            db.flush()
            db.add(AuditLog(user_id=user.id, action="user.register", detail={"role": "traveler"}))
            return signed_in(user)
    except IntegrityError as exc:
        raise HTTPException(409, "账号注册未完成，请核对账号是否已注册。") from exc


@router.post("/password")
def change_password(body: PasswordChange, actor: User = Depends(get_current_user)) -> dict:
    if shared_account(actor):
        raise HTTPException(403, "共享演示账号保留固定密码，请注册个人游客账号。")
    if not verify_password(body.current_password, actor.password_hash):
        raise BusinessError("当前密码不正确。")
    if body.new_password == body.current_password:
        raise BusinessError("新密码不能与当前密码相同。")
    digest = password_digest(body.new_password)
    with transaction() as db:
        user = current(db, actor.id, lock=True)
        if user.auth_version != actor.auth_version or user.password_hash != actor.password_hash:
            raise HTTPException(401, "账号状态已更新，请重新登录。")
        rotate_password(db, user, digest)
    return {"ok": True}


def rotate_password(db: Session, user: User, digest: str, event: str = "user.password"):
    """调用端先锁定用户并验证身份，改密与作废现有授权在同一事务提交。"""
    old_version = user.auth_version
    user.password_hash = digest
    user.auth_version += 1
    # 改密不改变数据权限。仅迁移本次可见会话，避免复活早前权限变更隔离的历史。
    db.execute(
        update(ChatSession)
        .where(ChatSession.user_id == user.id, ChatSession.auth_version == old_version)
        .values(auth_version=user.auth_version)
    )
    db.execute(
        update(ChatTurn)
        .where(ChatTurn.user_id == user.id, ChatTurn.status == "running")
        .values(status="interrupted", answer="账号已改密，本次对话中断。请核对已提交的业务状态。")
    )
    for card in db.scalars(
        select(PendingAction)
        .where(PendingAction.user_id == user.id, PendingAction.status == "created")
        .with_for_update()
    ):
        close_card(db, card, "invalidated", "账号已改密，请重新核对业务。")
    db.add(AuditLog(user_id=user.id, action=event, detail={}))


@router.get("/me")
def current_profile(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    data = profile(user)
    if user.app_user_id:
        row = db.scalar(select(GuestProfile).where(GuestProfile.user_id == user.id))
        data["avatar_url"] = f"/api/guest/avatar/{user.id}?v={row.avatar_version}" if row and row.avatar else ""
    return data
