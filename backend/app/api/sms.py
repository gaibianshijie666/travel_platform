"""仅发送验证码至手机。挑战短效、单次使用，找回时不透露账号或手机号是否存在。"""

import hmac
import json
import logging
import secrets
from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.api.auth import password_digest, rotate_password, shared_account
from app.api.deps import get_current_user
from app.config import settings
from app.core.common import BusinessError, now, redact
from app.core.db import SessionLocal, transaction
from app.core.permissions import PermissionDenied, current
from app.core.security import verify_password
from app.models import AuditLog, User
from app.models.operations import PhoneBinding, SmsChallenge

router = APIRouter(prefix="/sms", tags=["手机验证"])
log = logging.getLogger(__name__)
EXPIRE = timedelta(minutes=5)
INVALID = "账号、手机号或验证码无效，请检查后重试。"
RESET_SENT = {"message": "若账号与已绑定手机号一致，将收到短信验证码。请在 5 分钟内使用。"}
LIMIT = "发送请求过于频繁，请稍后再试。"


class Phone(BaseModel):
    model_config = ConfigDict(extra="forbid")
    phone: str = Field(pattern=r"^1[3-9][0-9]{9}$")


class BindRequest(Phone):
    current_password: str = Field(min_length=1, max_length=128)


class BindConfirm(BindRequest):
    code: str = Field(pattern=r"^[0-9]{6}$")


class ResetRequest(Phone):
    username: str = Field(min_length=1, max_length=64)


class ResetConfirm(ResetRequest):
    code: str = Field(pattern=r"^[0-9]{6}$")
    new_password: str = Field(min_length=8, max_length=128)


def _ready():
    if not (
        settings.sms_enabled
        and all(
            x.strip()
            for x in (
                settings.sms_sign,
                settings.sms_template,
                settings.sms_access_id,
                settings.sms_access_secret,
            )
        )
    ):
        raise HTTPException(503, "当前环境未配置短信服务，请使用密码登录或联系管理员。")


def _send_sms(phone: str, code: str):
    from alibabacloud_dysmsapi20170525.client import Client
    from alibabacloud_dysmsapi20170525.models import SendSmsRequest
    from alibabacloud_tea_openapi.utils_models import Config

    client = Client(
        Config(
            access_key_id=settings.sms_access_id,
            access_key_secret=settings.sms_access_secret,
            endpoint="dysmsapi.aliyuncs.com",
            protocol="HTTPS",
            connect_timeout=3000,
            read_timeout=5000,
        )
    )
    result = client.send_sms(
        SendSmsRequest(
            phone_numbers=phone,
            sign_name=settings.sms_sign,
            template_code=settings.sms_template,
            template_param=json.dumps({"code": code}),
        )
    )
    if result.body.code != "OK":
        raise RuntimeError("SMS rejected")


def _digest(*parts):
    message = json.dumps(parts, ensure_ascii=False, separators=(",", ":")).encode()
    return hmac.digest(settings.jwt_secret.encode(), message, "sha256").hex()


def _personal(user):
    return (
        user
        and user.is_active
        and user.role.code == "traveler"
        and user.app_user_id
        and not shared_account(user)
    )


def _password(user, body):
    if not _personal(user):
        raise PermissionDenied("请使用个人游客账号绑定手机。")
    if not verify_password(body.current_password, user.password_hash):
        raise BusinessError("当前密码不正确。")


def _check_actor(db, actor):
    user = current(db, actor.id, lock=True)
    if not _personal(user) or actor.auth_version != user.auth_version:
        raise HTTPException(401, "登录信息已变化，请重新登录。")
    return user


def _binding(db, uid):
    return db.scalar(select(PhoneBinding).where(PhoneBinding.user_id == uid))


def _bound(db, body, lock=False):
    stmt = (
        select(User)
        .join(PhoneBinding, PhoneBinding.user_id == User.id)
        .where(User.username == body.username.strip(), PhoneBinding.phone == body.phone)
    )
    user = db.scalar(stmt.with_for_update() if lock else stmt)
    return user if _personal(user) else None


def _reserve(request, body, purpose, user):
    """事务内先保留发送额度，外部请求不占用数据库行锁。"""
    tick = now()
    identity = user.id if purpose == "bind" else body.username.strip().casefold()
    keys = [
        (_digest("ip", request.client.host if request.client else "unknown"), 40, 0),
        (_digest("identity", purpose, identity), 8, 60),
        (_digest("phone", body.phone), 6, 60),
    ]
    try:
        with transaction() as db:
            for key, maximum, cooldown in keys:
                item = db.scalar(select(SmsChallenge).where(SmsChallenge.target == key).with_for_update())
                if not item:
                    db.add(
                        SmsChallenge(
                            target=key,
                            purpose="limit",
                            subject=0,
                            digest="",
                            expires=tick,
                            used=True,
                            sent_at=tick,
                        )
                    )
                    continue
                if item.sent_at.date() != tick.date():
                    item.sent_count = 0
                if item.sent_count >= maximum or tick - item.sent_at < timedelta(seconds=cooldown):
                    raise HTTPException(429, LIMIT)
                item.sent_count += 1
                item.sent_at = tick
            if purpose == "bind":
                user = _check_actor(db, user)
                if _binding(db, user.id):
                    raise BusinessError("当前账号已绑定手机。")
            else:
                user = _bound(db, body, lock=True)
            if not user:
                return None
            key = _digest("challenge", purpose, user.id, body.phone)
            item = db.scalar(select(SmsChallenge).where(SmsChallenge.target == key).with_for_update())
            if not item:
                item = SmsChallenge(target=key, purpose=purpose, subject=user.id)
                db.add(item)
            code = f"{secrets.randbelow(1_000_000):06d}"
            item.digest = _digest("otp", key, user.auth_version, tick.isoformat(), code)
            item.expires = tick + EXPIRE
            item.attempts = 0
            item.sent_at = tick
            item.used = True
            return key, item.digest, code
    except IntegrityError as exc:
        raise HTTPException(429, LIMIT) from exc


def _deliver(phone, ticket):
    if not ticket:
        return False
    key, digest, code = ticket
    try:
        _send_sms(phone, code)
        with transaction() as db:
            result = db.execute(
                update(SmsChallenge)
                .where(SmsChallenge.target == key, SmsChallenge.digest == digest, SmsChallenge.expires > now())
                .values(used=False)
            )
            return result.rowcount == 1
    except Exception as exc:
        log.warning("SMS delivery unavailable (%s)", type(exc).__name__)
        return False


def _consume(db, user, body, purpose):
    """错误次数必须提交，调用端在事务结束后返回错误。"""
    if not user:
        return False
    key = _digest("challenge", purpose, user.id, body.phone)
    item = db.scalar(select(SmsChallenge).where(SmsChallenge.target == key).with_for_update())
    if not item or item.used or item.expires <= now() or item.attempts >= 5:
        return False
    expected = _digest("otp", key, user.auth_version, item.sent_at.isoformat(), body.code)
    if not hmac.compare_digest(item.digest, expected):
        item.attempts += 1
        item.used = item.attempts >= 5
        return False
    item.used = True
    item.digest = ""
    return True


@router.get("/bind")
def binding(user: User = Depends(get_current_user)):
    if not _personal(user):
        raise PermissionDenied("仅个人账号可查看绑定状态。")
    with SessionLocal() as db:
        item = _binding(db, user.id)
        return {"phone": redact(item.phone) if item else ""}


@router.post("/bind/send")
def send_bind(request: Request, body: BindRequest, user: User = Depends(get_current_user)):
    _ready()
    _password(user, body)
    if not _deliver(body.phone, _reserve(request, body, "bind", user)):
        raise HTTPException(503, "短信暂时未能发送，请稍后重试。")
    return {"message": "验证码已发送，5 分钟内有效。"}


@router.post("/bind/confirm")
def bind(body: BindConfirm, user: User = Depends(get_current_user)):
    _ready()
    _password(user, body)
    try:
        with transaction() as db:
            fresh = _check_actor(db, user)
            if _binding(db, fresh.id):
                raise BusinessError("当前账号已绑定手机。")
            if _consume(db, fresh, body, "bind"):
                db.add(PhoneBinding(user_id=fresh.id, phone=body.phone))
                db.add(AuditLog(user_id=fresh.id, action="user.bind_phone", detail={}))
                return {"ok": True, "phone": redact(body.phone)}
    except IntegrityError as exc:
        raise HTTPException(409, "手机已绑定，请核对后再试。") from exc
    raise BusinessError(INVALID)


@router.post("/reset/send")
def send_reset(request: Request, body: ResetRequest, tasks: BackgroundTasks):
    _ready()
    try:
        ticket = _reserve(request, body, "reset", None)
    except HTTPException as exc:
        if exc.status_code != 429:
            raise
        ticket = None
    tasks.add_task(_deliver, body.phone, ticket)
    return RESET_SENT


@router.post("/reset/confirm")
def reset(body: ResetConfirm):
    _ready()
    if len(body.new_password.strip()) < 8:
        raise BusinessError("请设置至少 8 个字符的新密码。")
    with transaction() as db:
        user = _bound(db, body, lock=True)
        if _consume(db, user, body, "reset"):
            if verify_password(body.new_password, user.password_hash):
                raise BusinessError("新密码不能与当前密码相同。")
            rotate_password(db, user, password_digest(body.new_password), "user.reset_password")
            return {"ok": True}
    raise BusinessError(INVALID)
