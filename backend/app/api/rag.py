from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.db import get_db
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
