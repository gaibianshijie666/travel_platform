from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db
from app.engines.places import THEMES
from app.engines.rag import graph
from app.engines.rag.answer import answer_question
from app.models import User

router = APIRouter(prefix="/rag", tags=["资料咨询"])


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=1200)
    city: str = ""
    hotel_id: int | None = None
    room_kind: Literal["standard", "special", ""] = ""
    on_date: date | None = None
    mode: Literal["keyword", "vector", "hybrid"] = "hybrid"


@router.post("/ask")
def ask(body: Question, _: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    return answer_question(db, body.question, **body.model_dump(exclude={"question"}))


@router.get("/graph")
def explore_graph(
    start: str = "武侯祠",
    topic: str = "",
    relation: Literal["", "备选地点", "附近顺路", "同线下一站"] = "",
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    if start not in graph.REGIONS or (topic and topic not in THEMES):
        raise HTTPException(400, "请从目录选择地点和兴趣。")
    return {**graph.explore(db, start, topic, relation), "catalog": graph.PLACES_BY_CITY, "themes": THEMES}
