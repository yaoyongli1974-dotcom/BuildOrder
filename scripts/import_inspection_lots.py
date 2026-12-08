"""检验批参考数据 CSV 批量导入（仅系统管理员）。

把已人工校对的检验批 CSV 送入 `inspection_lot_items`。
系统不生成、不补写条文；没有来源文本和 300dpi 校对记录时不得使用本脚本。

用法：
    cd backend && .venv/bin/python ../scripts/import_inspection_lots.py \
        ../data/clauses/GB50204-2015-inspection-lots-*.csv \
        --admin admin --dry-run

每个 CSV 的 `row_no` 由文件内行序自动生成；同一 `lot_id` 整批替换，
避免标准修订后留下旧行。退出码：0 无 rejected；2 配置/权限错误；3 有 rejected。
"""
from __future__ import annotations

import argparse
import csv
import glob
import json
import os
import sys

BACKEND = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend")
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)
os.chdir(BACKEND)

from sqlalchemy import select  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.models.user import User  # noqa: E402
from app.services import inspection_lot_service  # noqa: E402

REQUIRED = ("standard_code", "standard_version", "lot_id", "lot_name", "clause_no",
            "item_name", "category", "verification")


def expand(paths: list[str]) -> list[str]:
    out: list[str] = []
    for path in paths:
        out.extend(sorted(glob.glob(path)))
    return out


def read_csv(path: str) -> tuple[list[dict], list[str]]:
    if not os.path.exists(path):
        return [], [f"文件不存在：{path}"]
    rows: list[dict] = []
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        header = [h.strip() for h in (reader.fieldnames or [])]
        missing = [c for c in REQUIRED if c not in header]
        if missing:
            return [], [f"{path} 缺少必需列：{', '.join(missing)}"]
        for lineno, raw in enumerate(reader, start=1):
            if not (raw.get("item_name") or "").strip():
                continue
            row = {k: (v or "").strip() for k, v in raw.items()}
            row["row_no"] = lineno
            row["_source"] = path
            row["_line"] = lineno + 1
            rows.append(row)
    if not rows:
        return [], [f"{path} 没有数据行"]
    return rows, []


def main() -> int:
    parser = argparse.ArgumentParser(description="检验批参考数据 CSV 导入（仅系统管理员）")
    parser.add_argument("csv_paths", nargs="+", help="CSV 路径，支持 shell 通配符")
    parser.add_argument("--admin", required=True, help="执行导入的系统管理员用户名")
    parser.add_argument("--dry-run", action="store_true", help="只预演，不写库")
    parser.add_argument("--no-replace", action="store_true", help="不删除同 lot 的旧行")
    parser.add_argument("--report", default="", help="逐行报告写入该 JSON 文件")
    args = parser.parse_args()

    paths = expand(args.csv_paths)
    if not paths:
        print("INSPECTION_LOT_IMPORT_ERROR no CSV matched", file=sys.stderr)
        return 2

    rows: list[dict] = []
    errors: list[str] = []
    for path in paths:
        part, errs = read_csv(path)
        rows.extend(part)
        errors.extend(errs)
    for message in errors:
        print(f"INSPECTION_LOT_CSV_WARN {message}", file=sys.stderr)
    if not rows:
        print("INSPECTION_LOT_IMPORT_ERROR no data rows", file=sys.stderr)
        return 2

    with SessionLocal() as db:
        admin = db.execute(select(User).where(User.username == args.admin)).scalars().first()
        if admin is None:
            print(f"INSPECTION_LOT_IMPORT_ERROR 用户不存在：{args.admin}", file=sys.stderr)
            return 2
        if admin.role != "system_admin":
            print(f"INSPECTION_LOT_IMPORT_ERROR 非系统管理员：{args.admin}", file=sys.stderr)
            return 2
        report = inspection_lot_service.import_items(
            db, admin,
            [{k: v for k, v in row.items() if not k.startswith("_")} for row in rows],
            dry_run=args.dry_run, replace_lots=not args.no_replace,
        )

    for item in report["rows"]:
        idx = item["index"] - 1
        item["source"] = rows[idx].get("_source") if 0 <= idx < len(rows) else None
        item["csv_line"] = rows[idx].get("_line") if 0 <= idx < len(rows) else None

    print(
        "INSPECTION_LOT_IMPORT_OK"
        f" created={report['created']} updated={report['updated']}"
        f" skipped={report['skipped']} conflict={report['conflict']}"
        f" rejected={report['rejected']} deleted={report['deleted']}"
        f" dry_run={report['dry_run']}"
    )
    for item in report["rows"]:
        if item["action"] in ("rejected", "conflict", "updated"):
            print(f"INSPECTION_LOT_ROW {item['source']}:{item['csv_line']} "
                  f"{item['action']} {item['lot_id']} {item['clause_no']} :: {item['reason']}")

    if args.report:
        with open(args.report, "w", encoding="utf-8") as fh:
            json.dump({"files": paths, "report": report}, fh, ensure_ascii=False, indent=2)
        print(f"INSPECTION_LOT_REPORT_WRITTEN {args.report}")

    return 0 if report["rejected"] == 0 else 3


if __name__ == "__main__":
    raise SystemExit(main())
