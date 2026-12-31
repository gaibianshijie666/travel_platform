"""本机演示、MySQL 和模型配置。相对路径以 backend 为根。"""

import secrets
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", env_file_encoding="utf-8", extra="ignore")

    data_dir: Path = ROOT / "data"
    database_url: str = ""
    database_url_readonly: str = ""
    demo_enabled: bool | None = None
    jwt_secret: str = Field(default_factory=lambda: secrets.token_urlsafe(48), min_length=32)
    jwt_expire_minutes: int = Field(default=720, ge=1)
    readonly_query_timeout: int = Field(default=5, ge=1, le=30)
    llm_api_key: str = Field(default="", repr=False)
    llm_base_url: Literal["https://api.deepseek.com"] = "https://api.deepseek.com"
    llm_model: Literal["deepseek-flash", "deepseek-v4-pro"] = "deepseek-flash"
    vector_store: Literal["chroma", "sql"] = "chroma"
    embedding_backend: Literal["auto", "features", "bge-m3"] = "auto"
    allow_registration: bool = True
    # 本版仅允许模拟支付。误配为真实渠道时拒绝启动，防止误扣款。
    payment_mode: Literal["demo"] = "demo"
    payment_channels: str = ""
    wx_mch_id: str = ""
    wx_app_id: str = ""
    wx_cert_serial: str = ""
    wx_api_v3_key: str = Field(default="", repr=False)
    wx_public_key_id: str = ""
    wx_private_key_file: str = ""
    wx_public_key_file: str = ""
    wx_notify_url: str = ""
    alipay_app_id: str = ""
    alipay_private_key_file: str = ""
    alipay_public_key_file: str = ""
    alipay_notify_url: str = ""
    alipay_sandbox: bool = True
    sms_enabled: bool = False
    sms_sign: str = ""
    sms_template: str = ""
    sms_access_id: str = Field(default="", repr=False)
    sms_access_secret: str = Field(default="", repr=False)
    service_notice: str = ""
    model_enabled: bool = True
    web_enabled: bool = True
    model_timeout: int = 20
    reranker_backend: Literal["auto", "off", "bge-base"] = "auto"
    reranker_dir: Path = ROOT.parent / ".local" / "bge-reranker-base"
    routing_url: str = "https://router.project-osrm.org"
    bge_dir: Path = ROOT.parent / ".local" / "bge-m3"

    @property
    def model_available(self) -> bool:
        return self.model_enabled and bool(self.llm_api_key)

    def model_post_init(self, __context: object) -> None:
        self.reranker_dir = (ROOT / self.reranker_dir).resolve()
        self.bge_dir = (ROOT / self.bge_dir).resolve()
        if self.embedding_backend == "auto":
            ready = all((self.bge_dir / f).is_file() for f in ("model_int8.onnx", "tokenizer.json"))
            self.embedding_backend = "bge-m3" if ready else "features"
        self.data_dir = (ROOT / self.data_dir).resolve()
        default_db = not self.database_url
        if default_db:
            self.database_url = f"sqlite:///{(self.data_dir / 'travel.sqlite3').as_posix()}"
        if self.demo_enabled is None:
            self.demo_enabled = default_db
        if self.database_url.startswith("sqlite"):
            self.database_url_readonly = self.database_url
        elif not self.database_url.startswith("mysql+pymysql://"):
            raise ValueError("请使用 SQLite 或 MySQL 8。")
        elif not self.database_url_readonly or self.database_url_readonly == self.database_url:
            raise ValueError("MySQL 必须配置独立的问数只读账号。")


settings = Settings()
