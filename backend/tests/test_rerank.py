"""精排与单路对照测试使用临时 SQLite，真实模型仅在已安装时启动。"""

import math

import pytest
from sqlalchemy import select

from app.config import settings
from app.core.db import SessionLocal
from app.engines.rag import rerank, retriever, store
from app.models import Chunk, Document, Keyword, KnowledgeIndex


def test_bm25_uses_filtered_df_and_lengths():
    with SessionLocal() as db:
        generation = db.get(KnowledgeIndex, 1).generation
        doc = db.scalar(select(Document.id).where(Document.name == "大理景点攻略"))
        rows = db.execute(
            select(Chunk.id, Keyword.term, Keyword.weight)
            .join(Keyword)
            .where(Chunk.generation == generation, Chunk.document_id == doc)
        ).all()
        by_id = {}
        for chunk_id, term, count in rows:
            by_id.setdefault(chunk_id, {})[term] = count
        lengths = [sum(row.values()) for row in by_id.values()]
        term = "洱海"
        matches = [k for k in by_id if term in by_id[k]]
        assert 0 < len(matches) < len(by_id)
        scores = retriever._keyword_rank(db, generation, [doc], term)
        for key in matches:
            tf = by_id[key][term]
            factor = 1.2 * (0.25 + 0.75 * sum(by_id[key].values()) / (sum(lengths) / len(lengths)))
            idf = math.log((len(by_id) + 1) / (len(matches) + 0.5))
            assert scores[key] == pytest.approx(idf * tf * 2.2 / (tf + factor))
        assert set(scores) == set(matches)


def test_rerank_mode_and_missing_model(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "reranker_dir", tmp_path)
    monkeypatch.setattr(settings, "reranker_backend", "auto")
    assert not rerank.enabled(store.BGE_MODEL)
    for name in ("tokenizer.json", "model_int8.onnx"):
        (tmp_path / name).touch()
    assert rerank.enabled(store.BGE_MODEL)
    assert not rerank.enabled("zh-features-v1")
    monkeypatch.setattr(settings, "reranker_backend", "off")
    assert not rerank.enabled(store.BGE_MODEL)
    with SessionLocal() as db:
        baseline, note = retriever.retrieve(db, "洱海环湖", city="大理")
        assert baseline and not note
        monkeypatch.setattr(settings, "reranker_backend", "bge-base")
        hits, note = retriever.retrieve(db, "洱海环湖", city="大理")
        assert hits == baseline and "精排暂不可用" in note


def test_scope_before_reranking_and_contract_priority(monkeypatch):
    monkeypatch.setattr(settings, "reranker_backend", "bge-base")
    calls = []

    def reverse(query, passages):
        calls.extend(passages)
        return list(range(len(passages)))

    monkeypatch.setattr(rerank, "scores", reverse)
    with SessionLocal() as db:
        denied = db.scalar(select(Chunk.id).join(Document).where(Document.city == "丽江"))
        monkeypatch.setattr(retriever, "_vector_rank", lambda *args: {denied: 1.0})
        for mode in ("vector", "keyword"):
            output, _ = retriever.retrieve(db, "洱海", city="大理", mode=mode)
            assert all(r["chunk_id"] != denied and r["rerank_score"] is None for r in output)
        assert not calls
        hits, note = retriever.retrieve(db, "普通房可以免费取消吗", city="大理", room_kind="standard")
        assert not note and 1 <= len(calls) <= 8
        assert all("丽江" not in text for text in calls)
        assert hits[0]["heading_path"].endswith("普通房退订规则 / 退订条款")
        assert hits[0]["rerank_score"] is not None
        assert all("特价房退订规则" not in hit["document_name"] for hit in hits)


def test_local_reranker_real_pairs(monkeypatch):
    if not (settings.reranker_dir / "model_int8.onnx").is_file():
        pytest.skip("先运行 scripts/install_reranker.py")
    monkeypatch.setattr(settings, "reranker_backend", "bge-base")
    passages = ["上海地铁", "大理特色小吃有喜洲粑粑和乳扇", "春天" * 600]
    scores = rerank.scores("大理有什么美食？", passages)
    assert scores[1] > max(scores[0], scores[2])
    assert rerank.scores("大理有什么美食？", passages) == scores
    with SessionLocal() as db:
        hits, note = retriever.retrieve(db, "洱海环湖怎么玩", city="大理")
        assert hits and not note
        assert any("洱海环湖" in h["heading_path"] for h in hits[:3])
        assert all(h["rerank_score"] is not None for h in hits)
        assert hits[0]["rerank_score"] == max(h["rerank_score"] for h in hits)
