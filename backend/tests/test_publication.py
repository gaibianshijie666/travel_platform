"""索引准备阶段不占用业务写锁，最终切换仍需核验权限和索引代次。"""

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import select

from app.bootstrap import initialize
from app.core.common import BusinessError
from app.core.db import SessionLocal, transaction
from app.core.permissions import PermissionDenied
from app.engines.rag import engine, store
from app.models import Document, KnowledgeIndex, User


def test_preparation_allows_writes_and_rechecks_access(api, monkeypatch):
    pending = threading.Event()
    resume = threading.Event()
    original = store.vectors
    admin = api.get("auth/me", "admin")["id"]
    generation = api.get("documents", "admin")["index"]["generation"]

    def blocked(texts):
        pending.set()
        assert resume.wait(8)
        return original(texts)

    monkeypatch.setattr(store, "vectors", blocked)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(engine.publish, admin, {"name": "新手记", "body": "雨天备选景点"})
        try:
            assert pending.wait(5)
            with pytest.raises(BusinessError, match="正在更新"):
                engine.publish()
            with transaction() as db:
                db.get(User, admin).is_active = False
        finally:
            resume.set()
        with pytest.raises(PermissionDenied):
            future.result()
    with SessionLocal() as db:
        assert db.get(KnowledgeIndex, 1).generation == generation
        assert not db.scalar(select(Document.id).where(Document.name == "新手记"))


def test_preparation_cannot_overwrite_later_generation(api, monkeypatch):
    original = engine._prepare

    def competing(*args):
        result = original(*args)
        with transaction() as db:
            db.get(KnowledgeIndex, 1).generation = "newer"
        return result

    monkeypatch.setattr(engine, "_prepare", competing)
    with pytest.raises(BusinessError, match="其他实例"):
        engine.publish(upload={"name": "冲突", "body": "晚到的请求"})
    with SessionLocal() as db:
        assert db.get(KnowledgeIndex, 1).generation == "newer"
        assert not db.scalar(select(Document.id).where(Document.name == "冲突"))


def test_mode_uses_published_model_and_missing_file_hint(api, monkeypatch, tmp_path):
    from app.config import settings

    def label():
        return api.client.get("/api/auth/mode").json()["embedding"]

    assert "768" in label()
    with transaction() as db:
        db.get(KnowledgeIndex, 1).embedding = store.BGE_MODEL
    monkeypatch.setattr(settings, "bge_dir", tmp_path)
    assert "权重缺失" in label()
    for name in ("model_int8.onnx", "tokenizer.json"):
        (tmp_path / name).touch()
    assert "1024" in label()


def test_existing_database_does_not_reseed_guides_or_orders(api):
    before = api.get("documents", "admin")
    existing = api.get("business/orders", "operator")["total"]
    initialize(expanded=True)
    current = api.get("documents", "admin")
    assert current["total"] == before["total"] and current["index"] == before["index"]
    assert api.get("business/orders", "operator")["total"] == existing
