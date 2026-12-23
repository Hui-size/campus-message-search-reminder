"""Runtime configuration and validation for the mock and persistent modes."""

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Mapping

from app.core.config import ROOT

SUPPORTED_MODES = {"mock", "sqlite", "mysql"}


def _positive_int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name, str(default)).strip()
    try:
        value = int(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} 必须是正整数") from exc
    if value <= 0:
        raise RuntimeError(f"{name} 必须是正整数")
    return value


@dataclass(frozen=True)
class Settings:
    mode: str
    database_url: str
    session_secret: str
    storage_dir: Path
    token_ttl_seconds: int = 7200
    rag_mode: str = "mock"

    def __post_init__(self):
        if self.rag_mode not in {"mock", "real"}:
            raise RuntimeError("RAG_MODE 必须是 mock 或 real")
        if self.rag_mode == "real" and self.mode == "mock":
            raise RuntimeError("真实向量索引需要持久化原文，请设置 APP_MODE=sqlite 或 mysql")

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "Settings":
        env = os.environ if environ is None else environ
        mode = env.get("APP_MODE", "mock").strip().lower()
        if mode not in SUPPORTED_MODES:
            raise RuntimeError(
                f"不支持的 APP_MODE={mode!r}；可选值：mock、sqlite、mysql"
            )
        database_url = env.get("DATABASE_URL", "").strip()
        secret = env.get("SESSION_SECRET", "").strip()
        storage = Path(
            env.get("STORAGE_DIR", str(ROOT / "backend" / "var" / "storage"))
        ).resolve()
        ttl = _positive_int(env, "TOKEN_TTL_SECONDS", 7200)
        rag_mode = env.get("RAG_MODE", "mock").strip().lower()
        if mode == "mock":
            return cls(mode, database_url, secret, storage, ttl, rag_mode)
        if not database_url:
            raise RuntimeError("持久模式必须配置 DATABASE_URL")
        if mode == "mysql" and not database_url.startswith("mysql+pymysql://"):
            raise RuntimeError("mysql 模式要求 mysql+pymysql:// 连接串")
        if mode == "sqlite" and not (
            database_url.startswith("sqlite+pysqlite:///")
            or database_url.startswith("sqlite:///")
        ):
            raise RuntimeError("sqlite 模式要求 sqlite+pysqlite:/// 文件连接串")
        if mode == "sqlite" and (
            database_url.rstrip("/").endswith(":memory:")
            or database_url.rstrip("/") in {"sqlite://", "sqlite+pysqlite://"}
        ):
            raise RuntimeError("sqlite 模式必须使用文件数据库，以保证重启验证有效")
        if len(secret.encode("utf8")) < 32:
            raise RuntimeError("SESSION_SECRET 至少需要 32 字节随机内容")
        return cls(mode, database_url, secret, storage, ttl, rag_mode)
