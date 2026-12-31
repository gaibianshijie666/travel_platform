"""只保存用户主动选择的有限字段。备注、对话正文和 API 输出不进偏好表。"""

import hashlib
import json
from datetime import date
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select

from app.core.common import BusinessError
from app.core.db import SessionLocal, transaction
from app.core.permissions import current
from app.engines.places import PLACES, THEMES
from app.models.travel import SavedTrip, TravelPreference


class Defaults(BaseModel):
    model_config = ConfigDict(extra="forbid")
    city: str
    days: int = Field(default=2, ge=1, le=4)
    people: int = Field(default=1, ge=1, le=12)
    budget: int | None = Field(default=None, ge=1, le=1_000_000)
    pace: Literal["舒缓", "标准", "紧凑"] = "标准"
    interests: list[str] = Field(default_factory=list, max_length=6)

    @model_validator(mode="after")
    def validate_defaults(self):
        if self.city not in PLACES or set(self.interests) - set(THEMES):
            raise ValueError("目的地或兴趣超出支持范围")
        return self


class SnapshotPreferences(Defaults):
    start: date
    avoid: list[str] = Field(default_factory=list, max_length=12)


class FavoriteInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preferences: SnapshotPreferences
    route: list[list[str]] = Field(min_length=1, max_length=4)


def defaults(uid: int):
    with SessionLocal() as db:
        return db.scalar(select(TravelPreference.values_json).where(TravelPreference.user_id == uid))


def change_defaults(uid: int, body: Defaults | None):
    with transaction() as db:
        current(db, uid, lock=True)
        row = db.scalar(select(TravelPreference).where(TravelPreference.user_id == uid))
        if body is None:
            if row:
                db.delete(row)
            return None
        values = body.model_dump()
        if row:
            row.values_json = values
        else:
            db.add(TravelPreference(user_id=uid, values_json=values))
        return values


def save(uid: int, body: FavoriteInput, snapshot: dict):
    token = hashlib.sha256(json.dumps(body.model_dump(mode="json"), sort_keys=True).encode()).hexdigest()
    with transaction() as db:
        current(db, uid, lock=True)
        ident = db.scalar(select(SavedTrip.id).where(SavedTrip.user_id == uid, SavedTrip.fingerprint == token))
        if ident:
            return {"id": ident, "existing": True}
        if db.scalar(select(func.count(SavedTrip.id)).where(SavedTrip.user_id == uid)) >= 100:
            raise BusinessError("已收藏 100 条行程，请先移除不需要的行程。")
        row = SavedTrip(user_id=uid, fingerprint=token, snapshot=snapshot)
        db.add(row)
        db.flush()
        return {"id": row.id, "existing": False}


def favorites(uid: int):
    with SessionLocal() as db:
        rows = db.scalars(
            select(SavedTrip).where(SavedTrip.user_id == uid).order_by(SavedTrip.id.desc()).limit(100)
        )
        return [
            {
                "id": row.id,
                "created_at": row.created_at,
                "city": row.snapshot["preferences"]["city"],
                "start": row.snapshot["preferences"]["start"],
                "days": len(row.snapshot["days"]),
                "cost": row.snapshot["cost"],
                "highlights": [d["stops"][0]["name"] for d in row.snapshot["days"]],
            }
            for row in rows
        ]


def favorite(uid: int, ident: int, *, remove=False):
    with transaction() if remove else SessionLocal() as db:
        if remove:
            current(db, uid, lock=True)
        row = db.scalar(select(SavedTrip).where(SavedTrip.id == ident, SavedTrip.user_id == uid))
        if not row:
            raise HTTPException(404, "未找到收藏的行程")
        if remove:
            db.delete(row)
            return {"removed": True}
        return row.snapshot
