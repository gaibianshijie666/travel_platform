"""只初始化空演示库，已有数据不覆盖。"""

import logging

from sqlalchemy import inspect, select

from app.config import settings
from app.core.db import SessionLocal, engine, transaction
from app.engines.rag import guides, store
from app.engines.rag.engine import publish
from app.engines.rag.ingest import seed_documents
from app.fixtures import seed_accounts, seed_orders
from app.models import Base, KnowledgeIndex, User


def initialize(*, expanded: bool = False) -> None:
    if not settings.demo_enabled:
        raise RuntimeError("演示数据初始化需要在独立演示库中显式开启 DEMO_ENABLED。")
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    tables = set(inspect(engine).get_table_names())
    if tables and not {"knowledge_index", "chat_turn", "room"}.issubset(tables):
        raise RuntimeError("检测到非本项目的已有表，请指定全新的独立数据库。")
    Base.metadata.create_all(engine)
    with transaction() as db:
        if not db.scalar(select(User.id).limit(1)):
            seed_accounts(db)
            seed_documents(db)
            seed_orders(db, expanded=expanded)
    with SessionLocal() as db:
        index = db.get(KnowledgeIndex, 1)
        missing = guides.missing(db)
    if not index or not index.generation:
        publish(add_guides=True)
    elif missing or (index.embedding != store.model_name() and settings.embedding_backend == "bge-m3"):
        try:
            publish(add_guides=bool(missing))
        except Exception:
            logging.getLogger(__name__).exception("知识库升级失败，保留上一代索引")
