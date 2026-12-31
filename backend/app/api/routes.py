"""按需查询官方 OSRM 演示服务，仅发送目录内公开地点的 WGS84 坐标。"""

import math
import threading
import time
from collections import OrderedDict
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import get_current_user
from app.config import settings
from app.engines.places import PLACES

router = APIRouter(prefix="/routes", tags=["道路路线"], dependencies=[Depends(get_current_user)])
_cache = OrderedDict()
_lock = threading.Lock()
_next_request = 0.0
CATALOG = {p["name"]: (city, p["lon"], p["lat"]) for city, points in PLACES.items() for p in points}


class RouteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stops: list[Annotated[str, Field(max_length=64)]] = Field(min_length=2, max_length=3)


def _number(value):
    if not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise ValueError("invalid road measure")
    return value


def _fetch(base: str, stops):
    coords = ";".join(f"{lon},{lat}" for _, lon, lat in stops)
    response = httpx.get(
        f"{base}/route/v1/driving/{coords}",
        params={"geometries": "geojson", "overview": "simplified", "steps": "false", "generate_hints": "false"},
        headers={"User-Agent": "XingyuTravelDemo/1.0 (https://github.com/gaibianshijie666/travel_platform)"},
        timeout=9,
    )
    response.raise_for_status()
    data = response.json()
    if data.get("code") != "Ok" or len(data["waypoints"]) != len(stops):
        raise ValueError("no route")
    snapped = [_number(point["distance"]) for point in data["waypoints"]]
    if max(snapped) > 3000:
        raise ValueError("no road near reference point")
    route = data["routes"][0]
    coords = route["geometry"]["coordinates"]
    if not 2 <= len(coords) <= 20000 or len(route["legs"]) != len(stops) - 1:
        raise ValueError("incomplete route")
    line = []
    for lon, lat in coords:
        if not (70 < lon < 140 and 10 < lat < 56):
            raise ValueError("invalid coordinate")
        line.append([lat, lon])
    legs = [
        {"km": round(_number(leg["distance"]) / 1000, 2), "minutes": math.ceil(_number(leg["duration"]) / 60)}
        for leg in route["legs"]
    ]
    return {
        "line": line,
        "legs": legs,
        "km": round(_number(route["distance"]) / 1000, 2),
        "minutes": math.ceil(_number(route["duration"]) / 60),
        "max_walk_m": round(max(snapped)),
    }


@router.post("/driving")
def driving(body: RouteRequest):
    global _next_request
    if len(set(body.stops)) != len(body.stops) or not all(n in CATALOG for n in body.stops):
        raise HTTPException(400, "请使用行程内互不重复的地点。")
    points = [CATALOG[n] for n in body.stops]
    if len({x[0] for x in points}) != 1:
        raise HTTPException(400, "仅支持同城路线。")
    base = settings.routing_url.strip().rstrip("/")
    if not base:
        raise HTTPException(503, "本机已关闭在线路线。")
    key = (base, *body.stops)
    with _lock:
        now = time.monotonic()
        if key in _cache and now - _cache[key][0] < 3600:
            _cache.move_to_end(key)
            return _cache[key][1]
        if now < _next_request:
            raise HTTPException(429, "查询较快，请稍后重试。", headers={"Retry-After": "1"})
        _next_request = now + 1.05
    try:
        result = _fetch(base, points)
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
        raise HTTPException(503, "暂时无法取得可靠的驾车路线。") from exc
    with _lock:
        _cache[key] = (time.monotonic(), result)
        if len(_cache) > 64:
            _cache.popitem(last=False)
    return result
