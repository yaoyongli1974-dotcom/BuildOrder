"""写入 v2.0 P1 陕西房建标准种子数据（最小、可核对、默认不发布）。

设计原则（见 docs/product/v2.0-assessment/14-standard-and-template-governance.md）：
1. 只写“标准主数据 + 标准包骨架”，不生成任何目录节点或资料模板，避免伪造合规表格；
2. 所有标准 verification_state 默认 unverified，verification_note 写明未核实的字段；
3. 标准包与标准版本默认 draft，必须由管理员核对官方原文后调用发布接口；
4. DB61/T 5057-2023 因公开检索无法确认，**不写入**。

用法：
    cd backend && python ../scripts/seed_standard_package.py
    cd backend && python ../scripts/seed_standard_package.py --publish   # 仅当已核对原文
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
from app.models.standard import (  # noqa: E402
    Standard,
    StandardSet,
    StandardSetMember,
    StandardVersion,
)

# 名称/编号为公开检索到的信息；发布主体、实施日期、适用范围未取得官方原文。
STANDARDS = [
    {
        "code": "DB 61/T 5121-2025",
        "name": "建筑工程资料管理规程",
        "category": "local",
        "region_code": "610000",
        "professional": "房屋建筑",
        "engineering_type": "房屋建筑工程",
        "verification_state": "unverified",
        "verification_note": (
            "仅编号与名称经公开检索部分核实；发布主体、发布日期、实施日期、"
            "适用范围与现行有效性未取得官方原文，禁止据此宣称合规。"
        ),
        "scope_note": "陕西省地方标准（待核实适用范围）。",
    },
    {
        "code": "GB 50300-2013",
        "name": "建筑工程施工质量验收统一标准",
        "category": "national",
        "region_code": "",
        "professional": "房屋建筑",
        "engineering_type": "房屋建筑工程",
        "verification_state": "unverified",
        "verification_note": "常用国家标准，尚未在库内存放官方原文与实施日期证据。",
        "scope_note": "建筑工程质量验收的统一划分与验收要求（待核验版本有效性）。",
    },
    {
        "code": "GB/T 50328-2014",
        "name": "建设工程文件归档规范",
        "category": "national",
        "region_code": "",
        "professional": "房屋建筑",
        "engineering_type": "房屋建筑工程",
        "verification_state": "unverified",
        "verification_note": "常用归档规范，尚未在库内存放官方原文与实施日期证据。",
        "scope_note": "建设工程文件归档与移交（待核验是否为现行版本）。",
    },
]


def _get_or_create_standard(db, spec: dict) -> Standard:
    row = db.execute(select(Standard).where(Standard.code == spec["code"])).scalar_one_or_none()
    if row:
        return row
    row = Standard(status="draft", created_by="seed", **spec)
    db.add(row)
    db.flush()
    return row


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--publish", action="store_true",
                        help="发布标准版本与标准包（仅当已核对官方原文）")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        standards = [_get_or_create_standard(db, spec) for spec in STANDARDS]

        set_code = "SS-SN-FJ-2025"
        st = db.execute(select(StandardSet).where(
            StandardSet.code == set_code, StandardSet.version == 1)).scalar_one_or_none()
        if st is None:
            st = StandardSet(
                code=set_code, name="陕西省房屋建筑工程资料标准包（骨架）",
                version=1, region_code="610000", professional="房屋建筑",
                engineering_type="房屋建筑工程",
                description=("P1 骨架：仅登记标准引用，目录节点与模板需在核对官方原文后导入。"
                             "不含任何法定资料表格内容。"),
                status="draft", created_by="seed",
            )
            db.add(st)
            db.flush()
            for i, std in enumerate(standards, start=1):
                db.add(StandardSetMember(
                    set_id=st.id, standard_id=std.id,
                    standard_code=std.code, standard_name=std.name,
                    mandatory=True, sort_order=i,
                ))
            db.flush()

        for std in standards:
            has_version = db.execute(select(StandardVersion).where(
                StandardVersion.standard_id == std.id)).scalar_one_or_none()
            if has_version is None:
                db.add(StandardVersion(
                    standard_id=std.id, version_label="pending-verification",
                    status="draft",
                    notes="待取得官方原文后填写版本标识、实施日期与内容摘要。",
                ))

        if args.publish:
            for std in standards:
                versions = db.execute(select(StandardVersion).where(
                    StandardVersion.standard_id == std.id)).scalars().all()
                for v in versions:
                    v.status = "published"
                    v.published_at = utcnow()
                    v.published_by = "seed"
                std.status = "active"
            st.status = "published"
            st.published_at = utcnow()

        db.commit()
        print("STANDARD_SEED_OK")
        print(f"  standards={len(standards)} set={st.code} v{st.version} "
              f"status={st.status} published={args.publish}")
        print("  verification_state=unverified；发布前必须核对官方原文。")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
