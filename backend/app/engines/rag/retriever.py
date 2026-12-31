"""先限定资料范围，再用 BM25 和向量召回、RRF 融合及可选交叉编码精排。"""

import logging
import math
import re
from collections import Counter, defaultdict
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session, defer

from app.core.common import BusinessError, today
from app.core.policy import effective
from app.engines.rag import guides, rerank, store
from app.models import Chunk, Document, Hotel, Keyword, KnowledgeIndex

log = logging.getLogger(__name__)
MODES = {"keyword", "vector", "hybrid"}


def _keyword_rank(db: Session, generation: str, docs: list[int], query: str) -> dict[int, float]:
    """在本次可见片段内计算 BM25。倒排表已有标题三倍、单词频次封顶 8 的权重。"""
    words = list(dict.fromkeys(store.tokens(query)))[:120]
    if not words:
        return {}
    scope = (Chunk.generation == generation, Chunk.document_id.in_(docs))
    # MySQL SUM(INT) 经 PyMySQL 返回 Decimal，转回整数后再计算浮点分数。
    lengths = {
        key: int(total)
        for key, total in db.execute(
            select(Chunk.id, func.sum(Keyword.weight)).join(Keyword).where(*scope).group_by(Chunk.id)
        )
    }
    if not lengths:
        return {}
    postings = db.execute(
        select(Keyword.term, Chunk.id, Keyword.weight).join(Chunk).where(*scope, Keyword.term.in_(words))
    ).all()
    n = len(lengths)
    avgdl = sum(lengths.values()) / n
    frequencies = Counter(term for term, _, _ in postings)
    idf = {term: math.log1p((n - df + 0.5) / (df + 0.5)) for term, df in frequencies.items()}
    scores = defaultdict(float)
    k1, b = 1.2, 0.75
    for term, key, tf in postings:
        norm = k1 * (1 - b + b * lengths[key] / avgdl)
        scores[key] += idf[term] * tf * (k1 + 1) / (tf + norm)
    return dict(sorted(scores.items(), key=lambda item: (-item[1], item[0]))[:12])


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
    lexical = {}
    similarities = {}
    note = ""
    if mode != "vector":
        lexical = _keyword_rank(db, index.generation, list(docs), query)
        rankings.append(list(lexical))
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
            select(Chunk)
            .options(defer(Chunk.vector))
            .where(
                Chunk.id.in_(scores.keys()), Chunk.generation == index.generation, Chunk.document_id.in_(docs)
            )
        )
    }
    seen = set()
    items = []
    ranked = sorted(by_id, key=lambda k: (-scores[k], k))
    if (
        mode == "hybrid"
        and similarities
        and not policy_question
        and any(key in by_id and docs[by_id[key].document_id].source == guides.SOURCE for key in ranked[:3])
    ):
        # 为语义首选保留位置，降低同一篇地点手记的相邻段落挤占前三名的概率。
        strongest = next((key for key in similarities if key in by_id), None)
        if strongest is not None and strongest not in ranked[:2]:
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
    # 只有通过范围校验并去重后的片段才可送入模型。合同原文优先，模型永远不能替换订单版本。
    unique = []
    for key in ranked:
        if by_id[key].content not in seen:
            unique.append(key)
            seen.add(by_id[key].content)
    ranked = unique
    logits = {}
    if mode == "hybrid" and ranked:
        # 对明确点名的地点及属性，优先匹配该地点手记内的对应小节，避免同名片段混淆。
        sections = {
            "游览时长": "游览时长|几分钟|多少分钟|多久|几个小时|多长时间",
            "活动预算": "活动预算|活动预留|多少钱|费用|花费",
            "看点": "有什么看点|看什么|值得看",
            "体验建议": "体验建议|游览建议",
        }
        section = next((label for label, pattern in sections.items() if re.search(pattern, query)), None)

        def exact(key):
            chunk = by_id[key]
            doc = docs[chunk.document_id]
            return (
                section
                and doc.source == guides.SOURCE
                and doc.name.endswith("游览手记")
                and doc.name.removesuffix("游览手记") in query
                and chunk.heading_path.endswith(" / " + section)
            )

        if section and not policy_question:
            ranked.sort(key=lambda k: not exact(k))
        contracts = {
            key
            for key in ranked
            if docs[by_id[key].document_id].policy_code and by_id[key].heading_path.endswith(" / 退订条款")
        }
        if contracts:
            ranked.sort(key=lambda k: k not in contracts)
        if rerank.enabled(index.embedding):
            candidates = ranked[: rerank.CANDIDATES]
            passages = [f"{by_id[k].heading_path}\n{by_id[k].content}" for k in candidates]
            try:
                logits = dict(zip(candidates, rerank.scores(query, passages), strict=True))
                ordered = sorted(candidates, key=lambda k: (k not in contracts, not exact(k), -logits[k]))
                # 交叉编码可能过度偏好同一篇短手记。长尾问题保留向量首选，合同顺序不变。
                if not policy_question and not contracts:
                    best_vector = next((k for k in similarities if k in logits), None)
                    if best_vector is not None and best_vector not in ordered[:3]:
                        ordered.remove(best_vector)
                        ordered.insert(2, best_vector)
                ranked[: len(candidates)] = ordered
            except Exception as exc:
                log.warning("Reranking unavailable (%s)", type(exc).__name__)
                note += "本地精排暂不可用，已保留原召回顺序。"
    for key in ranked:
        chunk = by_id[key]
        doc = docs[chunk.document_id]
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
                "bm25_score": round(lexical[key], 6) if key in lexical else None,
                "rerank_score": round(logits[key], 6) if key in logits else None,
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
