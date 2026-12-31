import logging
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import require_permission
from app.core.common import BusinessError
from app.core.db import get_db, transaction
from app.core.permissions import PermissionDenied
from app.core.policy import effective
from app.engines.rag.engine import publish
from app.engines.rag.importer import LIMITS, extract
from app.models import AuditLog, Document, KnowledgeIndex, User

router = APIRouter(prefix="/documents", tags=["知识库管理"])
log = logging.getLogger(__name__)
admin = require_permission("documents:write")


def describe(doc: Document) -> dict:
    return {
        "id": doc.id,
        "name": doc.name,
        "source": doc.source,
        "city": doc.city,
        "hotel_id": doc.hotel_id,
        "room_kind": doc.room_kind,
        "policy_code": doc.policy_code,
        "valid_from": doc.valid_from,
        "valid_to": doc.valid_to,
        "version": doc.version,
        "chunk_count": doc.chunk_count,
        "created_at": doc.created_at,
    }


@router.get("")
def documents(
    page: int = Query(1, ge=1),
    size: int = Query(15, ge=1, le=100),
    keyword: str = "",
    _: User = Depends(admin),
    db: Session = Depends(get_db),
) -> dict:
    from app.core.common import today

    stmt = select(Document)
    if keyword.strip():
        stmt = stmt.where(Document.name.contains(keyword.strip(), autoescape=True))
    n = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(Document.id.desc()).offset((page - 1) * size).limit(size))
    live = {d.id for d in effective(db, today())}
    index = db.get(KnowledgeIndex, 1)
    return {
        "total": n,
        "items": [{**describe(d), "active": d.id in live} for d in rows],
        "index": {
            "generation": index.generation,
            "embedding": index.embedding,
            "store": index.store,
            "updated_at": index.updated_at,
            "chunk_count": db.scalar(select(func.sum(Document.chunk_count))),
        }
        if index
        else None,
    }


@router.get("/{doc_id}")
def read_document(doc_id: int, _: User = Depends(admin), db: Session = Depends(get_db)) -> dict:
    doc = db.get(Document, doc_id)
    if not doc:
        raise HTTPException(404, "文档不存在。")
    return {**describe(doc), "body": doc.body}


def _publish(uid: int, upload: dict | None = None) -> dict:
    try:
        return publish(uid, upload)
    except (BusinessError, PermissionDenied):
        raise
    except Exception as exc:
        reason = type(exc).__name__
        log.error("Index publication failed (%s)", reason)
        with transaction() as db:
            db.add(
                AuditLog(
                    user_id=uid,
                    action="document.publish" if upload else "index.rebuild",
                    result="failed",
                    detail={"reason": reason},
                )
            )
        raise HTTPException(
            503, f"索引更新失败（{reason}），未发布新版本。请检查向量服务或文档内容，原索引仍保留。"
        ) from exc


@router.post("")
def upload(
    file: UploadFile = File(...),
    name: str = Form("", max_length=150),
    source: str = Form(..., min_length=1, max_length=200),
    city: str = Form("", max_length=32),
    room_kind: str = Form(""),
    hotel_id: int | None = Form(None),
    valid_from: date | None = Form(None),
    valid_to: date | None = Form(None),
    policy_code: str = Form(""),
    actor: User = Depends(admin),
) -> dict:
    path = Path((file.filename or "").replace("\\", "/"))
    suffix = path.suffix.lower()
    body = extract(suffix, file.file.read(LIMITS.get(suffix, 0) + 1))
    return _publish(
        actor.id,
        dict(
            name=name.strip() or path.stem,
            body=body,
            source=source.strip(),
            city=city,
            hotel_id=hotel_id,
            room_kind=room_kind,
            valid_from=valid_from,
            valid_to=valid_to,
            policy_code=policy_code,
        ),
    )


@router.post("/rebuild")
def rebuild(actor: User = Depends(admin)) -> dict:
    return _publish(actor.id)
