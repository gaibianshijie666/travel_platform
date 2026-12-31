"""显式下载并校验本地 BGE-M3 模型，不在启动或用户请求期间下载。"""

import hashlib
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

URL = "https://huggingface.co/Xenova/bge-m3/resolve/4de13258303883538bd53b696b452bf8099f0858/"
TARGET = Path(__file__).resolve().parents[2] / ".local" / "bge-m3"
FILES = {
    "tokenizer.json": (17082821, "6710678b12670bc442b99edc952c4d996ae309a7020c1fa0096dd245c2faf790"),
    "onnx/model_int8.onnx": (568456694, "a206e10e995aa2a833924bcd725ba5dd6c3425cd34bac3cf2b5677cd2a1c51d6"),
}


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def install(name, size, expected, *, url=URL, target=TARGET):
    dest = target / Path(name).name
    if dest.exists() and digest(dest) == expected:
        return
    chunk = 4 * 1024 * 1024
    parts = target / (dest.name + ".parts")
    parts.mkdir(exist_ok=True)

    def fetch(start):
        end = min(start + chunk, size) - 1
        path = parts / str(start)
        if path.exists() and path.stat().st_size == end - start + 1:
            return path
        for attempt in range(4):
            try:
                response = client.get(url + name, headers={"Range": f"bytes={start}-{end}"})
                response.raise_for_status()
                if response.headers.get("content-range") != f"bytes {start}-{end}/{size}":
                    raise ValueError("服务器返回的模型分段不匹配")
                path.write_bytes(response.content)
                return path
            except (httpx.HTTPError, ValueError):
                if attempt == 3:
                    raise RuntimeError(f"分段 {start} 下载失败，请重试") from None
                time.sleep(2**attempt)

    tmp = dest.with_suffix(".download")
    with httpx.Client(follow_redirects=True, timeout=60) as client, ThreadPoolExecutor(6) as pool:
        paths = list(pool.map(fetch, range(0, size, chunk)))
    with tmp.open("wb") as out:
        for path in paths:
            out.write(path.read_bytes())
    if digest(tmp) != expected:
        raise ValueError(f"{name} 校验失败，请清理 {parts} 后重试")
    tmp.replace(dest)
    for path in paths:
        path.unlink()
    parts.rmdir()
    print(dest.name, "verified", flush=True)


if __name__ == "__main__":
    TARGET.mkdir(parents=True, exist_ok=True)
    for name, spec in FILES.items():
        install(name, *spec)
    print("BGE-M3 已就绪。")
