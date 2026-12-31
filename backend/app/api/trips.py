from fastapi import APIRouter, Depends

from app.api.deps import get_current_user
from app.engines.places import PLACES, THEMES
from app.engines.trips import Preferences, plan

router = APIRouter(prefix="/trips", tags=["行程规划"], dependencies=[Depends(get_current_user)])


@router.get("/options")
def options():
    return {
        "cities": {city: [p["name"] for p in points] for city, points in PLACES.items()},
        "interests": THEMES,
    }


@router.post("/plan")
def create(pref: Preferences):
    return plan(pref)
