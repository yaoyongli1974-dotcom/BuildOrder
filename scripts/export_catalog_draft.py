"""导出陕西房建目录包《结构化草稿》CSV，供专业人员逐行审定。

只读取 `scripts/catalog_sn_fj.py` 的数据，不访问数据库、不修改任何状态。

用法：
    python scripts/export_catalog_draft.py                 # 写到默认路径
    python scripts/export_catalog_draft.py --out /tmp/x.csv

输出的每一行是一个目录节点：分部 / 子分部 / 分项，包含必做数量、资料类型建议、
建议模板编码、标准依据（统一标“待核实”）以及人工审核列。
"""
from __future__ import annotations

import argparse
import csv
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from catalog_sn_fj import (  # noqa: E402
    CATALOG_CODE, CATALOG_NAME, STANDARD_CODE, flatten, review_rows,
)

DEFAULT_OUT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "docs", "product", "v2.0-assessment", "shaanxi-catalog-draft.csv",
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=DEFAULT_OUT)
    args = parser.parse_args()

    rows = review_rows()
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    flat = flatten()
    by_level = {1: 0, 2: 0, 3: 0}
    for node in flat:
        by_level[node["level"]] += 1
    planned = sum(1 for row in rows if row["必做数量（每部位）"] != "")

    print("CATALOG_DRAFT_OK")
    print(f"  code={CATALOG_CODE} name={CATALOG_NAME} standard={STANDARD_CODE}")
    print(f"  rows={len(rows)} 分部={by_level[1]} 子分部={by_level[2]} 分项={by_level[3]}")
    print(f"  参与计划（必做数量非空）={planned} 行；资料类型已建议="
          f"{sum(1 for row in rows if row['资料类型建议（待专业确认）'])} 行")
    print(f"  out={args.out}")
    print("  提醒：标准依据全部为“待核实”，审核结论列留空，不得据此宣称合规。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
