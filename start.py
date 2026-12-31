"""Windows 双击入口与跨平台 CLI。只在本项目下创建依赖，服务只绑定回环地址。"""

import argparse
import importlib.metadata
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
BACK = ROOT / "backend"
WEB = ROOT / "frontend"
PY = BACK / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
LOCK = BACK / "requirements.lock"


def ensure_python() -> None:
    if sys.version_info < (3, 12):
        raise SystemExit("需要 Python 3.12 或更新版本，建议安装 Python 3.12。")
    if not PY.is_file():
        subprocess.run([sys.executable, "-m", "venv", str(BACK / ".venv")], check=True)
    if Path(sys.executable).absolute() != PY.absolute():
        raise SystemExit(subprocess.call([str(PY), "-X", "utf8", str(ROOT / "start.py"), *sys.argv[1:]]))
    missing = []
    for line in LOCK.read_text(encoding="utf-8").splitlines():
        if "==" not in line or line.startswith(("#", " ")):
            continue
        name, version = line.split("==", 1)
        try:
            actual = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            actual = ""
        if actual != version:
            missing.append(name)
    if missing:
        print("正在为本项目安装后端依赖，第一次启动需要联网。", flush=True)
        source = LOCK if os.name == "nt" and sys.version_info[:2] == (3, 12) else BACK / "requirements.txt"
        if shutil.which("uv"):
            subprocess.run(["uv", "pip", "install", "--python", str(PY), "-r", str(source)], check=True)
        else:
            subprocess.run([str(PY), "-m", "ensurepip"], check=True)
            subprocess.run([str(PY), "-m", "pip", "install", "-r", str(source)], check=True)


def ensure_web(rebuild: bool) -> None:
    mobile = ROOT / "mobile"
    for directory, output in ((WEB, "dist/index.html"), (mobile, "dist/build/h5/index.html")):
        if not rebuild and (directory / output).is_file():
            continue
        npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
        if not npm:
            raise SystemExit("找不到 npm。请安装 Node.js 后重试，或使用包含桌面和 H5 构建产物的交付包。")
        print(f"正在构建 {directory.name}，首次需要联网…", flush=True)
        if not (directory / "node_modules" / "vite").is_dir():
            subprocess.run([npm, "ci", "--no-audit", "--no-fund"], cwd=directory, check=True)
        subprocess.run([npm, "run", "build"], cwd=directory, check=True)


def is_ready(url: str) -> bool:
    import json

    try:
        with urlopen(url + "api/health", timeout=1) as response:
            return json.load(response).get("app") == "xingyu-travel"
    except (OSError, ValueError, AttributeError):
        return False


def open_when_ready(url: str) -> None:
    for _ in range(360):  # 首次启动可能需要本地生成整套城市手册的语义向量。
        if is_ready(url):
            webbrowser.open(url)
            return
        time.sleep(0.5)


def service_marker(port: int) -> Path:
    path = ROOT / ".local" / f"service-{port}.state"
    if path.is_symlink() or not path.resolve().is_relative_to(ROOT):
        raise SystemExit("启动器状态文件不在项目内。")
    return path


def request_stop(port: int) -> None:
    """只给本目录的启动器发信号，不根据端口杀死其他进程。"""
    marker = service_marker(port)
    if not marker.is_file():
        print("未找到由本目录启动的服务。")
        return
    value = marker.read_text(encoding="ascii")
    if value.startswith("running-"):
        marker.write_text("stop-" + value[8:], encoding="ascii")
        print("已请求正常关闭服务。")


def serve(port: int) -> None:
    import uvicorn

    marker = service_marker(port)
    marker.parent.mkdir(exist_ok=True)
    ident = f"{os.getpid()}-{time.time_ns()}"
    marker.write_text("running-" + ident, encoding="ascii")
    server = uvicorn.Server(uvicorn.Config("app.main:app", host="127.0.0.1", port=port, access_log=False))
    finished = threading.Event()

    def listen() -> None:
        while not finished.wait(0.7):
            try:
                if marker.read_text(encoding="ascii") == "stop-" + ident:
                    server.should_exit = True
                    return
            except OSError:
                continue

    threading.Thread(target=listen, daemon=True).start()
    try:
        server.run()
    finally:
        finished.set()
        if marker.is_file() and marker.read_text(encoding="ascii").endswith(ident):
            marker.unlink(missing_ok=True)


def self_check() -> None:
    """核对前端、授权、检索、看板，无需付费模型调用。"""
    from app.config import settings
    from app.core.db import engine
    from app.main import app
    from fastapi.testclient import TestClient

    if not settings.demo_enabled:
        raise SystemExit("自检只适用于独立的演示库。")
    with TestClient(app) as client:
        home = client.get("/")
        if home.status_code != 200 or "行屿旅行" not in home.text:
            raise SystemExit("前端构建缺失。")
        h5 = client.get("/h5/")
        if h5.status_code != 200 or "/h5/assets/" not in h5.text:
            raise SystemExit("手机网页版构建缺失。")
        if client.get("/api/auth/mode").json()["payment_mode"] != "demo":
            raise SystemExit("本次自检仅支持模拟支付。")
        profile = client.post("/api/auth/login", json={"username": "admin", "password": "travel123"})
        profile.raise_for_status()
        auth = {"Authorization": "Bearer " + profile.json()["access_token"]}
        for path in ("stats/overview", "documents", "business/orders", "admin/users"):
            client.get("/api/" + path, headers=auth).raise_for_status()
        answer = client.post(
            "/api/rag/ask", headers=auth, json={"question": "特价房能免费取消吗？", "room_kind": "special"}
        )
        answer.raise_for_status()
        if not answer.json()["citations"] or answer.json().get("note"):
            raise SystemExit("请核对知识库索引状态。")
        print(
            f"自检通过。前端、登录、{engine.dialect.name}、{settings.vector_store}、统计、订单及管理接口可用。"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="启动行屿旅行")
    parser.add_argument("--no-open", action="store_true", help="启动后不打开浏览器")
    parser.add_argument("--stop", action="store_true", help="请求本目录对应端口的服务正常退出")
    parser.add_argument("--port", type=int, default=8835)
    parser.add_argument("--rebuild", action="store_true", help="重新构建前端")
    parser.add_argument("--check", action="store_true", help="检测演示环境后退出，不调用模型")
    parser.add_argument(
        "--mysql-demo", action="store_true", help="在全新的临时 MySQL 8 上运行，退出后不保留数据"
    )
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        raise SystemExit("端口应介于 1024 至 65535。")
    if args.stop:
        request_stop(args.port)
        return
    url = f"http://127.0.0.1:{args.port}/"
    with socket.socket() as probe:
        if not args.check and probe.connect_ex(("127.0.0.1", args.port)) == 0:
            if not is_ready(url):
                raise SystemExit(f"端口 {args.port} 已被其他程序使用。可执行 python start.py --port 8836。")
            print(f"行屿旅行已启动，访问 {url}")
            if not args.no_open:
                webbrowser.open(url)
            return
    ensure_python()
    ensure_web(args.rebuild)
    sys.path.insert(0, str(BACK))
    if args.mysql_demo:
        from scripts.verify_mysql import isolated_mysql

        print("正在启动独立 MySQL 演示实例。退出本窗口后，本次演示数据不会保留。", flush=True)
        with tempfile.TemporaryDirectory(prefix="travel-isolated-") as tmp:
            with isolated_mysql(Path(tmp)) as env:
                # 初始化和验收不连接模型，交互服务沿用项目的后端配置。
                if "LLM_API_KEY" in os.environ:
                    env["LLM_API_KEY"] = os.environ["LLM_API_KEY"]
                else:
                    env.pop("LLM_API_KEY", None)
                sub = [str(PY), "-X", "utf8", str(ROOT / "start.py"), "--port", str(args.port)]
                if args.no_open:
                    sub.append("--no-open")
                if args.check:
                    sub.append("--check")
                try:
                    subprocess.run(sub, env=env, cwd=ROOT, check=True)
                except KeyboardInterrupt:
                    pass
        return
    if args.check:
        self_check()
        return
    from app.config import settings

    print("正在启动行屿旅行…", flush=True)
    print(f"访问 {url}　使用 Ctrl+C 停止。", flush=True)
    print(
        "DeepSeek V4.1 Flash，思考已关闭。" if settings.llm_api_key else "未配置密钥，使用规则演示。",
        flush=True,
    )
    if not args.no_open:
        threading.Thread(target=open_when_ready, args=(url,), daemon=True).start()
    serve(args.port)


if __name__ == "__main__":
    main()
