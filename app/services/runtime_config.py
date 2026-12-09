"""运行时配置：数据库里的设置覆盖 .env，改完立即生效，不用重启。

为什么要这一层：`.env` 适合部署时定死的参数，但 API Key 这类东西
用户希望能在界面上直接改、改完马上能用。所以把白名单内的键存进
`app_settings` 表，启动时读出来覆盖 settings 对象。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import AppSetting
from app.services.embedding import reset_embedder

# 允许在界面上修改的键。不在这里的一律忽略。
MANAGED: dict[str, type] = {
    "api_base": str,
    "api_key": str,
    "chat_model": str,
    "embedding_provider": str,
    "embedding_model": str,
    "embedding_api_base": str,
    "embedding_api_key": str,
    "embedding_dim": int,
    "temperature": float,
    "rerank_enabled": bool,
    "rerank_provider": str,
    "rerank_model": str,
    "rerank_api_base": str,
    "rerank_api_key": str,
}


def _coerce(key: str, raw: str) -> Any:
    target = MANAGED[key]
    if target is int:
        return int(raw)
    if target is float:
        return float(raw)
    if target is bool:
        return str(raw).strip().lower() in ("1", "true", "yes", "on")
    return raw


def load_and_apply(db: Session) -> list[str]:
    """启动时把库里的设置覆盖到 settings 上，返回被覆盖的键名。"""
    applied: list[str] = []
    for row in db.scalars(select(AppSetting)).all():
        if row.key not in MANAGED or row.value == "":
            continue
        try:
            setattr(settings, row.key, _coerce(row.key, row.value))
            applied.append(row.key)
        except (ValueError, TypeError):
            continue
    reset_embedder()
    return applied


def apply_and_persist(db: Session, updates: dict[str, Any]) -> list[str]:
    """写入数据库并立即生效。值为 None 的键表示「不修改」。"""
    touched: list[str] = []
    for key, value in updates.items():
        if key not in MANAGED or value is None:
            continue
        text_value = str(value)
        row = db.get(AppSetting, key)
        if row is None:
            db.add(AppSetting(key=key, value=text_value))
        else:
            row.value = text_value
        setattr(settings, key, _coerce(key, text_value))
        touched.append(key)

    db.commit()
    if touched:
        reset_embedder()
    return touched


def mask_key(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 12:
        return "••••••"
    return f"{key[:4]}…{key[-4:]}"
