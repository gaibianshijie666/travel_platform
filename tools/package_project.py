"""从允许清单生成可迁移交付包，永远不读取或打包 .env、运行数据、模型和聊天记录。"""

import argparse
import hashlib
import re
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
FILES = [
    ".gitignore",
    ".dockerignore",
    "Dockerfile",
    "compose.yaml",
    "启动Docker演示.cmd",
    "停止Docker演示.cmd",
    "backend/requirements-linux.lock",
    ".ignore",
    "README.md",
    "start.py",
    "启动项目.cmd",
    "停止项目.cmd",
    "启动MySQL演示.cmd",
    "backend/.env.example",
    "backend/requirements.txt",
    "backend/requirements.lock",
    "backend/requirements-dev.txt",
    "backend/pyproject.toml",
    "backend/evaluation/questions.json",
    "mobile/.gitignore",
    "mobile/package.json",
    "mobile/package-lock.json",
    "mobile/index.html",
    "mobile/vite.config.js",
    "mobile/README.md",
    "frontend/package.json",
    "frontend/package-lock.json",
    "frontend/index.html",
    "frontend/vite.config.js",
    "frontend/playwright.config.js",
    "frontend/.prettierrc.json",
    "frontend/docs/DESIGN.md",
    "frontend/public/erhai.png",
    "frontend/public/favicon.svg",
]
TREES = {
    "backend/app": {".py"},
    "backend/scripts": {".py"},
    "backend/tests": {".py"},
    "backend/seed_docs": {".md"},
    "frontend/src": {".vue", ".js", ".css"},
    "frontend/dist": {".html", ".css", ".js", ".svg", ".png"},
    "frontend/tests": {".js"},
    "mobile/dist/build/h5": {".js", ".css", ".html", ".png", ".svg", ".woff", ".woff2", ".ttf"},
    "mobile/src": {".js", ".vue", ".json", ".css", ".png", ".svg"},
    "mobile/tests": {".mjs", ".js", ".py"},
    "tools": {".py", ".mjs", ".html"},
    "docs": {".md", ".json", ".html", ".png", ".txt", ".sql"},
}


def build(target: Path) -> None:
    files = [ROOT / name for name in FILES]
    for base, types in TREES.items():
        files.extend(sorted(p for p in (ROOT / base).rglob("*") if p.is_file() and p.suffix in types))
    if ROOT / "frontend/dist/index.html" not in files:
        raise RuntimeError("请先构建前端")
    blobs = {}
    for file in files:
        relative = file.relative_to(ROOT)
        if (
            any(mark in relative.as_posix() for mark in ("开题", "论文", "答辩"))
            or any(
                part in {"data", ".local", ".venv", "node_modules", "__pycache__", "test-results"}
                for part in relative.parts
            )
            or (file.name.startswith(".env") and relative.as_posix() != "backend/.env.example")
            or file.name.endswith((".pem", ".key", ".sqlite", ".db", ".onnx"))
        ):
            raise RuntimeError(f"禁止打包本机文件或非项目资料 {relative}")
        if not file.resolve().is_relative_to(ROOT) or file.is_symlink() or file.name == ".env":
            raise RuntimeError(f"Unexpected file {file.name}")
        data = file.read_bytes()
        if re.search(
            rb"sk-[a-zA-Z0-9_\-]{21,}|gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,}|BEGIN [A-Z ]*PRIVATE KEY",
            data,
        ) or re.search(rb"(?m)^LLM_API_KEY=[^\r\n#\s]+", data):
            raise RuntimeError(f"Credential check failed for {file.name}")
        blobs[file.relative_to(ROOT).as_posix()] = data
    for url in re.findall(rb'(?:href|src)="(/[^"]+)"', blobs["frontend/dist/index.html"]):
        if "frontend/dist" + url.decode("utf-8") not in blobs:
            raise RuntimeError(f"缺失前端资源 {url!r}")
    h5 = "mobile/dist/build/h5/index.html"
    if h5 not in blobs or b"/h5/assets/" not in blobs[h5]:
        raise RuntimeError("请先在 mobile 里执行 npm run build，确认 H5 发布路径为 /h5/")
    for url in re.findall(rb'(?:href|src)="(/h5/[^"]+)"', blobs[h5]):
        if "mobile/dist/build" + url.decode("utf-8") not in blobs:
            raise RuntimeError(f"缺失 H5 资源 {url!r}")
    if target.suffix.lower() != ".zip" or target.is_symlink():
        raise RuntimeError("请指定普通 ZIP 文件")
    target.parent.mkdir(exist_ok=True, parents=True)
    # 先验证临时产物，再原子替换；失败不会留下半个包或破坏上次交付。
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".pack-") as folder:
        candidate = Path(folder) / target.name
        with ZipFile(candidate, "w", ZIP_DEFLATED, compresslevel=8) as package:
            for name, data in sorted(blobs.items()):
                package.writestr("travel_platform/" + name, data)
        with ZipFile(candidate) as package:
            if package.testzip() or len(package.namelist()) != len(blobs):
                raise RuntimeError("交付包结构校验失败")
            for name, data in blobs.items():
                if package.read("travel_platform/" + name) != data:
                    raise RuntimeError(f"打包内容校验失败 {name}")
        candidate.replace(target)
    print(
        f"{len(blobs)} files, {target.stat().st_size} bytes, SHA256 {hashlib.sha256(target.read_bytes()).hexdigest()}"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "交付" / "行屿旅行-源码与演示.zip")
    build(parser.parse_args().output)
