"""独立的读写、指标只读连接。SQLite 在事务开头取得写锁，MySQL 使用行锁。"""

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import TimeoutError as DBTimeout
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


# SQLite 每次只能有一个写者。先排队再领取连接，减少大量 BEGIN IMMEDIATE 同时退避。
# 这里只协调本进程；跨进程互斥与原子提交仍由数据库保证，MySQL 继续使用行锁。
_sqlite_writer = threading.Lock()


@contextmanager
def transaction() -> Iterator[Session]:
    sqlite = engine.dialect.name == "sqlite"
    if sqlite and not _sqlite_writer.acquire(timeout=15):
        raise DBTimeout("SQLite writer queue timed out")
    try:
        with SessionLocal.begin() as db:
            if sqlite:
                db.execute(text("BEGIN IMMEDIATE"))
            yield db
    finally:
        if sqlite:
            _sqlite_writer.release()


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
