"""临时回环服务。仅本机 SQLite 样例，关闭在线模型、短信、真实支付。"""

import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from threading import Thread

import uvicorn

MOBILE = Path(__file__).resolve().parents[1]
BACK = MOBILE.parent / "backend"
sys.path.insert(0, str(BACK))

if __name__ == "__main__":
    with (
        tempfile.TemporaryDirectory(prefix="xingyu-mobile-") as tmp,
        socket.socket() as sock,
    ):
        sock.bind(("127.0.0.1", 18849))
        os.environ.update(
            DATA_DIR=tmp,
            DATABASE_URL="",
            DATABASE_URL_READONLY="",
            DEMO_ENABLED="true",
            LLM_API_KEY="",
            MODEL_ENABLED="false",
            WEB_ENABLED="false",
            SMS_ENABLED="false",
            PAYMENT_MODE="demo",
            PAYMENT_CHANNELS="",
            ALLOW_REGISTRATION="true",
            VECTOR_STORE="sql",
            EMBEDDING_BACKEND="features",
            RERANKER_BACKEND="off",
            JWT_SECRET=secrets.token_hex(48),
        )
        from app.config import settings
        from app.core.db import engine, readonly_engine
        from app.main import app

        if (
            settings.llm_api_key
            or settings.payment_mode != "demo"
            or settings.sms_enabled
            or Path(engine.url.database).resolve().parent != Path(tmp).resolve()
        ):
            raise SystemExit("未能隔离测试环境")
        if not (MOBILE / "dist/build/h5/index.html").is_file():
            raise SystemExit("请先运行 npm run build 生成 H5")
        server = uvicorn.Server(
            uvicorn.Config(app, log_level="warning", access_log=False)
        )
        thread = Thread(target=server.run, kwargs={"sockets": [sock]})
        thread.start()
        try:
            deadline = time.monotonic() + 60
            while not server.started:
                if not thread.is_alive() or time.monotonic() >= deadline:
                    raise SystemExit("本机移动测试环境启动失败")
                time.sleep(0.1)
            subprocess.run(
                ["node", "tests/flows.mjs"], cwd=MOBILE, check=True, timeout=140
            )
        finally:
            server.should_exit = True
            thread.join()
            engine.dispose()
            readonly_engine.dispose()
