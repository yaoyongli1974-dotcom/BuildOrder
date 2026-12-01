from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import JSONB


def jsonb():
    """PostgreSQL 使用 JSONB，SQLite 回退到 JSON，便于本地开发与测试。"""
    return JSON().with_variant(JSONB, "postgresql")
