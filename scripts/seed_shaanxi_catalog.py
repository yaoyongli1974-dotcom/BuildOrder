"""写入 v2.0 P1 陕西房建资料目录包骨架（可核对、默认不发布、不含任何表格）。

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

CATALOG_CODE = "CT-SN-FJ-2025"
CATALOG_NAME = "陕西省房屋建筑工程资料目录（骨架）"
STANDARD_CODE = "GB 50300-2013"

# (分部编码, 分部名称, [(子分部编码, 子分部名称, [分项名称...])])
DIVISIONS: list[tuple[str, str, list[tuple[str, str, list[str]]]]] = [
    ("01", "地基与基础", [
        ("01", "地基", []), ("02", "基础", []), ("03", "基坑支护", []),
        ("04", "地下水控制", []), ("05", "土方", []), ("06", "边坡", []),
        ("07", "地下防水", []),
    ]),
    ("02", "主体结构", [
        ("01", "混凝土结构", ["模板", "钢筋", "混凝土", "预应力", "现浇结构", "装配式结构"]),
        ("02", "砌体结构", []), ("03", "钢结构", []), ("04", "钢管混凝土结构", []),
        ("05", "型钢混凝土结构", []), ("06", "铝合金结构", []), ("07", "木结构", []),
    ]),
    ("03", "建筑装饰装修", [
        ("01", "建筑地面", []), ("02", "抹灰", []), ("03", "外墙防水", []),
        ("04", "门窗", []), ("05", "吊顶", []), ("06", "轻质隔墙", []),
        ("07", "饰面板", []), ("08", "饰面砖", []), ("09", "幕墙", []),
        ("10", "涂饰", []), ("11", "裱糊与软包", []), ("12", "细部", []),
    ]),
    ("04", "建筑屋面", [
        ("01", "基层与保护", []), ("02", "保温与隔热", []), ("03", "防水与密封", []),
        ("04", "瓦面与板面", []), ("05", "细部构造", []),
    ]),
    ("05", "建筑给水排水及供暖", [
        ("01", "室内给水系统", []), ("02", "室内排水系统", []), ("03", "室内热水系统", []),
        ("04", "卫生器具", []), ("05", "室内供暖系统", []), ("06", "室外给水系统", []),
        ("07", "室外排水系统", []), ("08", "室外供热系统", []),
        ("09", "建筑饮用水供应系统", []), ("10", "建筑中水系统及雨水利用系统", []),
        ("11", "游泳池及公共浴池水系统", []), ("12", "水景喷泉系统", []),
        ("13", "监测与控制仪表", []),
    ]),
    ("06", "通风与空调", [
        ("01", "送风系统", []), ("02", "排风系统", []), ("03", "防烟排烟系统", []),
        ("04", "除尘系统", []), ("05", "舒适性空调系统", []), ("06", "恒温恒湿空调系统", []),
        ("07", "净化空调系统", []), ("08", "地下人防通风系统", []), ("09", "真空吸尘系统", []),
        ("10", "空调（冷、热）水系统", []), ("11", "冷却水系统", []), ("12", "冷凝水系统", []),
        ("13", "土壤源热泵换热系统", []), ("14", "水源热泵换热系统", []), ("15", "蓄能系统", []),
        ("16", "压缩式制冷（热）设备系统", []), ("17", "吸收式制冷设备系统", []),
        ("18", "多联机（热泵）空调系统", []), ("19", "太阳能供暖空调系统", []),
        ("20", "设备自控系统", []),
    ]),
    ("07", "建筑电气", [
        ("01", "室外电气", []), ("02", "变配电室", []), ("03", "供电干线", []),
        ("04", "电气动力", []), ("05", "电气照明", []), ("06", "备用和不间断电源", []),
        ("07", "防雷及接地", []),
    ]),
    ("08", "智能建筑", [
        ("01", "智能化集成系统", []), ("02", "信息接入系统", []), ("03", "用户电话交换系统", []),
        ("04", "信息网络系统", []), ("05", "综合布线系统", []),
        ("06", "移动通信室内信号覆盖系统", []), ("07", "卫星通信系统", []),
        ("08", "有线电视及卫星电视接收系统", []), ("09", "公共广播系统", []),
        ("10", "会议系统", []), ("11", "信息导引及发布系统", []), ("12", "时钟系统", []),
        ("13", "信息化应用系统", []), ("14", "建筑设备监控系统", []),
        ("15", "火灾自动报警系统", []), ("16", "安全技术防范系统", []),
        ("17", "应急响应系统", []), ("18", "机房", []),
    ]),
    ("09", "建筑节能", [
        ("01", "围护系统节能", []), ("02", "供暖空调设备及管网节能", []),
        ("03", "电气动力节能", []), ("04", "监控系统节能", []), ("05", "可再生能源", []),
    ]),
    ("10", "电梯", [
        ("01", "电力驱动的曳引式或强制式电梯", []), ("02", "液压电梯", []),
        ("03", "自动扶梯", []), ("04", "自动人行道", []),
    ]),
]


def _item(code: str, name: str, sort_order: int, parent_code: str = "",
          required_qty: int | None = None, children: list[dict] | None = None) -> dict:
    node = {
        "code": code, "name": name, "parent_code": parent_code, "sort_order": sort_order,
        "required_qty": required_qty, "default_template_code": "", "standard_clause_refs": [],
    }
    if children:
        node["children"] = children
    return node


def build_items() -> list[dict]:
    items: list[dict] = []
    for d_code, d_name, subs in DIVISIONS:
        children = []
        for s_code, s_name, sub_items in subs:
            node_code = f"SN-FJ-{d_code}-{s_code}"
            child = _item(node_code, s_name, int(s_code), f"SN-FJ-{d_code}", 1)
            if sub_items:
                child["children"] = [
                    _item(f"{node_code}-{i:02d}", name, i, node_code, 1)
                    for i, name in enumerate(sub_items, start=1)
                ]
            children.append(child)
        items.append(_item(f"SN-FJ-{d_code}", d_name, int(d_code), "", None, children))
    return items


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
        flat = 0

        def count(nodes: list[dict]) -> None:
            nonlocal flat
            for n in nodes:
                flat += 1
                count(n.get("children") or [])

        count(items)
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
