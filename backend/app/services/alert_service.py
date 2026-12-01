"""运行告警评估：任务、存储、数据库、备份与错误率。"""
from __future__ import annotations

import shutil
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.config import settings
from app.core import metrics
from app.models.attachment import Attachment
from app.models.migration_job import MigrationJob, StorageIntegrityReport


def evaluate_alerts(db: Session) -> list[dict]:
    alerts: list[dict] = []
    now = utcnow()

    stale = db.execute(select(func.count(MigrationJob.id)).where(
        MigrationJob.status.in_(["queued", "running"]),
        MigrationJob.heartbeat_at.is_not(None),
        MigrationJob.heartbeat_at < now - timedelta(minutes=settings.JOB_STALE_MINUTES),
    )).scalar_one()
    if stale:
        alerts.append({"code": "MIGRATION_JOB_STALE", "severity": "warning",
                       "message": f"{stale} 个迁移任务长时间无心跳", "count": stale})

    failed = db.execute(select(func.count(MigrationJob.id)).where(
        MigrationJob.status.in_(["failed", "partial_failed"]),
        MigrationJob.finished_at.is_not(None),
        MigrationJob.finished_at >= now - timedelta(hours=1),
    )).scalar_one()
    if failed:
        alerts.append({"code": "MIGRATION_JOB_FAILING", "severity": "warning",
                       "message": f"最近 1 小时有 {failed} 个迁移任务失败或部分失败",
                       "count": failed})

    missing = db.execute(select(func.count(Attachment.id)).where(
        Attachment.storage_status == "missing")).scalar_one()
    if missing:
        alerts.append({"code": "ATTACHMENT_MISSING", "severity": "critical",
                       "message": f"{missing} 个附件在存储中缺失", "count": missing})

    latest = db.execute(select(StorageIntegrityReport).order_by(
        StorageIntegrityReport.created_at.desc()).limit(1)).scalar_one_or_none()
    if latest and (latest.missing_count or latest.hash_mismatch_count or latest.size_mismatch_count):
        alerts.append({"code": "STORAGE_INTEGRITY", "severity": "critical",
                       "message": "最近一次存储巡检发现缺失或损坏文件",
                       "report_id": latest.id,
                       "counts": {"missing": latest.missing_count,
                                  "hash_mismatch": latest.hash_mismatch_count,
                                  "size_mismatch": latest.size_mismatch_count}})

    try:
        usage = shutil.disk_usage(settings.UPLOAD_DIR)
        if usage.free < 1024 * 1024 * 1024:
            alerts.append({"code": "STORAGE_LOW_DISK", "severity": "critical",
                           "message": "上传目录可用空间低于 1GB",
                           "free_bytes": usage.free})
    except Exception:
        alerts.append({"code": "STORAGE_UNAVAILABLE", "severity": "critical",
                       "message": "无法读取上传目录磁盘状态"})

    snap = metrics.snapshot()["counters"]
    total = sum(v for k, v in snap.items() if k.startswith("http_requests_total"))
    errors = sum(v for k, v in snap.items() if k.startswith("http_server_errors_total"))
    if total >= 20 and errors / total >= 0.05:
        alerts.append({"code": "HTTP_ERROR_RATE", "severity": "critical",
                       "message": "当前进程 5xx 错误率超过 5%",
                       "error_rate": round(errors / total, 4)})
    if not alerts:
        alerts.append({"code": "OK", "severity": "info", "message": "未发现活跃告警"})
    return alerts
