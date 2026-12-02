#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""为 CI 账务审计 CLI 准备可重复的 SQLite 样本数据库。

背景：`backend/tests/conftest.py` 在每个用例结束后 `drop_all`，所以 pytest 跑完
之后数据库文件里没有表。如果直接运行 `scripts/financial_audit.py`，会得到
`no such table: orders` 的假失败。本脚本显式建表并写入与回归测试同一套账务事实。

该脚本只用于测试/演示，不连接生产数据库。
"""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"


def main() -> int:
    os.chdir(BACKEND)
    sys.path.insert(0, str(BACKEND))

    module_path = BACKEND / "tests" / "test_v160_financial_audit.py"
    spec = importlib.util.spec_from_file_location("v160_financial_audit_seed", module_path)
    if spec is None or spec.loader is None:
        print("SEED_ERROR 无法加载测试种子模块", file=sys.stderr)
        return 2
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    from app.core.database import Base, SessionLocal, engine

    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        module._seed(db)  # noqa: SLF001 - 测试/CI 专用种子
    finally:
        db.close()
    print("FINANCIAL_AUDIT_SEED_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
