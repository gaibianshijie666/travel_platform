"""索引按代记录编码器。查询使用发布时的模型，禁止跨模型比较。"""

import hashlib
import math
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.config import settings

BGE_MODEL = "bge-m3-int8-4de13258"

ALIASES = {
    "临时有事": "取消预订",
    "不去了": "取消预订",
    "不住了": "退订退款",
    "退房钱": "退款",
    "不收钱": "免费",
    "扣费": "手续费",
    "便宜房": "特价房",
    "打折房": "特价房",
    "带娃": "亲子",
    "小孩": "儿童",
    "吃什么": "美食",
    "游玩": "景点",
    "老人": "长辈老人",
    "几点能住": "入住时间",
    "几点走": "退房时间",
    "存包": "寄存行李",
    "打款": "退款到账",
}


def tokens(text: str) -> list[str]:
    result = []
    for part in re.findall(r"[\u3400-\u9fff]+|[a-z0-9]+", text.lower()):
        if part.isascii():
            result.append(part[:48])
        elif len(part) > 1:
            result.extend(part[i : i + 2] for i in range(len(part) - 1))
        elif part in "退款住店":
            result.append(part)
    return result


def feature_vector(text: str) -> list[float]:
    """无需下载模型的离线基线，显式同义词加字词特征，不冒充语义大模型。"""
    for phrase, normalized in ALIASES.items():
        text = text.replace(phrase, normalized)
    vec = [0.0] * 768
    for token in tokens(text) + re.findall(r"[\u3400-\u9fff]", text):
        h = int.from_bytes(hashlib.blake2s(token.encode(), digest_size=4).digest())
        vec[h % len(vec)] += (1 if h & (1 << 31) else -1) * (0.34 if len(token) == 1 else 1)
    norm = math.sqrt(sum(x * x for x in vec))
    if not norm:
        vec[0] = 1.0
        return vec
    return [round(x / norm, 7) for x in vec]


def model_name() -> str:
    if settings.embedding_backend == "bge-m3":
        return BGE_MODEL
    return "zh-features-v1"


def vectors(texts: list[str], model: str | None = None) -> list[list[float]]:
    model = model or model_name()
    if model == "zh-features-v1":
        encoded = [feature_vector(t) for t in texts]
    elif model == BGE_MODEL:
        from app.engines.rag.bge import encode

        encoded = encode(settings.bge_dir, texts)
    else:
        raise ValueError("Unknown embedding model")
    if len(encoded) != len(texts) or not all(v and all(math.isfinite(x) for x in v) for v in encoded):
        raise ValueError("Invalid embedding batch")
    return encoded


@lru_cache(maxsize=4)
def client(path: Path) -> Any:
    import chromadb
    from chromadb.config import Settings

    return chromadb.PersistentClient(path=str(path), settings=Settings(anonymized_telemetry=False))


def collection(generation: str, *, create: bool = False) -> Any:
    store = client(settings.data_dir / "chroma")
    if create:
        return store.create_collection(
            name=f"travel_{generation}", metadata={"hnsw:space": "cosine"}, embedding_function=None
        )
    return store.get_collection(name=f"travel_{generation}", embedding_function=None)


def discard(generation: str) -> None:
    client(settings.data_dir / "chroma").delete_collection(name=f"travel_{generation}")
