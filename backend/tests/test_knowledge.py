from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.core.common import today
from app.core.db import SessionLocal
from app.engines.rag import engine, store
from app.engines.rag.ingest import chunks
from app.engines.rag.retriever import retrieve
from app.models import AuditLog, Chunk, Document, KnowledgeIndex


def upload(api, name: str, body: str, actor: str = "admin", **meta):
    return api.client.post(
        "/api/documents",
        headers=api.tokens[actor],
        files={"file": (name + ".md", body.encode())},
        data={"name": name, "source": "测试合同", **meta},
    )


def test_chunks_and_headings() -> None:
    text = "# 规则\n## 退订\n可退。\n\n特价房除外。\n### 例外\n其他说明。"
    assert chunks(text) == [("规则 / 退订", 3, "可退。\n特价房除外。"), ("规则 / 退订 / 例外", 7, "其他说明。")]
    assert len(chunks("# 大段\n" + "甲" * 1700)) == 3


def test_upload_restriction_and_duplicate(api) -> None:
    assert upload(api, "资料", "文档", "operator").status_code == 403
    assert upload(api, "资料", "文档", "traveler").status_code == 403
    assert upload(api, "空文档", "# 空标题").status_code == 400
    result = upload(api, "雪山摄影指南", "## 拍摄点\n可在白沙古镇拍雪山。", city="丽江")
    assert result.status_code == 200, result.text
    assert upload(api, "雪山摄影指南", "## 拍摄点\n可在白沙古镇拍雪山。", city="丽江").status_code == 400
    assert api.get("documents", "admin", keyword="雪山摄影")["total"] == 1
    with SessionLocal() as db:
        matches, _ = retrieve(db, "雪山摄影指南", city="大理")
        assert result.json()["document_id"] not in {r["document_id"] for r in matches}


@pytest.mark.parametrize("step", ["vector", "verify"])
def test_failure_preserves_last_good_index(api, monkeypatch, step) -> None:
    prior = api.get("documents", "admin")["index"]
    with SessionLocal() as db:
        count = db.scalar(select(func.count(Chunk.id)))

    def fail(*args, **kwargs) -> None:
        raise RuntimeError("intentional")

    if step == "vector":
        monkeypatch.setattr(store, "vectors", fail)
    else:
        monkeypatch.setattr(engine, "_verify", fail)
    assert upload(api, "不应发布", "新版内容").status_code == 503
    api.post("documents/rebuild", {}, "admin", 503)
    assert api.get("documents", "admin")["index"] == prior
    with SessionLocal() as db:
        assert not db.scalar(select(Document).where(Document.name == "不应发布"))
        assert db.scalar(select(func.count(Chunk.id))) == count
        assert db.scalar(select(KnowledgeIndex.generation)) == prior["generation"]
        assert db.scalar(select(func.count(AuditLog.id)).where(AuditLog.result == "failed")) == 2
    assert "洱海" in api.post("rag/ask", {"question": "洱海环湖", "city": "大理"})["answer"]


def test_version_contract_and_booking_refresh(api) -> None:
    old = api.order()["order"]
    date = old["depart_date"]
    sold = api.preview()
    first = api.get("business/hotels", city="大理", day=date, free_cancel=True)["items"][0]
    quote = api.post(
        "business/actions", {"kind": "book_room", "room_id": first["room_id"], "day": date}, "guest"
    )
    new = upload(api, "合同", "新订房更换截止时间。", policy_code="flex12", room_kind="standard")
    assert new.status_code == 200 and new.json()["version"] == 2, new.text
    fresh = api.get("business/hotels", city="大理", day=date, free_cancel=True)["items"][0]
    assert fresh["policy"]["version"] == 2 and "12:00" in fresh["policy"]["hint"]
    assert api.order()["order"]["policy"]["version"] == 1
    assert "18:00" in api.chat("XY1001 可以取消吗")["answer"]
    assert api.confirm(quote, "guest")["status"] == "invalidated"
    assert api.confirm(sold)["status"] == "succeeded"
    assert "12:00" in api.chat("普通房可以免费取消吗")["answer"]


def test_future_rule_respects_dates(api) -> None:
    start = (today() + timedelta(days=3)).isoformat()
    result = upload(api, "合同", "暂未生效。", policy_code="flex12", room_kind="standard", valid_from=start)
    query = {"question": "普通房能免费取消吗", "room_kind": "standard"}
    old = api.post("rag/ask", query)
    new = api.post("rag/ask", {**query, "on_date": start})
    assert old["citations"][0]["version"] == 1 and not old["conflict"]
    assert new["citations"][0]["document_id"] == result.json()["document_id"]


def test_conflict_and_normal_ambiguity(api) -> None:
    original = api.chat("普通房能免费取消吗")
    assert "不一致" not in original["answer"] and "特价房除外" in original["answer"]
    assert "不可退款" in api.chat("那特价房呢", sid=original["session_id"])["answer"]
    assert upload(api, "酒店入住时间更新", "## 入住时间\n酒店入住时间为当日 17:00 以后。").status_code == 200
    result = api.post("rag/ask", {"question": "酒店入住时间几点？"})
    assert result["conflict"] and "17:00" in result["answer"] and "14:00" in result["answer"]


def test_repeated_rebuild_and_modes(api) -> None:
    for _ in range(3):
        data = api.post("documents/rebuild", {}, "admin")
        assert data["chunk_count"] > data["document_count"] > 0
    with SessionLocal() as db:
        assert db.scalar(select(func.count(func.distinct(Chunk.generation)))) == 2
        for mode in ["keyword", "vector", "hybrid"]:
            hits, _ = retrieve(db, "洱海环湖怎么玩", city="大理", mode=mode)
            assert any("洱海环湖" in c["heading_path"] for c in hits[:3])
            assert all(c["line"] >= 1 and c["source"] and c["version"] for c in hits)


def test_bge_upgrade_failure_preserves_query_encoder(api, monkeypatch, tmp_path):
    from app.bootstrap import initialize
    from app.config import settings

    old = api.get("documents", "admin")["index"]
    monkeypatch.setattr(settings, "embedding_backend", "bge-m3")
    monkeypatch.setattr(settings, "bge_dir", tmp_path)
    initialize()
    assert api.get("documents", "admin")["index"] == old
    result = api.post("rag/ask", {"question": "洱海环湖", "mode": "vector"})
    assert result["citations"] and not result["note"]


def test_real_semantic_retrieval(api, monkeypatch):
    from app.bootstrap import initialize
    from app.config import settings

    if not (settings.bge_dir / "model_int8.onnx").is_file():
        pytest.skip("运行 scripts/install_bge.py 后复验本地语义检索")
    monkeypatch.setattr(settings, "embedding_backend", "bge-m3")
    initialize()
    index = api.get("documents", "admin")["index"]
    assert index["embedding"].startswith("bge-m3-")
    assert len(store.vectors(["寄放箱包"])[0]) == 1024
    for query, heading in [("寄放箱包", "行李寄存"), ("离开宾馆最迟何时交还钥匙", "入住与退房时间")]:
        result = api.chat(query)
        assert heading in result["citations"][0]["heading_path"]
    assert not api.post("rag/ask", {"question": "水星公转周期"})["citations"]
    local = api.post("rag/ask", {"question": "丽江 寄放箱包", "city": "丽江"})
    assert "行李寄存" in local["citations"][0]["heading_path"]
    initialize()
    assert api.get("documents", "admin")["index"] == index
