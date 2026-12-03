"""规范条文 CSV 导入管道（仅系统管理员）。

定位：把“有授权文本的条文”从 CSV 批量送入 `standard_clauses`，并产出可核对的逐行报告。
系统**不生成、不改写、不推断**任何条文内容；没有授权文本时不得使用本脚本。

用法：
    cd backend && python ../scripts/import_standard_clauses.py draft.csv --admin <用户名> --dry-run
    cd backend && python ../scripts/import_standard_clauses.py draft.csv --admin <用户名> --strict
    cd backend && python ../scripts/import_standard_clauses.py draft.csv --admin <用户名> \
        --strict --report /tmp/clause-report.json

参数：
    --dry-run    只计算将发生的动作，不写库、不写审计
    --strict     条文 code 必须在 standards 主数据登记；标准未核实(code!=verified)时给警告
    --overwrite  同 (code, clause_no, version) 内容变化时覆盖（默认不覆盖，记为 conflict）

CSV 列（首行表头，utf-8 或 utf-8-sig 均可）：
    code,clause_no,title,content,source_document,source_url,version,effective_date

退出码：
    0 全部行已处理且无 rejected
    2 配置/文件/权限错误
    3 存在 rejected 行（其余行已按规则处理）
"""
from __future__ import annotations

import argparse
import csv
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
from app.services import ai_service  # noqa: E402

COLUMNS = ["code", "clause_no", "title", "content", "source_document",
           "source_url", "version", "effective_date"]
REQUIRED = ["code", "content", "source_document", "version"]


def read_csv(path: str) -> tuple[list[dict], list[str]]:
    """读取并做结构性校验；返回 (rows, errors)。不做内容真实性判断。"""
    errors: list[str] = []
    if not os.path.exists(path):
        return [], [f"文件不存在：{path}"]
    rows: list[dict] = []
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        header = [h.strip() for h in (reader.fieldnames or [])]
        missing = [c for c in REQUIRED if c not in header]
        if missing:
            return [], [f"缺少必需列：{', '.join(missing)}"]
        unknown = [c for c in header if c and c not in COLUMNS]
        if unknown:
            errors.append(f"忽略未知列：{', '.join(unknown)}")
        for lineno, raw in enumerate(reader, start=2):
            item = {c: (raw.get(c) or "").strip() for c in COLUMNS if c in header}
            if not any(item.values()):
                continue
            if item.get("code", "").startswith("__"):
                # 模板占位行，永不导入
                continue
            item["_line"] = lineno
            rows.append(item)
    if not rows:
        errors.append("CSV 没有数据行")
    return rows, errors


def main() -> int:
    parser = argparse.ArgumentParser(description="规范条文 CSV 导入（仅系统管理员）")
    parser.add_argument("csv_path", help="条文 CSV 路径")
    parser.add_argument("--admin", required=True, help="执行导入的系统管理员用户名")
    parser.add_argument("--dry-run", action="store_true", help="只预演，不写库")
    parser.add_argument("--strict", action="store_true",
                        help="要求标准已在 standards 主数据登记")
    parser.add_argument("--overwrite", action="store_true", help="同版本内容变化时覆盖")
    parser.add_argument("--report", default="", help="把逐行报告写入该 JSON 文件")
    args = parser.parse_args()

    rows, errors = read_csv(args.csv_path)
    for message in errors:
        print(f"CLAUSE_CSV_WARN {message}", file=sys.stderr)
    if not rows:
        print("CLAUSE_IMPORT_ERROR no data rows", file=sys.stderr)
        return 2

    with SessionLocal() as db:
        admin = db.execute(
            select(User).where(User.username == args.admin)).scalars().first()
        if admin is None:
            print(f"CLAUSE_IMPORT_ERROR 用户不存在：{args.admin}", file=sys.stderr)
            return 2
        if admin.role != "system_admin":
            print(f"CLAUSE_IMPORT_ERROR 非系统管理员：{args.admin}", file=sys.stderr)
            return 2
        report = ai_service.import_clauses(
            db, admin, [{k: v for k, v in row.items() if not k.startswith("_")}
                        for row in rows],
            dry_run=args.dry_run, strict=args.strict, overwrite=args.overwrite)

    # 行号回填，便于人工对回 CSV
    for row in report["rows"]:
        line = rows[row["index"] - 1].get("_line") if row["index"] - 1 < len(rows) else None
        row["csv_line"] = line

    print(
        "CLAUSE_IMPORT_OK"
        f" created={report['created']} updated={report['updated']}"
        f" skipped={report['skipped']} conflict={report['conflict']}"
        f" rejected={report['rejected']} dry_run={report['dry_run']}"
        f" strict={args.strict} overwrite={args.overwrite}"
    )
    for row in report["rows"]:
        if row["action"] in ("rejected", "conflict", "updated"):
            print(f"CLAUSE_ROW line={row['csv_line']} {row['action']} "
                  f"{row['code']} {row['clause_no']} :: {row['reason']}")
        for warning in row["warnings"]:
            print(f"CLAUSE_ROW line={row['csv_line']} warning {warning}")

    if args.report:
        with open(args.report, "w", encoding="utf-8") as fh:
            json.dump({"csv": args.csv_path, "strict": args.strict,
                       "overwrite": args.overwrite, **report}, fh,
                      ensure_ascii=False, indent=2)
        print(f"CLAUSE_REPORT_WRITTEN {args.report}")

    return 0 if report["rejected"] == 0 else 3


if __name__ == "__main__":
    raise SystemExit(main())
