from fastapi import APIRouter, Depends

from app.api.deps import get_current_user
from app.engines import travel_memory as memory
from app.engines.places import PLACES, THEMES
from app.engines.trips import Preferences, plan, snapshot
from app.models import User

router = APIRouter(prefix="/trips", tags=["行程规划"], dependencies=[Depends(get_current_user)])


@router.get("/options")
def options(user: User = Depends(get_current_user)):
    return {
        "cities": {city: [p["name"] for p in points] for city, points in PLACES.items()},
        "interests": THEMES,
        "defaults": memory.defaults(user.id),
    }


@router.post("/plan")
def create(pref: Preferences, user: User = Depends(get_current_user)):
    values = memory.defaults(user.id) or {}
    # 显式提供的字段优先，包括空兴趣列表及不限预算的 null。
    return plan(Preferences.model_validate({**values, **pref.model_dump(exclude_unset=True)}))


@router.get("/preferences")
def get_preferences(user: User = Depends(get_current_user)):
    return memory.defaults(user.id)


@router.put("/preferences")
def update_preferences(body: memory.Defaults, user: User = Depends(get_current_user)):
    return memory.change_defaults(user.id, body)


@router.delete("/preferences")
def clear_preferences(user: User = Depends(get_current_user)):
    memory.change_defaults(user.id, None)
    return {"cleared": True}


@router.get("/favorites")
def favorites(user: User = Depends(get_current_user)):
    return memory.favorites(user.id)


@router.post("/favorites")
def save_favorite(body: memory.FavoriteInput, user: User = Depends(get_current_user)):
    return memory.save(user.id, body, snapshot(body))


@router.get("/favorites/{ident}")
def get_favorite(ident: int, user: User = Depends(get_current_user)):
    return memory.favorite(user.id, ident)


@router.delete("/favorites/{ident}")
def remove_favorite(ident: int, user: User = Depends(get_current_user)):
    return memory.favorite(user.id, ident, remove=True)
