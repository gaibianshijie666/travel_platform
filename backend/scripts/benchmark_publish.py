"""在独立临时库测量一次新增文档和一次全量索引重建，不触碰用户数据。"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]


def run() -> None:
    from sqlalchemy import event

    from app.bootstrap import initialize
    from app.core.db import SessionLocal, engine
    from app.engines.rag import store
    from app.engines.rag.engine import publish
    from app.engines.rag.retriever import retrieve

    folder = Path(os.environ["DATA_DIR"]).resolve()
    if (
        not folder.name.startswith("xingyu-publish-")
        or any(folder.iterdir())
        or Path(engine.url.database).resolve().parent != folder
        or engine.dialect.name != "sqlite"
    ):
        raise RuntimeError("需要独立空库")
    initialize()
    times = []

    @event.listens_for(engine, "after_cursor_execute")
    def start(conn, cursor, statement, parameters, context, many):
        if statement == "BEGIN IMMEDIATE":
            conn.info["begin_publish"] = perf_counter()

    @event.listens_for(engine, "commit")
    def end(conn):
        stamp = conn.info.pop("begin_publish", None)
        if stamp is not None:
            times.append(round((perf_counter() - stamp) * 1000, 1))

    print(store.model_name(), flush=True)
    upload = {"name": "夜间巴士", "body": "# 夜间巴士\n## 停靠点\n夜间巴士在青藤路口停靠。"}
    for kind, payload in (("upload", upload), ("rebuild", None)):
        times.clear()
        before = perf_counter()
        result = publish(upload=payload)
        elapsed = round((perf_counter() - before) * 1000, 1)
        with SessionLocal() as db:
            items, note = retrieve(db, "夜间巴士停靠点", mode="vector")
            assert not note and any("青藤路口" in x["snippet"] for x in items)
        assert len(times) == 1
        print(
            json.dumps(
                dict(
                    operation=kind,
                    elapsed_ms=elapsed,
                    write_ms=times[0],
                    chunks=result["chunk_count"],
                    reused=result.get("reused_vectors", 0),
                )
            ),
            flush=True,
        )


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"]:
        sys.path.insert(0, str(ROOT))
        run()
    else:
        with tempfile.TemporaryDirectory(prefix="xingyu-publish-") as folder:
            env = dict(
                os.environ,
                DATA_DIR=folder,
                DATABASE_URL="",
                DATABASE_URL_READONLY="",
                LLM_API_KEY="",
                DEMO_ENABLED="true",
                VECTOR_STORE="chroma",
                EMBEDDING_BACKEND="bge-m3",
            )
            subprocess.run(
                [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "--worker"], env=env, check=True
            )
