"""生产告警外发脚本：评估告警并推送到 ALERT_WEBHOOK_URL。

用法（在 backend 目录）：

    PYTHONPATH=. .venv/bin/python scripts/notify_alerts.py

退出码：0 无活跃告警或已成功送达；2 有活跃告警但未送达（通知链路故障）。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.alert_notifier import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
