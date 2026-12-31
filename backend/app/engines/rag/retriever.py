"""限定版本和对象 → 双路召回 → 按排名倒数融合。"""

import logging
import re
from collections import defaultdict
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.common import BusinessError, today
from app.core.policy import effective
from app.engines.rag import guides, store
from app.models import Chunk, Document, Hotel, Keyword, KnowledgeIndex

log = logging.getLogger(__name__)
MODES = {"keyword", "vector", "hybrid"}


def _keyword_rank(db: Session, generation: str, docs: list[int], query: str) -> list[int]:
    weight = func.sum(Keyword.weight)
    words = list(dict.fromkeys(store.tokens(query)))[:120]
    stmt = (
        select(Chunk.id)
        .join(Keyword)
        .where(Chunk.generation == generation, Chunk.document_id.in_(docs), Keyword.term.in_(words))
        .group_by(Chunk.id)
        .order_by(weight.desc(), Chunk.id)
        .limit(12)
    )
    return list(db.scalars(stmt))


def _vector_rank(db: Session, index: KnowledgeIndex, docs: list[int], query: str) -> dict[int, float]:
    vec = store.vectors([query], index.embedding)[0]
    if index.store == "chroma":
        data = store.collection(index.generation).query(
            query_embeddings=[vec], n_results=12, where={"doc_id": {"$in": docs}}, include=["distances"]
        )
        return {
            int(key): 1.0 - dist
            for key, dist in zip(data["ids"][0], data["distances"][0], strict=True)
            if dist < 0.92
        }
    rows = db.execute(
        select(Chunk.id, Chunk.vector).where(Chunk.generation == index.generation, Chunk.document_id.in_(docs))
    )
    import math

    norm = math.hypot(*vec)

    def similarity(v: list[float]) -> float:
        return sum(x * y for x, y in zip(vec, v, strict=True)) / max(norm * math.hypot(*v), 1e-10)

    scores = [(similarity(v), key) for key, v in rows]
    return {
        key: score for score, key in sorted(scores, key=lambda pair: (-pair[0], pair[1]))[:12] if score > 0.08
    }


def retrieve(
    db: Session,
    query: str,
    *,
    city: str = "",
    hotel_id: int | None = None,
    room_kind: str = "",
    on_date: date | None = None,
    policy_id: int | None = None,
    mode: str = "hybrid",
    top_k: int = 5,
) -> tuple[list[dict], str]:
    if mode not in MODES:
        raise BusinessError("未知检索方式。")
    index = db.get(KnowledgeIndex, 1)
    if not index or not index.generation:
        return [], "知识库尚未建好索引。"
    if hotel_id:
        hotel = db.get(Hotel, hotel_id)
        if not hotel or city and city != hotel.city:
            raise BusinessError("酒店与城市不匹配。")
        city = hotel.city
    policy_question = bool(re.search(r"退款|退订|取消|退钱|不住|不去|可退|扣费|手续费|退吗|能退", query))
    docs = {}
    if policy_id:
        # 只接受服务层已经核验过的订单条款标识。
        doc = db.get(Document, policy_id)
        if doc:
            docs[doc.id] = doc
    else:
        candidates = [
            d
            for d in effective(db, on_date or today())
            if (not city or d.city in ("", city))
            and d.hotel_id in (None, hotel_id)
            and (not room_kind or d.room_kind in ("", room_kind))
        ]
        for doc in candidates:
            if doc.policy_code:
                if not policy_question:
                    continue
                if doc.city and not city:
                    continue
                if any(
                    other.policy_code
                    and other.room_kind == doc.room_kind
                    and (bool(other.hotel_id), bool(other.city)) > (bool(doc.hotel_id), bool(doc.city))
                    for other in candidates
                    if not other.city or city
                ):
                    continue
            docs[doc.id] = doc
    if not docs:
        return [], ""
    rankings = []
    similarities = {}
    note = ""
    if mode != "vector":
        rankings.append(_keyword_rank(db, index.generation, list(docs), query))
    if mode != "keyword":
        try:
            similarities = _vector_rank(db, index, list(docs), query)
            rankings.append(list(similarities))
        except Exception as exc:
            if mode == "vector":
                raise BusinessError("向量服务不可用，请检查模型配置和索引。") from exc
            log.warning("Vector recall unavailable (%s)", type(exc).__name__)
            note = "向量检索暂不可用，本次采用关键词检索。"
    scores = defaultdict(float)
    for ranking in rankings:
        for place, key in enumerate(ranking, 1):
            scores[key] += 1 / (60 + place)
    by_id = {
        c.id: c
        for c in db.scalars(
            select(Chunk).where(Chunk.id.in_(scores.keys()), Chunk.generation == index.generation)
        )
    }
    seen = set()
    items = []
    ranked = sorted(scores, key=lambda k: (-scores[k], k))
    if (
        mode == "hybrid"
        and similarities
        and not policy_question
        and any(key in by_id and docs[by_id[key].document_id].source == guides.SOURCE for key in ranked[:3])
    ):
        # 为语义首选保留位置，降低同一篇地点手记的相邻段落挤占前三名的概率。
        strongest = next(iter(similarities))
        if strongest not in ranked[:2]:
            ranked.remove(strongest)
            ranked.insert(1, strongest)
        first = []
        used = set()
        for key in ranked:
            if key in by_id and by_id[key].document_id not in used:
                first.append(key)
                used.add(by_id[key].document_id)
                if len(first) == 3:
                    break
        ranked = first + [k for k in ranked if k not in first]
    for key in ranked:
        chunk = by_id.get(key)
        if not chunk or chunk.document_id not in docs or chunk.content in seen:
            continue
        doc = docs[chunk.document_id]
        seen.add(chunk.content)
        items.append(
            {
                "index": len(items) + 1,
                "document_id": doc.id,
                "document_name": doc.name,
                "version": doc.version,
                "source": doc.source,
                "chunk_id": key,
                "heading_path": chunk.heading_path,
                "line": chunk.line,
                "snippet": chunk.content,
                "score": round(scores[key], 6),
                "semantic_similarity": (
                    round(similarities[key], 5)
                    if index.embedding == store.BGE_MODEL and key in similarities
                    else None
                ),
            }
        )
        if len(items) >= top_k:
            break
    return items, note
