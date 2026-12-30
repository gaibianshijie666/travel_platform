"""独立的读写、指标只读连接。SQLite 在事务开头取得写锁，MySQL 使用行锁。"""

import time
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings


class Base(DeclarativeBase):
    pass


def _engine(url: str, *, readonly: bool = False) -> Engine:
    if make_url(url).get_backend_name() == "sqlite":
        result = create_engine(url, connect_args={"check_same_thread": False, "timeout": 15})

        @event.listens_for(result, "connect")
        def configure(connection, _record) -> None:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA busy_timeout=15000")
            if readonly:
                connection.execute("PRAGMA query_only=ON")
            else:
                connection.execute("PRAGMA journal_mode=WAL")

        if readonly:

            @event.listens_for(result, "checkout")
            def deadline(connection, _record, _proxy) -> None:
                end = time.monotonic() + settings.readonly_query_timeout
                connection.set_progress_handler(lambda: int(time.monotonic() > end), 1000)

        return result

    if readonly:
        write_url, read_url = make_url(settings.database_url), make_url(url)
        if (write_url.host, write_url.port, write_url.database) != (
            read_url.host,
            read_url.port,
            read_url.database,
        ):
            raise ValueError("问数连接必须指向同一个演示库。")
        if read_url.username in {None, "root", write_url.username}:
            raise ValueError("请提供独立的低权限只读账号。")
    return create_engine(
        url,
        pool_pre_ping=True,
        pool_recycle=1800,
        isolation_level="READ COMMITTED",
        connect_args={"read_timeout": settings.readonly_query_timeout} if readonly else {},
    )


engine = _engine(settings.database_url)
readonly_engine = _engine(settings.database_url_readonly, readonly=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
readonly_session_factory = sessionmaker(bind=readonly_engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    with SessionLocal() as db:
        yield db


@contextmanager
def transaction() -> Iterator[Session]:
    with SessionLocal.begin() as db:
        if db.get_bind().dialect.name == "sqlite":
            db.execute(text("BEGIN IMMEDIATE"))
        yield db


@contextmanager
def reporting() -> Iterator[Session]:
    with readonly_session_factory() as db:
        if db.get_bind().dialect.name == "mysql":
            db.execute(text(f"SET SESSION MAX_EXECUTION_TIME={settings.readonly_query_timeout * 1000}"))
            db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
            db.execute(text("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY"))
        else:
            db.execute(text("BEGIN"))
        yield db
