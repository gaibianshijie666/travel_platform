from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import ValidationError

from app.api.deps import require_permission
from app.core.common import BusinessError, today
from app.engines.nl2sql.engine import Plan, overview
from app.models import User

router = APIRouter(prefix="/stats", tags=["经营看板"])


@router.get("/overview")
def dashboard(
    start: date | None = None,
    end: date | None = None,
    city: str = Query("", max_length=32),
    hotel_id: int | None = None,
    metric: str = "orders",
    comparison: Literal["", "同比", "环比"] = "",
    group: Literal["day", "month", "city", "hotel", "none"] = "day",
    user: User = Depends(require_permission("reports:read")),
) -> dict:
    try:
        plan = Plan(
            start=start or today().replace(day=1),
            end=end or today(),
            metric=metric,
            comparison=comparison,
            group=group,
            city=city,
            hotel_id=hotel_id,
        )
    except ValidationError as exc:
        raise BusinessError("请检查指标和时间范围。按日统计最多 200 天。") from exc
    return overview(user, plan)
