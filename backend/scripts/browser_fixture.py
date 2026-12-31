"""Playwright 自用服务。进程内覆盖配置，隔离开发数据和真实 API 费用。"""

import os
import sys
import tempfile
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

if __name__ == "__main__":
    if not (ROOT.parent / "frontend" / "dist" / "index.html").is_file():
        raise SystemExit("Run npm run build first.")
    with tempfile.TemporaryDirectory(prefix="travel-browser-") as data:
        os.environ.update(
            DATA_DIR=data,
            DEMO_ENABLED="true",
            DATABASE_URL="",
            DATABASE_URL_READONLY="",
            PAYMENT_MODE="demo",
            SMS_ENABLED="false",
            LLM_API_KEY="",
            VECTOR_STORE="sql",
            EMBEDDING_BACKEND="features",
        )
        from app.core.db import engine, readonly_engine
        from app.main import app

        try:
            uvicorn.run(app, host="127.0.0.1", port=18839, access_log=False)
        finally:
            engine.dispose()
            readonly_engine.dispose()
