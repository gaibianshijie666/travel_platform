"""库存管理边界。日期字段留空与显式清除采用不同语义。"""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.orm import Session

from app.api.deps import require_permission
from app.core.common import today
from app.core.db import get_db
from app.engines.biz import inventory
from app.models import User

router = APIRouter(prefix="/inventory", tags=["房价与库存"])
Manager = Annotated[User, Depends(require_permission("inventory:manage"))]
Key = Annotated[int, Path(gt=0, le=2**63 - 1)]
Revision = Annotated[int, Field(strict=True, ge=1)]
Stock = Annotated[int, Field(strict=True, ge=0, le=9999)]
Price = Annotated[Decimal, Field(gt=0, max_digits=10, decimal_places=2)]
Tag = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256, pattern=r"^[^、]+$")
]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class HotelInput(Input):
    name: str = Field(min_length=1, max_length=128)
    city: str = Field(min_length=1, max_length=32)
    address: str = Field(min_length=1, max_length=256)
    star_level: int = Field(strict=True, ge=1, le=5)
    score: float = Field(strict=True, ge=0, le=5)
    tags: list[Tag] = Field(max_length=256)
    active: bool = Field(strict=True)


class HotelUpdate(HotelInput):
    revision: Revision


class RoomInput(Input):
    name: str = Field(min_length=1, max_length=64)
    kind: Literal["standard", "special"]
    price: Price
    stock: Stock
    active: bool = Field(strict=True)


class RoomUpdate(RoomInput):
    revision: Revision


class CalendarInput(Input):
    start: date
    end: date
    revision: Revision
    price: Price | None = None
    stock: Stock | None = None


@router.get("/hotels")
def listing(
    actor: Manager,
    day: date | None = None,
    city: str = Query("", max_length=32),
    keyword: str = Query("", max_length=128),
    db: Session = Depends(get_db),
) -> dict:
    return inventory.listing(db, actor, day or today(), city.strip(), keyword.strip())


@router.post("/hotels")
def create_hotel(body: HotelInput, actor: Manager) -> dict:
    return inventory.save_hotel(actor, **body.model_dump())


@router.put("/hotels/{hotel_id}")
def update_hotel(hotel_id: Key, body: HotelUpdate, actor: Manager) -> dict:
    return inventory.save_hotel(actor, hotel_id=hotel_id, **body.model_dump())


@router.post("/hotels/{hotel_id}/rooms")
def create_room(hotel_id: Key, body: RoomInput, actor: Manager) -> dict:
    return inventory.save_room(actor, hotel_id=hotel_id, **body.model_dump())


@router.put("/rooms/{room_id}")
def update_room(room_id: Key, body: RoomUpdate, actor: Manager) -> dict:
    return inventory.save_room(actor, room_id=room_id, **body.model_dump())


@router.put("/rooms/{room_id}/calendar")
def change_calendar(room_id: Key, body: CalendarInput, actor: Manager) -> dict:
    return inventory.calendar(actor, room_id, **body.model_dump(exclude_unset=True))
