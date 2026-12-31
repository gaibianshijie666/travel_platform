"""固定业务时钟和数据，在全新临时目录运行开题报告中的三组实验。"""

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
QUESTIONS = ROOT / "evaluation" / "questions.json"
RESULT = ROOT.parent / "docs" / "evaluation.json"


class Frozen(datetime):
    @classmethod
    def now(cls, tz=None):
        stamp = datetime(2026, 12, 28, 4, 0, 0, tzinfo=UTC)
        return stamp.astimezone(tz) if tz else stamp.replace(tzinfo=None)


def run(folder: Path, *, semantic: bool = False) -> dict:
    os.environ.update(
        DATA_DIR=str(folder),
        DATABASE_URL="",
        DATABASE_URL_READONLY="",
        PAYMENT_MODE="demo",
        SMS_ENABLED="false",
        LLM_API_KEY="",
        DEMO_ENABLED="true",
        VECTOR_STORE="chroma",
    )
    if semantic:
        os.environ.update(EMBEDDING_BACKEND="bge-m3", RERANKER_BACKEND="bge-base")
    from sqlalchemy import func, select, text

    from app.bootstrap import initialize
    from app.config import settings
    from app.core import common
    from app.core.db import SessionLocal, engine, readonly_engine, transaction
    from app.engines.biz import engine as actions
    from app.engines.nl2sql.generator import answer_data
    from app.engines.rag import rerank, store
    from app.engines.rag.answer import answer_question
    from app.engines.rag.retriever import retrieve
    from app.models import AuditLog, Chunk, Document, OrderRefund, TravelOrder, User

    if settings.llm_api_key or any(
        e.dialect.name != "sqlite" or Path(e.url.database).resolve() != folder / "travel.sqlite3"
        for e in (engine, readonly_engine)
    ):
        raise RuntimeError("评测必须使用隔离的本机数据库并禁用在线模型。")
    with patch.object(common, "datetime", Frozen):
        use_rerank = rerank.enabled(store.model_name())
        print(
            f"初始化临时库，向量模型 {store.model_name()}，精排 {rerank.MODEL if use_rerank else 'off'}",
            flush=True,
        )
        initialize(expanded=True)
        questions = json.loads(QUESTIONS.read_text(encoding="utf-8"))
        out = {
            "frozen_time": "2026-12-28 12:00:00 +08:00",
            "seed": 921,
            "model": "no language model",
            "embedding": store.model_name(),
            "vector_store": "ChromaDB",
            "rrf_k": 60,
            "bm25": {"k1": 1.2, "b": 0.75, "title_weight": 3, "tf_cap": 8},
            "recall_per_channel": 12,
            "reranker": rerank.MODEL if use_rerank else None,
            "rerank_candidates": rerank.CANDIDATES if use_rerank else 0,
            "query_sha256": hashlib.sha256(QUESTIONS.read_bytes()).hexdigest(),
            "retrieval": [],
            "claims": [],
            "reports": [],
            "confirmations": [],
        }
        modes = ["keyword", "vector", "fusion", "hybrid"]
        with SessionLocal() as db:
            documents = list(db.scalars(select(Document).order_by(Document.id)))
            out["documents"] = len(documents)
            out["chunks"] = db.scalar(select(func.count(Chunk.id)))
            out["orders"] = db.scalar(select(func.count(TravelOrder.id)))
            out["documents_sha256"] = hashlib.sha256(
                "".join(d.file_hash for d in documents).encode()
            ).hexdigest()
            for i, (question, city, kind, expected) in enumerate(questions["retrieval"], 1):
                row = {"question": question, "city": city, "room": kind, "target": expected}
                for mode in modes:
                    # 仅在单线程隔离进程内关掉精排，融合策略、文档快照及其他过滤条件不变。
                    backend = "off" if mode == "fusion" else settings.reranker_backend
                    with patch.object(settings, "reranker_backend", backend):
                        top, note = retrieve(
                            db,
                            question,
                            city=city,
                            hotel_id=1 if kind else None,
                            room_kind=kind,
                            mode="hybrid" if mode == "fusion" else mode,
                            top_k=3,
                        )
                    if note:
                        raise RuntimeError("检索发生降级，停止比较。")
                    if mode == "hybrid" and use_rerank and any(r["rerank_score"] is None for r in top):
                        raise RuntimeError("精排未对返回片段打分。")
                    titles = [x["heading_path"] for x in top]
                    row[mode] = {"top3": titles, "hit": expected in titles}
                    if mode == "hybrid" and use_rerank:
                        row[mode]["logits"] = [x["rerank_score"] for x in top]
                out["retrieval"].append(row)
                if i % 20 == 0:
                    print(f"完成检索 {i}/{len(questions['retrieval'])}", flush=True)
            print("开始核对引文、问数和业务确认。", flush=True)
            for question, kind, phrase, *area in questions["claims"]:
                result = answer_question(
                    db, question, hotel_id=1 if kind else None, room_kind=kind, city=area[0] if area else ""
                )
                if result.get("note"):
                    raise RuntimeError("引文核对发生降级，停止比较。")
                hits = [
                    c
                    for c in result["citations"]
                    if phrase in c["snippet"]
                    and f"[{c['index']}]" in result["answer"]
                    and phrase in result["answer"]
                ]
                out["claims"].append(
                    {
                        "question": question,
                        "phrase": phrase,
                        "supported": bool(hits),
                        "citation": hits[0]["heading_path"] if hits else "",
                    }
                )
            operator = db.scalar(select(User).where(User.username == "operator"))
            for question, sql in questions["reports"]:
                expected = db.scalar(text(sql))
                actual = answer_data(operator, question)
                out["reports"].append(
                    {
                        "question": question,
                        "expected": expected,
                        "actual": actual["total"],
                        "sql": actual["sql"],
                        "correct": actual["total"] == expected,
                    }
                )
            previous = answer_data(operator, "本月退款到账金额")
            follow = answer_data(operator, "按酒店分组呢", previous["plan"])
            rows = {r["hotel_id"]: r["value"] for r in follow["rows"]}
            golden = dict(
                db.execute(
                    text("""SELECT o.hotel_id,SUM(r.amount) FROM order_refund r
                JOIN travel_order o ON r.order_id=o.id WHERE r.status='refunded'
                AND r.processed_at >= '2026-12-01' AND r.processed_at < '2026-12-29' GROUP BY o.hotel_id""")
                ).all()
            )
            out["followup"] = {
                "matches": golden == rows,
                "sum": sum(rows.values()),
                "total": previous["total"],
                "hotel_rows": len(rows),
                "plan": follow["plan"],
            }
            uid = db.scalar(select(User.id).where(User.username == "traveler"))
            order_id = db.scalar(select(TravelOrder.id).where(TravelOrder.order_no == "XY1001"))
        out["top3_hits"] = {m: sum(row[m]["hit"] for row in out["retrieval"]) for m in modes}
        out["top1_hits"] = {
            m: sum(row[m]["top3"][:1] == [row["target"]] for row in out["retrieval"]) for m in modes
        }
        out["rerank_effect"] = {
            key: sum((row["fusion"]["hit"], row["hybrid"]["hit"]) == pair for row in out["retrieval"])
            for key, pair in {
                "gained": (False, True),
                "lost": (True, False),
                "unchanged_hit": (True, True),
                "unchanged_miss": (False, False),
            }.items()
        }
        out["supported"] = sum(row["supported"] for row in out["claims"])
        out["correct"] = sum(row["correct"] for row in out["reports"])
        engine.dispose()
        readonly_engine.dispose()
        memory = sqlite3.connect(":memory:")
        original = sqlite3.connect(engine.url.database)
        original.backup(memory)
        original.close()
        for case in ("normal", "status_changed", "duplicate", "rejected", "unauthorized"):
            engine.dispose()
            dbcopy = sqlite3.connect(engine.url.database)
            memory.backup(dbcopy)
            dbcopy.close()
            card = actions.prepare(uid, "cancel_order", order_id=order_id)
            with SessionLocal() as db:
                assert db.get(TravelOrder, order_id).status == "paid"
                bad_uid = db.scalar(select(User.id).where(User.username == "guest"))
            if case == "status_changed":
                with transaction() as db:
                    db.get(TravelOrder, order_id).status = "completed"
            if case == "unauthorized":
                from app.core.permissions import PermissionDenied

                try:
                    actions.confirm(bad_uid, card["action_id"], "confirm")
                    result = {"status": "unexpected"}
                except PermissionDenied:
                    result = {"status": "denied"}
            else:
                result = actions.confirm(uid, card["action_id"], "reject" if case == "rejected" else "confirm")
            if case == "duplicate":
                replay = actions.confirm(uid, card["action_id"], "confirm")
                assert replay["replayed"] and replay["result"] == result["result"]
            with SessionLocal() as db:
                status = db.get(TravelOrder, order_id).status
                count = db.scalar(select(func.count(OrderRefund.id)).where(OrderRefund.order_id == order_id))
                logs = list(
                    db.scalars(
                        select(AuditLog.action)
                        .where(AuditLog.action_id == card["action_id"])
                        .order_by(AuditLog.id)
                    )
                )
                out["confirmations"].append(
                    {
                        "case": case,
                        "status": status,
                        "result": result["status"],
                        "refunds": count,
                        "events": logs,
                    }
                )
        memory.close()
        engine.dispose()
        return out


if __name__ == "__main__":
    if "--isolated-worker" in sys.argv:
        root = Path(sys.argv[-1]).resolve()
        if not root.name.startswith("xingyu-eval-") or any(root.iterdir()):
            raise SystemExit("Only an empty evaluation directory is accepted")
        report = run(root, semantic="--semantic" in sys.argv)
        (root / "result.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    else:
        with tempfile.TemporaryDirectory(prefix="xingyu-eval-") as tmp:
            flags = ["--semantic"] if "--semantic" in sys.argv else []
            subprocess.run(
                [sys.executable, "-X", "utf8", __file__, "--isolated-worker", *flags, tmp], cwd=ROOT, check=True
            )
            data = (Path(tmp) / "result.json").read_text(encoding="utf-8")
            RESULT.parent.mkdir(exist_ok=True)
            RESULT.write_text(data, encoding="utf-8")
            summary = json.loads(data)
            for field in (
                "top3_hits",
                "top1_hits",
                "rerank_effect",
                "supported",
                "correct",
                "followup",
                "confirmations",
            ):
                print(field, summary[field])
            for row in summary["retrieval"]:
                if not row["hybrid"]["hit"]:
                    print("Hybrid miss:", row["question"], row["hybrid"]["top3"])
