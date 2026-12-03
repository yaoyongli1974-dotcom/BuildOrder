"""归档目录 CSV 导入（仅系统管理员）。

把「标准附录给出的建议归档目录」从 CSV 送入 `archive_catalog_items`。
系统不生成、不改写、不推断目录条目；没有来源文本时不得使用本脚本。

用法：
    cd backend && python ../scripts/import_archive_catalog.py \
        ../data/clauses/JGJT185-appendixA.csv \
        --admin <用户名> --catalog-code "JGJ/T 185-2009" --catalog-version 2009 --dry-run

CSV 列（首行表头，utf-8 / utf-8-sig 均可）：
    序号,页码,类别代码,类别名称,工程资料名称,资料来源,施工单位,监理单位,建设单位,城建档案馆,备注

- `施工单位/监理单位/建设单位/城建档案馆` 取值 `●` / `○` / 空白 / `?`；
- `备注` 里形如 `SECTION 给排水及采暖工程 在第4行前` 的标记会被解析为
  `group_title`，作用于该行及其后续行，直到下一个 SECTION。

退出码：0 无拒绝行；2 配置/文件/权限错误；3 存在 rejected 行。
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys

BACKEND = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend")
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)
os.chdir(BACKEND)

from sqlalchemy import select  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.models.user import User  # noqa: E402
from app.services import archive_catalog_service  # noqa: E402

REQUIRED = ["序号", "工程资料名称"]
SECTION_RE = re.compile(r"SECTION\s+(.+?)\s+在第\s*\d+\s*行前")


def read_csv(path: str) -> tuple[list[dict], list[str]]:
    """读取并按映射转换为服务层入参；返回 (rows, errors)。"""
    errors: list[str] = []
    if not os.path.exists(path):
        return [], [f"文件不存在：{path}"]

    rows: list[dict] = []
    current_group = ""
    prev_category = ""
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        header = [h.strip() for h in (reader.fieldnames or [])]
        missing = [c for c in REQUIRED if c not in header]
        if missing:
            return [], [f"缺少必需列：{', '.join(missing)}"]

        for lineno, raw in enumerate(reader, start=2):
            name = (raw.get("工程资料名称") or "").strip()
            if not name:
                continue
            note = (raw.get("备注") or "").strip()
            category_code = (raw.get("类别代码") or "").strip()
            # 分组标题默认只在同一类别内有效；但像「E 类其他资料」这种
            # 以类别字母开头的分组，允许跨 E2→E3→E4 延续。
            if category_code != prev_category:
                carries = (current_group and category_code
                           and current_group[0].upper() == category_code[0].upper()
                           and category_code[0].upper() in "ABCDE")
                if not carries:
                    current_group = ""
                prev_category = category_code
            match = SECTION_RE.search(note)
            if match:
                current_group = match.group(1).strip()

            rows.append({
                "item_no": (raw.get("序号") or "").strip(),
                "page_no": (raw.get("页码") or "").strip(),
                "category_code": (raw.get("类别代码") or "").strip(),
                "category_name": (raw.get("类别名称") or "").strip(),
                "group_title": current_group,
                "name": name,
                "source": (raw.get("资料来源") or "").strip(),
                "construction_state": (raw.get("施工单位") or "").strip(),
                "supervision_state": (raw.get("监理单位") or "").strip(),
                "owner_state": (raw.get("建设单位") or "").strip(),
                "archive_state": (raw.get("城建档案馆") or "").strip(),
                "note": note,
                "_line": lineno,
            })

    if not rows:
        errors.append("CSV 没有数据行")
    return rows, errors


def main() -> int:
    parser = argparse.ArgumentParser(description="归档目录 CSV 导入（仅系统管理员）")
    parser.add_argument("csv_path", help="归档目录 CSV 路径")
    parser.add_argument("--admin", required=True, help="执行导入的系统管理员用户名")
    parser.add_argument("--catalog-code", required=True, help="目录所属标准编号，如 JGJ/T 185-2009")
    parser.add_argument("--catalog-version", default="", help="标准版本，如 2009")
    parser.add_argument("--dry-run", action="store_true", help="只预演，不写库")
    parser.add_argument("--overwrite", action="store_true", help="同编号内容变化时覆盖")
    parser.add_argument("--report", default="", help="把逐行报告写入该 JSON 文件")
    args = parser.parse_args()

    rows, errors = read_csv(args.csv_path)
    for message in errors:
        print(f"CATALOG_CSV_WARN {message}", file=sys.stderr)
    if not rows:
        print("CATALOG_IMPORT_ERROR no data rows", file=sys.stderr)
        return 2

    for row in rows:
        row["catalog_code"] = args.catalog_code
        row["catalog_version"] = args.catalog_version

    with SessionLocal() as db:
        admin = db.execute(
            select(User).where(User.username == args.admin)).scalars().first()
        if admin is None:
            print(f"CATALOG_IMPORT_ERROR 用户不存在：{args.admin}", file=sys.stderr)
            return 2
        if admin.role != "system_admin":
            print(f"CATALOG_IMPORT_ERROR 非系统管理员：{args.admin}", file=sys.stderr)
            return 2
        report = archive_catalog_service.import_items(
            db, admin, [{k: v for k, v in row.items() if not k.startswith("_")}
                        for row in rows],
            dry_run=args.dry_run, overwrite=args.overwrite)

    for row in report["rows"]:
        idx = row["index"] - 1
        row["csv_line"] = rows[idx].get("_line") if 0 <= idx < len(rows) else None

    print(
        "CATALOG_IMPORT_OK"
        f" created={report['created']} updated={report['updated']}"
        f" skipped={report['skipped']} conflict={report['conflict']}"
        f" rejected={report['rejected']} dry_run={report['dry_run']}"
        f" overwrite={args.overwrite}"
    )
    for row in report["rows"]:
        if row["action"] in ("rejected", "conflict", "updated"):
            print(f"CATALOG_ROW line={row['csv_line']} {row['action']} "
                  f"{row['catalog_code']} #{row['item_no']} :: {row['reason']}")
        for warning in row["warnings"]:
            print(f"CATALOG_ROW line={row['csv_line']} warning {warning}")

    if args.report:
        with open(args.report, "w", encoding="utf-8") as fh:
            json.dump({"csv": args.csv_path, "catalog_code": args.catalog_code,
                       "catalog_version": args.catalog_version,
                       "overwrite": args.overwrite, **report},
                      fh, ensure_ascii=False, indent=2)
        print(f"CATALOG_REPORT_WRITTEN {args.report}")

    return 0 if report["rejected"] == 0 else 3


if __name__ == "__main__":
    raise SystemExit(main())
