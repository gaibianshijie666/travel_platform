"""索引发布。一次切换数据库中的指针，同时选中关键词与向量两个索引。"""

import logging
import math
import threading
import time
from array import array
from collections import Counter
from uuid import uuid4

from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from app.config import settings
from app.core.common import BusinessError, now
from app.core.db import SessionLocal, transaction
from app.core.permissions import check_permission, current
from app.engines.rag import guides, ingest, store
from app.models import AuditLog, Chunk, Document, Keyword, KnowledgeIndex

log = logging.getLogger(__name__)
_writer = threading.Lock()


def _verify(db: Session, generation: str, manifest: dict[str, tuple[int, int]], collection) -> None:
    docs = {d.id: d.version for d in db.scalars(select(Document))}
    rows = db.execute(select(Chunk.id, Chunk.document_id).where(Chunk.generation == generation))
    sql_items = {str(ident): (doc, docs[doc]) for ident, doc in rows}
    indexed = db.scalar(
        select(func.count(func.distinct(Keyword.chunk_id))).join(Chunk).where(Chunk.generation == generation)
    )
    if sql_items != manifest or indexed != len(manifest) or {doc for doc, _ in manifest.values()} != set(docs):
        raise RuntimeError("Keyword manifest does not match document versions")
    if collection is not None:
        data = collection.get(include=["metadatas"])
        actual = {
            key: (meta["doc_id"], meta["version"])
            for key, meta in zip(data["ids"], data["metadatas"], strict=True)
        }
        if actual != manifest or collection.count() != len(manifest):
            raise RuntimeError("Vector manifest does not match document versions")
    else:
        if any(not value for value in db.scalars(select(Chunk.vector).where(Chunk.generation == generation))):
            raise RuntimeError("Missing local vector")


def _reuse(previous: str, docs: dict[int, Document]) -> dict:
    """仅用于增量上传。必须匹配同一代、同一模型、文档版本和原始分段。"""
    with SessionLocal() as db:
        rows = db.execute(
            select(Chunk.id, Chunk.document_id, Chunk.heading_path, Chunk.content).where(
                Chunk.generation == previous
            )
        )
        sources = {str(key): (docs[doc_id], path, body) for key, doc_id, path, body in rows if doc_id in docs}
    collection = store.collection(previous)
    ids = list(sources)
    cache = {}
    for offset in range(0, len(ids), 128):
        block = collection.get(ids=ids[offset : offset + 128], include=["embeddings", "metadatas"])
        for key, meta, vector in zip(block["ids"], block["metadatas"], block["embeddings"], strict=True):
            doc, path, body = sources[key]
            if meta.get("doc_id") != doc.id or meta.get("version") != doc.version:
                continue
            if len(vector) == 1024 and math.isclose(math.hypot(*vector), 1, abs_tol=1e-3):
                cache[(doc.id, path, body)] = array("f", vector)
    return cache


def _prepare(uid: int | None, upload: dict | None, add_guides: bool):
    # 读取不可变文档后立即释放连接，分词与模型推理期间不持有订单库的写锁。
    with SessionLocal() as db:
        if uid is not None:
            check_permission(current(db, uid), "documents:write")
        index = db.get(KnowledgeIndex, 1)
        previous = index.generation if index else ""
        docs = list(db.scalars(select(Document).order_by(Document.id)))
        if add_guides:
            docs.extend(guides.prepare(db))
        doc = ingest.prepare_document(db, **upload) if upload else None
        if doc:
            docs.append(doc)
    cache = {}
    if (
        upload
        and previous
        and index.store == settings.vector_store == "chroma"
        and index.embedding == store.model_name() == store.BGE_MODEL
    ):
        try:
            cache = _reuse(previous, {d.id: d for d in docs if d.id})
        except Exception as exc:
            log.warning("Previous embeddings unavailable, re-encoding (%s)", type(exc).__name__)
    parts = []
    vectors = []
    missing = []
    for d in docs:
        pieces = ingest.chunks(d.body)
        d.chunk_count = len(pieces)
        for i, (path, line, body) in enumerate(pieces):
            part = Chunk(chunk_index=i, heading_path=path, line=line, content=body)
            vec = cache.get((d.id, path, body))
            if vec is None:
                missing.append(len(parts))
            parts.append((d, part))
            vectors.append(vec)
    for offset in range(0, len(missing), 32):
        batch = missing[offset : offset + 32]
        texts = [f"{parts[j][0].name} {parts[j][1].heading_path} {parts[j][1].content}" for j in batch]
        for j, vec in zip(batch, store.vectors(texts), strict=True):
            vectors[j] = array("f", vec)
    return previous, docs, doc, parts, vectors, len(parts) - len(missing)


def _build(db: Session, generation: str, collection, pending, prepared) -> int:
    manifest = {}
    for doc, part in pending:
        part.generation = generation
        part.document_id = doc.id
        db.add(part)
    db.flush()
    for offset in range(0, len(pending), 32):
        batch = pending[offset : offset + 32]
        names = [f"{d.name} {c.heading_path}" for d, c in batch]
        vectors = [v.tolist() for v in prepared[offset : offset + 32]]
        postings = []
        for (doc, part), name, vector in zip(batch, names, vectors, strict=True):
            counter = Counter(store.tokens(part.content) + store.tokens(name) * 3)
            for term, count in (counter or {"_": 1}).items():
                postings.append({"term": term, "chunk_id": part.id, "weight": min(count, 8)})
            manifest[str(part.id)] = (doc.id, doc.version)
            if collection is None:
                part.vector = vector
        db.execute(insert(Keyword), postings)
        if collection is not None:
            collection.add(
                ids=[str(c.id) for _, c in batch],
                embeddings=vectors,
                metadatas=[{"doc_id": d.id, "version": d.version} for d, _ in batch],
            )
    db.flush()
    _verify(db, generation, manifest, collection)
    return len(manifest)


def _discard(generation: str) -> None:
    try:
        store.discard(generation)
    except Exception:
        log.warning("Unused vector generation retained for cleanup: %s", generation)


def publish(uid: int | None = None, upload: dict | None = None, *, add_guides: bool = False) -> dict:
    started = time.monotonic()
    generation = uuid4().hex
    created = False
    obsolete = []
    if not _writer.acquire(blocking=False):
        raise BusinessError("知识库正在更新，请稍后重试。")
    try:
        previous, docs, doc, pending, vectors, reused = _prepare(uid, upload, add_guides)
        with transaction() as db:
            if uid is not None:
                check_permission(current(db, uid, lock=True), "documents:write")
            index = db.scalar(select(KnowledgeIndex).where(KnowledgeIndex.id == 1).with_for_update())
            if not index:
                index = KnowledgeIndex(id=1)
                db.add(index)
                db.flush()
            if index.generation != previous:
                raise BusinessError("索引已由其他实例更新，请刷新后重试。")
            db.add_all(docs)
            db.flush()
            collection = None
            if settings.vector_store == "chroma":
                collection = store.collection(generation, create=True)
                created = True
            size = _build(db, generation, collection, pending, vectors)
            index.generation = generation
            index.embedding = store.model_name()
            index.store = settings.vector_store
            index.updated_at = now()
            # 保留上代，兼容切换前已经开始的查询。建新代之前绝不清空线上集合。
            obsolete = list(
                db.scalars(
                    select(Chunk.generation).distinct().where(Chunk.generation.not_in([generation, previous]))
                )
            )
            if obsolete:
                db.execute(delete(Chunk).where(Chunk.generation.in_(obsolete)))
            result = {
                "document_count": db.scalar(select(func.count(Document.id))),
                "chunk_count": size,
                "reused_vectors": reused,
                "generation": generation,
                "elapsed_ms": round((time.monotonic() - started) * 1000),
            }
            if doc:
                result.update(
                    document_id=doc.id, name=doc.name, version=doc.version, document_chunks=doc.chunk_count
                )
            if uid is not None:
                db.add(
                    AuditLog(user_id=uid, action="document.publish" if doc else "index.rebuild", detail=result)
                )
    except Exception:
        if created:
            _discard(generation)
        raise
    finally:
        _writer.release()
    if settings.vector_store == "chroma":
        for old in obsolete:
            _discard(old)
    return result
