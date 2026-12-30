from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.api.deps import require_permission
from app.engines.nl2sql.generator import answer_data
from app.models import User

router = APIRouter(tags=["经营问数"])


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=1200)


@router.post("/askdata")
def ask(body: Question, user: User = Depends(require_permission("reports:read"))) -> dict:
    return answer_data(user, body.question)
