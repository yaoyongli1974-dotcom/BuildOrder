#!/usr/bin/env python3
"""检验批 CSR 结构自检。

只校验结构，不改数据；条文内容对不对要靠人工看图校对，
脚本能做的只是保证「列齐、序号连、分组行后面有子行、偏差值只出现在子行」。

用法：
    python3 scripts/validate_inspection_lots.py data/clauses/GB50204-2015-inspection-lots.csv
"""
from __future__ import annotations

import argparse
import csv
import re
import sys

COLUMNS = [
    "lot_id", "standard_code", "standard_version", "division", "subdivision",
    "item_work", "lot_name", "category", "seq", "clause_no", "item_name",
    "quality_standard", "inspection_method", "inspection_quantity", "sub_item",
    "allowed_deviation", "source_page", "verification", "note",
]
REQUIRED = [
    "lot_id", "standard_code", "standard_version", "division", "subdivision",
    "item_work", "lot_name", "category", "seq", "clause_no", "item_name",
    "quality_standard", "source_page", "verification",
]
# 子行（偏差表的行）以 allowed_deviation 表达验收标准，quality_standard 留空，
# 不把上级条文复制下来当成子行自己的标准。
# GB50203 第4章「砌筑砂浆」原文没有主控/一般项目的分节标题，
# 不能替它编一个；允许「未分类」并在 note 里说明出处。
CATEGORIES = {"主控项目", "一般项目", "未分类"}
VERIFICATIONS = {"visual_verified_300dpi"}
CLAUSE_RE = re.compile(r"^\d+(?:\.\d+)+$")


def validate(path: str) -> list[str]:
    errors: list[str] = []
    with open(path, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        header = reader.fieldnames or []
        if header != COLUMNS:
            missing = [c for c in COLUMNS if c not in header]
            extra = [c for c in header if c not in COLUMNS]
            errors.append(f"列不符：缺少 {missing}，多出 {extra}，期望顺序 {COLUMNS}")
        rows = list(reader)

    if not rows:
        return errors + ["文件没有数据行"]

    first = rows[0]
    lot_id = first.get("lot_id", "")
    expected_prefix = "/".join(
        first.get(k, "") for k in
        ("standard_code", "division", "subdivision", "item_work", "lot_name")
    ).replace("GB ", "GB", 1)
    if expected_prefix and lot_id != expected_prefix:
        errors.append(f"lot_id 与字段不一致：{lot_id!r} != {expected_prefix!r}")

    seq_by_clause: dict[str, int] = {}
    for i, row in enumerate(rows, start=2):
        is_child = bool((row.get("sub_item") or "").strip()) and \
            "分组行" not in (row.get("sub_item") or "")
        for col in REQUIRED:
            if is_child and col == "quality_standard":
                continue
            if not (row.get(col) or "").strip():
                errors.append(f"第 {i} 行 {col} 为空")
        if (row.get("category") or "") not in CATEGORIES:
            errors.append(f"第 {i} 行 category 非法：{row.get('category')!r}")
        if (row.get("verification") or "") not in VERIFICATIONS:
            errors.append(f"第 {i} 行 verification 非法：{row.get('verification')!r}")
        clause = (row.get("clause_no") or "").strip()
        if clause and not CLAUSE_RE.match(clause):
            errors.append(f"第 {i} 行 clause_no 格式异常：{clause!r}")
        raw_seq = (row.get("seq") or "").strip()
        try:
            seq = int(raw_seq)
        except ValueError:
            errors.append(f"第 {i} 行 seq 不是整数：{raw_seq!r}")
            seq = -1
        if clause:
            previous = seq_by_clause.setdefault(clause, seq)
            if previous != seq:
                errors.append(
                    f"第 {i} 行条款 {clause} 的 seq 不一致：{seq} != {previous}"
                )
        if (row.get("lot_id") or "") != lot_id:
            errors.append(f"第 {i} 行 lot_id 与其他行不一致")
        if (row.get("standard_code") or "") != first.get("standard_code", ""):
            errors.append(f"第 {i} 行 standard_code 与其他行不一致")

    # seq 是「条款序号」，同一条款的子行共用父行 seq，所以按条款去重后应连续。
    clause_seqs = set(seq_by_clause.values())
    expected_seq = set(range(1, len(clause_seqs) + 1))
    if clause_seqs != expected_seq:
        errors.append(
            f"条款 seq 不是 1..{len(clause_seqs)} 连续：缺 "
            f"{sorted(expected_seq - clause_seqs)}，多 {sorted(clause_seqs - expected_seq)}"
        )

    # 分组行：`sub_item` 含「分组行」，其后紧跟同一 clause_no 的子行。
    for i, row in enumerate(rows):
        sub_item = (row.get("sub_item") or "").strip()
        if "分组行" not in sub_item:
            # 普通条文行不允许带偏差；子行（sub_item 非空）才允许。
            if not sub_item and (row.get("allowed_deviation") or "").strip():
                errors.append(
                    f"第 {i + 2} 行不是子行，却填了 allowed_deviation="
                    f"{row['allowed_deviation']!r}"
                )
            continue
        clause = row.get("clause_no")
        children = []
        for nxt in rows[i + 1:]:
            if nxt.get("clause_no") != clause:
                break
            sub = (nxt.get("sub_item") or "").strip()
            if sub and "分组行" not in sub:
                children.append(nxt)
            else:
                break
        if not children:
            errors.append(f"第 {i + 2} 行分组行 {clause} 后面没有子行")
        for child in children:
            if not (child.get("allowed_deviation") or "").strip():
                errors.append(
                    f"子行 {child.get('clause_no')} / {child.get('sub_item')} "
                    "缺少 allowed_deviation"
                )
            for col in ("inspection_method", "inspection_quantity"):
                if not (child.get(col) or "").strip():
                    errors.append(
                        f"子行 {child.get('clause_no')} / {child.get('sub_item')} "
                        f"缺少 {col}"
                    )

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="检验批 CSV 结构自检")
    parser.add_argument("csv_path")
    args = parser.parse_args()

    errors = validate(args.csv_path)
    with open(args.csv_path, encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    by_category: dict[str, int] = {}
    for row in rows:
        key = row.get("category", "")
        by_category[key] = by_category.get(key, 0) + 1

    print(f"{args.csv_path}: {len(rows)} 行，{len(rows[0]) if rows else 0} 列")
    print("分类：" + "，".join(f"{k} {v}" for k, v in sorted(by_category.items())))
    if errors:
        print(f"\n发现 {len(errors)} 个问题：")
        for err in errors:
            print(f"  - {err}")
        return 1
    print("结构自检通过（未校验条文内容是否正确）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
