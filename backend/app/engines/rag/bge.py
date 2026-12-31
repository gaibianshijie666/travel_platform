"""本地 BGE-M3 稠密向量，CPU INT8，CLS 池化和 L2 归一化。"""

from functools import lru_cache
from pathlib import Path
from threading import Lock

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

_lock = Lock()


@lru_cache(maxsize=1)
def _load(directory: Path):
    tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
    if hasattr(tokenizer, "compile"):
        tokenizer = tokenizer.compile()
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 4
    opts.enable_cpu_mem_arena = False
    session = ort.InferenceSession(
        str(directory / "model_int8.onnx"), sess_options=opts, providers=["CPUExecutionProvider"]
    )
    return tokenizer, session


def encode(directory: Path, texts: list[str]) -> list[list[float]]:
    # 限制并发推理的峰值内存。长片段单独处理，避免把整批补齐到最长文本。
    result = []
    with _lock:
        tokenizer, session = _load(directory)
        rows = [tokenizer.encode(text).ids for text in texts]
        offset = 0
        while offset < len(rows):
            batch = rows[offset : offset + 4]
            if max(map(len, batch)) > 256:
                batch = batch[:1]
            size = max(map(len, batch))
            if size > 2048:
                raise ValueError("知识片段过长，请缩短标题或正文")
            ids = np.full((len(batch), size), tokenizer.token_to_id("<pad>"), dtype=np.int64)
            mask = np.zeros_like(ids)
            for i, row in enumerate(batch):
                ids[i, : len(row)] = row
                mask[i, : len(row)] = 1
            hidden = session.run(["last_hidden_state"], {"input_ids": ids, "attention_mask": mask})[0]
            cls = hidden[:, 0, :]
            norms = np.linalg.norm(cls, axis=1, keepdims=True)
            if cls.shape != (len(batch), 1024) or not np.isfinite(norms).all() or (norms <= 0).any():
                raise ValueError("Invalid BGE-M3 embeddings")
            result.extend((cls / norms).tolist())
            offset += len(batch)
    return result
