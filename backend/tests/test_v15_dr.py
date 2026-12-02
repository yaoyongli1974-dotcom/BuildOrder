"""v1.5 生产可靠性与灾备：真实执行备份 / 校验 / 恢复 / 告警规则。

SQLite 链路在本机完整实跑（备份 → 篡改 → 检出 → 恢复 → 对账）；
PostgreSQL、Docker Compose 链路无本机依赖时以 pytest.mark.skipif 明确跳过，
不以 SQLite 结果代替 PG 结论，也不伪造任何备份或恢复结果。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = REPO_ROOT / "scripts"
DB_ROW = ("p1", "演练工程-原始")
PDF = b"%PDF-1.4\n%v15-dr\n"


def _sandbox(tmp_path: Path) -> Path:
    root = tmp_path / "sandbox"
    (root / "scripts").mkdir(parents=True)
    (root / "backend" / "uploads").mkdir(parents=True)
    for name in ("backup.sh", "restore.sh", "backup_verify.py", "backup_s3.sh", "_env.py"):
        shutil.copy(SCRIPTS / name, root / "scripts" / name)
    db_path = root / "backend" / "dr.db"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT NOT NULL)")
    conn.execute("INSERT INTO projects VALUES (?, ?)", DB_ROW)
    conn.execute("CREATE TABLE document_attachments ("
                 "id TEXT PRIMARY KEY, relative_path TEXT NOT NULL, size INTEGER NOT NULL, "
                 "checksum TEXT NOT NULL, storage_backend TEXT NOT NULL)")
    conn.commit()
    conn.close()
    (root / "backend" / "uploads" / "evidence.pdf").write_bytes(PDF)
    return root


def _env(root: Path, *, retention: str = "14", recipient: str = "",
         storage: str = "local", db_url: str | None = None,
         offsite: str = "", offsite_required: str = "false") -> dict[str, str]:
    env = os.environ.copy()
    env.update({
        "DATABASE_URL": db_url or "sqlite:///./dr.db",
        "UPLOAD_DIR": "./uploads",
        "BACKUP_STATUS_FILE": str(root / "backups" / "backup_status.json"),
        "BACKUP_RETENTION_DAYS": retention,
        "BACKUP_STALE_HOURS": "26",
        "GPG_RECIPIENT": recipient,
        "STORAGE_BACKEND": storage,
        "MIN_FREE_BYTES": "1048576",
        "BACKUP_OFFSITE_DIR": offsite,
        "BACKUP_OFFSITE_REQUIRED": offsite_required,
    })
    return env


def _run(cmd: list[str], cwd: Path, env: dict[str, str]):
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=180)


def _manifest(backup: Path) -> dict[str, str]:
    result = {}
    for line in (backup / "manifest.txt").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            result[key] = value
    return result


def _backups(root: Path) -> list[Path]:
    return sorted(p for p in (root / "backups").iterdir()
                  if p.is_dir() and not p.name.startswith("."))


def _verify(backup: Path, root: Path, env: dict[str, str], *extra: str):
    return _run([sys.executable, str(root / "scripts" / "backup_verify.py"),
                 str(backup), *extra], cwd=root, env=env)


def _db_value(root: Path, sql: str):
    conn = sqlite3.connect(root / "backend" / "dr.db")
    try:
        return conn.execute(sql).fetchone()[0]
    finally:
        conn.close()


def test_sqlite_backup_verify_tamper_restore_roundtrip(tmp_path):
    """真实链路：备份 → 校验 → 篡改当前数据 → 恢复 → 数据/附件/校验全部回正。"""
    root = _sandbox(tmp_path)
    env = _env(root)
    backup_result = _run(["bash", "scripts/backup.sh"], root, env)
    assert backup_result.returncode == 0, backup_result.stderr
    backups = _backups(root)
    assert len(backups) == 1
    backup = backups[0]
    manifest = _manifest(backup)
    assert manifest["db_mode"] == "sqlite"
    assert manifest["database_integrity"] == "ok"
    assert manifest["started_at"] and manifest["finished_at"]
    assert (backup / manifest["database_file"]).is_file()

    status = json.loads((root / "backups" / "backup_status.json").read_text(encoding="utf-8"))
    assert status["status"] == "success"
    assert status["last_success_at"]

    verified = _verify(backup, root, env)
    assert verified.returncode == 0, verified.stdout
    report = json.loads(verified.stdout)
    assert report["overall"] == "PASS"
    assert report["checks"]["database_integrity"]["status"] == "PASS"

    # 篡改当前库与附件，模拟需要恢复的故障。
    conn = sqlite3.connect(root / "backend" / "dr.db")
    conn.execute("UPDATE projects SET name='已被破坏' WHERE id='p1'")
    conn.commit()
    conn.close()
    (root / "backend" / "uploads" / "evidence.pdf").write_bytes(b"broken")

    restore = _run(["bash", "scripts/restore.sh", "--latest"], root, {**env, "FORCE": "1"})
    assert restore.returncode == 0, restore.stdout + restore.stderr
    assert _db_value(root, "SELECT name FROM projects WHERE id='p1'") == DB_ROW[1]
    assert (root / "backend" / "uploads" / "evidence.pdf").read_bytes() == PDF
    assert _db_value(root, "PRAGMA integrity_check") == "ok"
    # 恢复前保护性备份已生成，恢复源未被覆盖。
    assert len(_backups(root)) == 2

    after = _verify(backup, root, env)
    assert after.returncode == 0, after.stdout
    assert json.loads(after.stdout)["overall"] == "PASS"


def test_backup_verify_detects_tampering_and_restore_refuses(tmp_path):
    """备份被篡改后必须检出，恢复必须拒绝且不改动当前数据。"""
    root = _sandbox(tmp_path)
    env = _env(root)
    assert _run(["bash", "scripts/backup.sh"], root, env).returncode == 0
    backup = _backups(root)[0]

    with (backup / "uploads.tar.gz").open("ab") as fh:
        fh.write(b"tampered")

    verified = _verify(backup, root, env)
    assert verified.returncode != 0
    report = json.loads(verified.stdout)
    assert report["overall"] == "FAIL"
    assert report["checks"]["manifest_hash"]["status"] == "FAIL"

    restore = _run(["bash", "scripts/restore.sh", str(backup)], root, {**env, "FORCE": "1"})
    assert restore.returncode != 0
    assert "校验失败" in restore.stderr or "拒绝恢复" in restore.stderr
    assert _db_value(root, "SELECT name FROM projects WHERE id='p1'") == DB_ROW[1]


def test_retention_policy_deletes_expired_backups(tmp_path):
    """BACKUP_RETENTION_DAYS 按目录名创建时间清理过期备份。"""
    root = _sandbox(tmp_path)
    old = root / "backups" / "20200101_000000_sqlite"
    old.mkdir(parents=True)
    (old / "manifest.txt").write_text("# old\n", encoding="utf-8")
    (old / "database.sqlite").write_bytes(b"old")
    # 用当天时间戳构造“未过期”备份，避免随运行日期变化产生歧义。
    recent_name = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S") + "_sqlite"
    recent = root / "backups" / recent_name
    recent.mkdir(parents=True)
    (recent / "manifest.txt").write_text("# recent\n", encoding="utf-8")

    result = _run(["bash", "scripts/backup.sh"], root, _env(root, retention="1"))
    assert result.returncode == 0, result.stderr
    assert not old.exists()
    assert recent.exists()
    status = json.loads((root / "backups" / "backup_status.json").read_text(encoding="utf-8"))
    assert "20200101_000000_sqlite" in status["retention_deleted"]
    assert len(_backups(root)) == 2  # recent + 本次备份


def test_object_manifest_reconciles_with_attachment_table(tmp_path):
    """对象清单与 document_attachments 元数据一致 → PASS；篡改 checksum → FAIL。"""
    root = _sandbox(tmp_path)
    assert _run(["bash", "scripts/backup.sh"], root, _env(root)).returncode == 0
    backup = _backups(root)[0]

    rel = "attachments/evidence.pdf"
    sha = hashlib.sha256(PDF).hexdigest()
    objects = {"generated_at": datetime.now(timezone.utc).isoformat(),
               "storage_backend": "s3", "count": 1,
               "objects": [{"relative_path": rel, "size": len(PDF), "sha256": sha}]}
    (backup / "objects_manifest.json").write_text(
        json.dumps(objects, ensure_ascii=False), encoding="utf-8")
    member = tmp_path / "member.pdf"
    member.write_bytes(PDF)
    with tarfile.open(backup / "s3_objects.tar.gz", "w:gz") as tar:
        tar.add(member, arcname=f"objects/{rel}")
    with (backup / "manifest.txt").open("a", encoding="utf-8") as fh:
        for key, name in (("s3_objects", "s3_objects.tar.gz"),
                          ("objects_manifest", "objects_manifest.json")):
            path = backup / name
            fh.write(f"{key}_plain_file={name}\n{key}_file={name}\n"
                     f"{key}_size={path.stat().st_size}\n"
                     f"{key}_sha256={hashlib.sha256(path.read_bytes()).hexdigest()}\n")
        fh.write("storage_backend=s3\n")

    conn = sqlite3.connect(root / "backend" / "dr.db")
    conn.execute("INSERT INTO document_attachments VALUES (?, ?, ?, ?, ?)",
                 ("a1", rel, len(PDF), sha, "s3"))
    conn.commit()
    conn.close()

    env = _env(root)
    ok = _verify(backup, root, env, "--db-url", "sqlite:///./dr.db", "--check-attachments")
    assert ok.returncode == 0, ok.stdout
    report = json.loads(ok.stdout)
    assert report["checks"]["attachment_reconciliation"]["status"] == "PASS"
    assert report["checks"]["object_manifest"]["status"] == "PASS"

    conn = sqlite3.connect(root / "backend" / "dr.db")
    conn.execute("UPDATE document_attachments SET checksum=? WHERE id='a1'", ("0" * 64,))
    conn.commit()
    conn.close()
    bad = _verify(backup, root, env, "--db-url", "sqlite:///./dr.db", "--check-attachments")
    assert bad.returncode != 0
    bad_report = json.loads(bad.stdout)
    assert bad_report["checks"]["attachment_reconciliation"]["status"] == "FAIL"
    assert bad_report["checks"]["attachment_reconciliation"]["mismatch"] == [rel]


def test_backup_failure_writes_failed_status(tmp_path):
    """缺库时备份必须失败并把 failed 写入状态文件（供告警读取）。"""
    root = _sandbox(tmp_path)
    env = _env(root, db_url="sqlite:///./missing.db")
    result = _run(["bash", "scripts/backup.sh"], root, env)
    assert result.returncode != 0
    status = json.loads((root / "backups" / "backup_status.json").read_text(encoding="utf-8"))
    assert status["status"] == "failed"
    assert status["last_failure_at"] and status["last_error"]


def test_backup_s3_export_fails_closed_without_backend(tmp_path):
    """无 S3 配置/依赖时导出脚本必须非零退出，不产生看似完整的清单。"""
    root = _sandbox(tmp_path)
    out = root / "backups" / "s3-export"
    env = _env(root, storage="s3")
    env["S3_BUCKET"] = ""
    env["PYTHONPATH"] = str(root / "backend")  # 沙箱无 app 包与 boto3
    result = _run(["bash", "scripts/backup_s3.sh", str(out), str(root / ".env")], root, env)
    assert result.returncode != 0
    assert not (out / "objects_manifest.json").exists()


def test_offsite_replica_created_and_missing_detected(tmp_path):
    """异地副本必须真实复制并逐文件校验；副本缺失/损坏必须 FAIL。"""
    root = _sandbox(tmp_path)
    offsite = root / "offsite"
    env = _env(root, offsite=str(offsite))
    result = _run(["bash", "scripts/backup.sh"], root, env)
    assert result.returncode == 0, result.stderr
    backup = _backups(root)[0]
    replica = offsite / backup.name
    assert replica.is_dir()
    status = json.loads((root / "backups" / "backup_status.json").read_text(encoding="utf-8"))
    assert status["offsite_status"] == "replicated"

    verified = _verify(backup, root, env, "--replica", str(replica))
    assert verified.returncode == 0, verified.stdout
    report = json.loads(verified.stdout)
    assert report["checks"]["offsite_replica"]["status"] == "PASS"

    # 副本缺失：必须被检出并阻止整体 PASS
    shutil.rmtree(replica)
    missing = _verify(backup, root, env, "--replica", str(replica))
    assert missing.returncode != 0
    missing_report = json.loads(missing.stdout)
    assert missing_report["checks"]["offsite_replica"]["status"] == "FAIL"
    assert missing_report["overall"] == "FAIL"


def test_offsite_failure_marks_backup_failed_when_required(tmp_path):
    """配置了强制异地副本但目标不可用时，备份必须 fail-closed。"""
    root = _sandbox(tmp_path)
    blocker = root / "offsite-is-a-file"
    blocker.write_text("not a directory", encoding="utf-8")
    env = _env(root, offsite=str(blocker), offsite_required="true")
    result = _run(["bash", "scripts/backup.sh"], root, env)
    assert result.returncode != 0
    status = json.loads((root / "backups" / "backup_status.json").read_text(encoding="utf-8"))
    assert status["status"] == "failed"
    assert "异地副本" in status["last_error"]


def test_alert_service_backup_rules(monkeypatch, tmp_path):
    """BACKUP_FAILED / BACKUP_STALE 从状态文件读取，不破坏既有返回结构。"""
    from app.core.database import SessionLocal
    from app.services import alert_service

    status_path = tmp_path / "backup_status.json"
    monkeypatch.setenv("BACKUP_STATUS_FILE", str(status_path))
    monkeypatch.setenv("BACKUP_STALE_HOURS", "26")
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    def codes():
        with SessionLocal() as session:
            return {item["code"] for item in alert_service.evaluate_alerts(session)}

    status_path.write_text(json.dumps({
        "status": "success", "last_success_at": now.isoformat(), "finished_at": now.isoformat(),
    }), encoding="utf-8")
    assert "BACKUP_STALE" not in codes() and "BACKUP_FAILED" not in codes()

    status_path.write_text(json.dumps({
        "status": "failed", "last_success_at": now.isoformat(),
        "last_error": "pg_dump: error: connection lost",
    }), encoding="utf-8")
    failed = [a for a in _alerts() if a["code"] == "BACKUP_FAILED"]
    assert failed and failed[0]["severity"] == "critical"
    assert "connection lost" in failed[0]["message"]

    old = (now - timedelta(hours=30)).isoformat()
    status_path.write_text(json.dumps({"status": "success", "last_success_at": old}),
                           encoding="utf-8")
    assert "BACKUP_STALE" in codes()

    status_path.unlink()
    assert "BACKUP_STALE" in codes()


def _alerts() -> list[dict]:
    from app.core.database import SessionLocal
    from app.services import alert_service
    with SessionLocal() as session:
        return alert_service.evaluate_alerts(session)


@pytest.mark.skipif(
    shutil.which("pg_dump") is None or shutil.which("pg_restore") is None
    or not os.environ.get("PG_DRILL_DATABASE_URL"),
    reason="本机无 pg_dump/pg_restore 与 PG_DRILL_DATABASE_URL；PG 链路必须在真实 PG16 验收环境执行")
def test_postgres_backup_verify_and_restore(tmp_path):
    """真实 PG16 演练：需要 PG_DRILL_DATABASE_URL 指向可写的专用演练库。"""
    root = _sandbox(tmp_path)
    url = os.environ["PG_DRILL_DATABASE_URL"]
    env = _env(root, db_url=url)
    backup = _run(["bash", "scripts/backup.sh"], root, env)
    assert backup.returncode == 0, backup.stderr
    target = _backups(root)[0]
    verified = _verify(target, root, env)
    assert verified.returncode == 0, verified.stdout
    assert json.loads(verified.stdout)["overall"] == "PASS"
    restored = _run(["bash", "scripts/restore.sh", "--latest"], root, {**env, "FORCE": "1"})
    assert restored.returncode == 0, restored.stdout + restored.stderr


@pytest.mark.skipif(shutil.which("docker") is None,
                    reason="本机无 Docker，docker compose config 冒烟必须在有 Docker 的主机执行")
def test_compose_backup_profile_is_valid():
    env = os.environ.copy()
    env.update({"POSTGRES_PASSWORD": "drill_password", "CORS_ORIGINS": "https://example.test"})
    # compose 的 backend env_file 指向仓库根 .env。CI 工作树默认没有该文件，
    # 此处仅临时创建最小配置并在结束后清理，避免把环境缺失误判为编排错误。
    env_path = REPO_ROOT / ".env"
    created = not env_path.exists()
    if created:
        env_path.write_text(
            "POSTGRES_PASSWORD=drill_password\nCORS_ORIGINS=https://example.test\n",
            encoding="utf-8")
    try:
        result = subprocess.run(
            ["docker", "compose", "--profile", "backup", "-f",
             str(REPO_ROOT / "deployment" / "docker-compose.yml"), "config"],
            cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=120)
    finally:
        if created:
            env_path.unlink(missing_ok=True)
    assert result.returncode == 0, result.stderr
    assert "backup:" in result.stdout and "BACKUP_STATUS_FILE" in result.stdout


@pytest.mark.skipif(shutil.which("gpg") is None,
                    reason="本机无 gpg；GPG 加密往返需在安装 gnupg 的环境执行")
def test_gpg_encrypted_backup_roundtrip(tmp_path):
    """真实生成临时密钥 → 加密备份 → 校验 → 恢复，验证明文摘要记录正确。"""
    root = _sandbox(tmp_path)
    gnupg = tmp_path / "gnupg"
    gnupg.mkdir(mode=0o700)
    key = ("%no-protection\nKey-Type: RSA\nKey-Length: 2048\n"
           "Name-Real: DR Drill\nName-Email: dr@example.test\nExpire-Date: 0\n%commit\n")
    gen = subprocess.run(["gpg", "--batch", "--gen-key"], input=key, text=True,
                         env={**os.environ, "GNUPGHOME": str(gnupg)},
                         capture_output=True, timeout=180)
    assert gen.returncode == 0, gen.stderr
    env = _env(root, recipient="dr@example.test")
    env["GNUPGHOME"] = str(gnupg)
    result = _run(["bash", "scripts/backup.sh"], root, env)
    assert result.returncode == 0, result.stderr
    backup = _backups(root)[0]
    manifest = _manifest(backup)
    assert manifest["encryption"] == "gpg"
    assert manifest["database_file"].endswith(".gpg")
    assert not (backup / manifest["database_plain_file"]).exists()  # 明文已删除
    verified = _verify(backup, root, env)
    assert verified.returncode == 0, verified.stdout
    restored = _run(["bash", "scripts/restore.sh", "--latest"], root, {**env, "FORCE": "1"})
    assert restored.returncode == 0, restored.stdout + restored.stderr
    assert _db_value(root, "SELECT name FROM projects WHERE id='p1'") == DB_ROW[1]
    assert (root / "backend" / "uploads" / "evidence.pdf").read_bytes() == PDF
