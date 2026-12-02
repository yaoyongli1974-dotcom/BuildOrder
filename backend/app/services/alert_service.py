"""运行告警评估：任务、存储、数据库、备份与错误率。"""
from __future__ import annotations

import json
import os
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.config import settings
from app.core import metrics
from app.models.attachment import Attachment
from app.models.migration_job import MigrationJob, StorageIntegrityReport

DEFAULT_BACKUP_STATUS_FILE = "backups/backup_status.json"
DEFAULT_BACKUP_STALE_HOURS = 26.0


def _setting(name: str, default: str) -> str:
    """优先环境变量；pydantic-settings 不会把未声明字段注入 os.environ，故补读仓库 .env。"""
    value = os.environ.get(name)
    if value:
        return value
    env_file = Path(__file__).resolve().parents[3] / ".env"
    if env_file.is_file():
        for raw in env_file.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, candidate = line.split("=", 1)
            if key.strip() != name:
                continue
            candidate = candidate.strip()
            if len(candidate) >= 2 and candidate[0] == candidate[-1] and candidate[0] in "\"'":
                candidate = candidate[1:-1]
            if candidate:
                return candidate
    return default


def _parse_timestamp(raw: object):
    if not raw:
        return None
    try:
        value = datetime.fromisoformat(str(raw).strip().replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None
    # 与 utcnow() 一致：无时区的时间按 UTC 处理。
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _backup_status() -> dict | None:
    path = Path(_setting("BACKUP_STATUS_FILE", DEFAULT_BACKUP_STATUS_FILE)).expanduser()
    if not path.is_absolute() and not path.exists():
        # 兼容从 backend/ 启动的进程：相对路径优先按仓库根解析。
        repo_path = Path(__file__).resolve().parents[3] / path
        if repo_path.exists():
            path = repo_path
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _backup_alerts(now) -> list[dict]:
    """读取 scripts/backup.sh 写入的状态文件，评估备份失败与过期。"""
    status = _backup_status()
    if status is None:
        return [{"code": "BACKUP_STALE", "severity": "warning",
                 "message": "备份状态文件不可读或从未成功备份"}]
    try:
        stale_hours = float(_setting("BACKUP_STALE_HOURS", str(DEFAULT_BACKUP_STALE_HOURS)))
    except ValueError:
        stale_hours = DEFAULT_BACKUP_STALE_HOURS
    now_utc = now.replace(tzinfo=timezone.utc)
    alerts: list[dict] = []
    if status.get("status") == "failed":
        error = str(status.get("last_error") or "")[:300]
        alerts.append({"code": "BACKUP_FAILED", "severity": "critical",
                       "message": f"最近一次备份失败：{error or '状态文件标记 failed'}",
                       "last_error": error})
    last_success = _parse_timestamp(status.get("last_success_at"))
    if last_success is None and status.get("status") == "success":
        last_success = _parse_timestamp(status.get("finished_at"))
    if last_success is None or now_utc - last_success > timedelta(hours=stale_hours):
        detail = "从未有成功备份记录" if last_success is None else \
                 f"距上次成功备份超过 {stale_hours:g} 小时"
        alerts.append({"code": "BACKUP_STALE", "severity": "warning", "message": detail})
    return alerts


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

    alerts.extend(_backup_alerts(now))
    if not alerts:
        alerts.append({"code": "OK", "severity": "info", "message": "未发现活跃告警"})
    return alerts
