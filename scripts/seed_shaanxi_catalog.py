"""写入 v2.0 P1 陕西房建资料目录包骨架（可核对、默认不发布、不含任何表格）。

数据源在 `scripts/catalog_sn_fj.py`，与《目录包结构化草稿》导出脚本共用，避免漂移。

边界（见 docs/product/v2.0-assessment/14-standard-and-template-governance.md）：
1. 只梳理 GB 50300-2013 的“分部—子分部”骨架，并仅为“混凝土结构”提供分项样板；
2. **不写入任何法定表格名称、条文原文、检测数据或模板**；
3. 目录包必须关联标准（本项目要求带地区语义的目录发布前挂 standard_id）；
4. 所有节点 required_qty：分部为 None（不参与计划），子分部/分项为 1（每个部位 1 份）；
5. 默认 draft，必须由管理员核对官方原文后调用发布接口或 --publish。

用法：
    cd backend && python ../scripts/seed_shaanxi_catalog.py
    cd backend && python ../scripts/seed_shaanxi_catalog.py --publish   # 仅当已核对原文
"""
from __future__ import annotations

import argparse
import os
import sys

BACKEND = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend")
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)
os.chdir(BACKEND)

from sqlalchemy import select  # noqa: E402

from app.core.base import utcnow  # noqa: E402
from app.core.database import SessionLocal  # noqa: E402
from app.models.product import CatalogTemplate  # noqa: E402
from app.models.standard import Standard  # noqa: E402

from catalog_sn_fj import (  # noqa: E402
    CATALOG_CODE, CATALOG_NAME, DIVISIONS, STANDARD_CODE, build_items, flatten,
)

__all__ = ["CATALOG_CODE", "CATALOG_NAME", "DIVISIONS", "STANDARD_CODE", "build_items", "main"]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--publish", action="store_true",
                        help="发布目录包（仅当已核对官方原文）")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        standard = db.execute(select(Standard).where(
            Standard.code == STANDARD_CODE)).scalar_one_or_none()
        if standard is None:
            print("CATALOG_SEED_ERROR 缺少标准 GB 50300-2013，请先执行 scripts/seed_standard_package.py")
            return 2

        existing = db.execute(select(CatalogTemplate).where(
            CatalogTemplate.code == CATALOG_CODE)).scalars().all()
        if existing:
            latest = max(existing, key=lambda r: r.version)
            print("CATALOG_SEED_EXISTS")
            print(f"  code={latest.code} latest=v{latest.version} status={latest.status}")
            return 0

        items = build_items()
        row = CatalogTemplate(
            code=CATALOG_CODE, name=CATALOG_NAME, version=1,
            engineering_type="房屋建筑工程",
            region_code="610000", professional_category="房屋建筑",
            standard_id=standard.id,
            description=(
                "依据 GB 50300-2013 分部（子分部）工程划分整理的骨架目录；"
                "未逐条核对官方原文，分项层仅“混凝土结构”样板，且不含任何法定表格与条文内容。"
                "不得据此宣称符合现行规范，使用前必须由专业人员核对并补齐。"
            ),
            items=items, status="draft", created_by="seed",
        )
        db.add(row)
        db.flush()
        flat = len(flatten(items))
        if args.publish:
            db.execute(
                CatalogTemplate.__table__.update().where(
                    CatalogTemplate.code == row.code, CatalogTemplate.status == "published",
                    CatalogTemplate.id != row.id).values(status="archived"))
            row.status = "published"
            row.published_at = utcnow()
        db.commit()
        print("CATALOG_SEED_OK")
        print(f"  code={row.code} v{row.version} nodes={flat} status={row.status} "
              f"standard={standard.code} region=610000")
        print("  未核实：分项层仅样板、无表格、无条文；发布前必须人工核对。")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
