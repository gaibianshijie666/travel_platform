"""登录密码单独加盐。授权变更后 auth_version 让旧令牌即时失效。"""

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

import jwt

from app.config import settings

_ITERATIONS = 600_000


def _digest(raw: str, salt: str, iterations: int) -> str:
    return hashlib.pbkdf2_hmac("sha256", raw.encode(), bytes.fromhex(salt), iterations).hex()


def hash_password(raw: str) -> str:
    salt = secrets.token_hex(16)
    return f"pbkdf2_sha256${_ITERATIONS}${salt}${_digest(raw, salt, _ITERATIONS)}"


def verify_password(raw: str, hashed: str) -> bool:
    try:
        name, rounds, salt, value = hashed.split("$")
        return name == "pbkdf2_sha256" and hmac.compare_digest(_digest(raw, salt, int(rounds)), value)
    except (ValueError, TypeError, OverflowError):
        return False


def create_token(user_id: int, auth_version: int) -> str:
    expires = datetime.now(UTC) + timedelta(minutes=settings.jwt_expire_minutes)
    return jwt.encode(
        {"sub": str(user_id), "exp": expires, "ver": auth_version}, settings.jwt_secret, algorithm="HS256"
    )


def decode_token(token: str) -> dict:
    try:
        value = jwt.decode(
            token, settings.jwt_secret, algorithms=["HS256"], options={"require": ["sub", "exp", "ver"]}
        )
        return {"user_id": int(value["sub"]), "version": int(value["ver"])}
    except (jwt.PyJWTError, TypeError, ValueError) as exc:
        raise ValueError("登录状态已失效。") from exc
