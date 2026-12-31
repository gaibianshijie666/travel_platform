"""本机 BGE-Reranker-Base 双文本交叉编码。只处理已筛选的候选，不负责授权。"""

import hashlib
import json
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path
from threading import Lock

from app.config import settings
from app.engines.rag.store import BGE_MODEL

MODEL = "bge-reranker-base-int8-280bcc27"
CANDIDATES = 8
_lock = Lock()
_cache: OrderedDict[bytes, tuple[float, ...]] = OrderedDict()


def enabled(embedding: str) -> bool:
    if settings.reranker_backend != "auto":
        return settings.reranker_backend == "bge-base"
    return embedding == BGE_MODEL and all(
        (settings.reranker_dir / name).is_file() for name in ("model_int8.onnx", "tokenizer.json")
    )


@lru_cache(maxsize=1)
def _load(directory: Path):
    import onnxruntime as ort
    import tokenizers

    tokenizer = tokenizers.Tokenizer.from_file(str(directory / "tokenizer.json"))
    if hasattr(tokenizer, "compile"):
        tokenizer.truncation = tokenizers.Truncation(max_length=512)
        tokenizer = tokenizer.compile()

        def pair(q, text):
            return tokenizer.encode((q, text)).ids
    else:
        tokenizer.enable_truncation(max_length=512)

        def pair(q, text):
            return tokenizer.encode(q, text).ids

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 4
    opts.enable_cpu_mem_arena = False
    session = ort.InferenceSession(
        str(directory / "model_int8.onnx"), sess_options=opts, providers=["CPUExecutionProvider"]
    )
    return session, pair, tokenizer.token_to_id("<pad>")


def scores(query: str, passages: list[str]) -> tuple[float, ...]:
    """输出原始相关性 logits。哈希键含本轮问题、候选全文及顺序，缓存不存原文。"""
    import numpy as np

    if not 0 < len(passages) <= CANDIDATES:
        raise ValueError("Invalid number of candidates")
    with _lock:
        session, pair, pad = _load(settings.reranker_dir)
        key = hashlib.sha256(
            json.dumps([MODEL, str(settings.reranker_dir), query, passages], ensure_ascii=False).encode()
        ).digest()
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
        rows = [pair(query, p) for p in passages]
        result = []
        # 限制每批至四对，长片段单独执行以降低 CPU 内存峰值。
        while rows:
            batch = rows[:4]
            if max(map(len, batch)) > 256:
                batch = batch[:1]
            rows = rows[len(batch) :]
            width = max(map(len, batch))
            ids = np.full((len(batch), width), pad, dtype=np.int64)
            mask = np.zeros_like(ids)
            for i, row in enumerate(batch):
                ids[i, : len(row)] = row
                mask[i, : len(row)] = 1
            logits = session.run(["logits"], {"input_ids": ids, "attention_mask": mask})[0]
            if logits.shape != (len(batch), 1) or not np.isfinite(logits).all():
                raise ValueError("Invalid reranker result")
            result.extend(logits[:, 0].tolist())
        _cache[key] = tuple(result)
        if len(_cache) > 128:
            _cache.popitem(last=False)
        return _cache[key]
