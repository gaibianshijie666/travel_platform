"""从允许清单生成可迁移交付包，永远不读取或打包 .env、运行数据、模型和聊天记录。"""

import argparse
import hashlib
import re
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
FILES = [
    ".gitignore",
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
    "tools": {".py", ".mjs", ".html"},
    "docs": {".md", ".json", ".html", ".png", ".txt", ".sql"},
}


def build(target: Path) -> None:
    files = [ROOT / name for name in FILES]
    for base, types in TREES.items():
        files.extend(
            sorted(
                p for p in (ROOT / base).rglob("*") if p.is_file() and p.suffix in types
            )
        )
    assert ROOT / "frontend/dist/index.html" in files
    blobs = {}
    for file in files:
        if (
            not file.resolve().is_relative_to(ROOT)
            or file.is_symlink()
            or file.name == ".env"
        ):
            raise RuntimeError(f"Unexpected file {file.name}")
        data = file.read_bytes()
        if re.search(rb"sk-[a-zA-Z0-9_\-]{21,}", data) or re.search(
            rb"(?m)^LLM_API_KEY=[^\r\n#\s]+", data
        ):
            raise RuntimeError(f"Credential check failed for {file.name}")
        blobs[file.relative_to(ROOT).as_posix()] = data
    target.parent.mkdir(exist_ok=True, parents=True)
    with ZipFile(target, "w", ZIP_DEFLATED, compresslevel=8) as package:
        for name, data in sorted(blobs.items()):
            package.writestr("travel_platform/" + name, data)
    with ZipFile(target) as package:
        assert package.testzip() is None
        assert len(package.namelist()) == len(blobs)
        assert not any(
            n.endswith("/.env") or "/data/" in n or "node_modules/" in n
            for n in package.namelist()
        )
    print(
        f"{len(blobs)} files, {target.stat().st_size} bytes, SHA256 {hashlib.sha256(target.read_bytes()).hexdigest()}"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output", type=Path, default=ROOT / "交付" / "行屿旅行-源码与演示.zip"
    )
    build(parser.parse_args().output)
