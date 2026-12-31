"""FastAPI 应用。打包后由同一进程提供前端，开发时 Vite 代理 /api。"""

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import SQLAlchemyError

from app.api import (
    admin,
    askdata,
    auth,
    business,
    chat,
    console,
    documents,
    guest,
    inventory,
    merchants,
    payments,
    rag,
    routes,
    sms,
    stats,
    trips,
)
from app.bootstrap import initialize
from app.config import ROOT, settings
from app.core.common import BusinessError
from app.core.permissions import PermissionDenied
from app.orchestrator import history


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.payment_mode == "live" and settings.demo_enabled:
        raise RuntimeError("渠道支付不得使用演示库，请使用独立数据库并关闭演示模式。")
    if settings.demo_enabled:
        await asyncio.to_thread(initialize)
        await asyncio.to_thread(history.recover_stale)
    await asyncio.to_thread(console.load_options)
    stop = asyncio.Event()
    monitor = asyncio.create_task(payments.watch_payments(stop)) if settings.payment_mode == "live" else None
    try:
        yield
    finally:
        if monitor:
            stop.set()
            await monitor
        # 正在登记的会话可能派发新的处理任务，直到两类任务都完成才退出。
        while chat._jobs:
            await asyncio.gather(*tuple(chat._jobs), return_exceptions=True)


def create_app() -> FastAPI:
    app = FastAPI(title="行屿旅行 · 旅游智能助理平台", version="1.0.0", lifespan=lifespan)

    app.add_middleware(console.Metrics)
    app.include_router(console.router, prefix="/api")
    app.include_router(sms.router, prefix="/api")
    if settings.payment_mode == "live":
        app.include_router(payments.router, prefix="/api")

    @app.exception_handler(PermissionDenied)
    async def permission_denied(request: Request, exc: PermissionDenied) -> JSONResponse:
        return JSONResponse(status_code=403, content={"detail": str(exc)})

    @app.exception_handler(BusinessError)
    async def invalid_business(request: Request, exc: BusinessError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": "请求参数无效，请检查日期、金额与必填项。"})

    @app.exception_handler(SQLAlchemyError)
    async def database_failure(request: Request, exc: SQLAlchemyError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": "数据服务暂不可用，请刷新查看上次请求的状态。"})

    @app.get("/api/health", tags=["服务"])
    def health() -> dict:
        return {"status": "ok", "app": "xingyu-travel"}

    for module in (
        auth,
        chat,
        documents,
        rag,
        askdata,
        business,
        stats,
        admin,
        trips,
        routes,
        inventory,
        guest,
        merchants,
    ):
        app.include_router(module.router, prefix="/api")
    h5 = ROOT.parent / "mobile" / "dist" / "build" / "h5"
    if (h5 / "index.html").is_file():
        app.mount("/h5", StaticFiles(directory=h5, html=True), name="h5")
    dist = ROOT.parent / "frontend" / "dist"
    if (dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=dist, html=True), name="web")
    return app


app = create_app()
