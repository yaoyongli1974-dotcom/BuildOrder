#!/usr/bin/env bash
# 筑序 v1.5：把 STORAGE_BACKEND=s3 的 bucket 对象真实导出到备份目录，并生成对象清单。
# 用法：bash scripts/backup_s3.sh <导出目录> [.env 路径]
# 清单 objects_manifest.json 含每个对象的 relative_path / size / sha256；
# 读取失败、键非法或后端不可用时非零退出（fail-closed），不产生“看似完整”的清单。
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
OUT="${1:-$ROOT/backups/s3-export}"
ENV_FILE="${2:-$ROOT/.env}"

# 生产宿主机优先使用 backend/.venv（与 API 相同的依赖）；容器内可回退到系统 python3。
PYTHON_BIN="$ROOT/backend/.venv/bin/python"
if [ ! -x "$PYTHON_BIN" ]; then
    PYTHON_BIN="$(command -v python3 || true)"
fi
if [ -z "$PYTHON_BIN" ]; then
    echo "错误：找不到 Python 解释器（需要 backend/.venv/bin/python 或 python3）" >&2
    exit 1
fi

mkdir -p "$OUT/objects"

PYTHONPATH="$ROOT/backend${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON_BIN" - "$OUT" "$ENV_FILE" <<'PY'
import hashlib, json, os, sys
from datetime import datetime, timezone
from pathlib import Path

out, env_file = Path(sys.argv[1]), Path(sys.argv[2])

# 与 _env.py 一致地解析 .env，但只注入存储相关键；pydantic-settings 不会把未声明字段写入 os.environ。
if env_file.is_file():
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if not (key.startswith("S3_") or key == "STORAGE_BACKEND"):
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key, value)
# 显式强制 S3，避免 .env 中的 local 默认值在导出时生效。
os.environ["STORAGE_BACKEND"] = "s3"

from app.services.storage import storage  # noqa: E402

if storage.name != "s3":
    raise SystemExit("STORAGE_BACKEND=s3 未生效，拒绝导出")

root = (out / "objects").resolve()
objects = []
for relative in storage.iter_files():
    if not relative or relative.startswith("/") or ".." in Path(relative).parts:
        raise SystemExit(f"非法对象键，拒绝导出：{relative[:120]}")
    content = storage.read(relative)
    target = (root / relative).resolve()
    if not str(target).startswith(str(root) + "/"):
        raise SystemExit(f"对象键越界，拒绝导出：{relative[:120]}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    objects.append({
        "relative_path": relative,
        "size": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
    })

manifest = {
    "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    "storage_backend": "s3",
    "bucket": getattr(storage.backend, "bucket", ""),
    "count": len(objects),
    "objects": objects,
}
(out / "objects_manifest.json").write_text(
    json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(f"已导出 {len(objects)} 个 S3 对象到 {out}")
PY
