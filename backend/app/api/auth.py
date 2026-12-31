from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.config import settings
from app.core.common import today
from app.core.db import get_db
from app.core.security import create_token, verify_password
from app.engines.rag.store import BGE_MODEL
from app.models import KnowledgeIndex, User

router = APIRouter(prefix="/auth", tags=["身份与环境"])


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


def profile(user: User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "name": user.name,
        "role": user.role.code,
        "role_name": user.role.name,
        "scope_city": user.scope_city,
        "permissions": user.permissions,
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
        "demo": settings.demo_enabled,
        "model": "DeepSeek V4.1 Flash" if settings.llm_api_key else "",
        "model_id": settings.llm_model if settings.llm_api_key else "",
        "thinking": False,
        "embedding": embedding,
        "today": today(),
    }


@router.post("/login")
def login(body: LoginRequest, db: Session = Depends(get_db)) -> dict:
    user = db.scalar(select(User).where(User.username == body.username.strip()))
    if not user or not user.is_active or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "账号或密码不正确，或账号已停用。")
    return {
        "access_token": create_token(user.id, user.auth_version),
        "token_type": "bearer",
        "user": profile(user),
    }


@router.get("/me")
def current_profile(user: User = Depends(get_current_user)) -> dict:
    return profile(user)
