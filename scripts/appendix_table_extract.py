"""附录类大表抽取器：行带取图片横线，文字取 PDF 文字层坐标，符号取图片像素。

用途：把 JGJ/T 185-2009 附录 A 表 A.2.1 这类"合并单元格 + ●○ 符号"的大表
转成结构化行，供人工核对后使用。**不生成、不补写任何原文**。

方法：
1. 图片上用暗像素剖面找表格左右边界 L/R；
2. 列边界按相对比例 FRAC 切分（针对本表标定，换表需重新标定）；
3. 行带：在保存列区域检测横线，相邻 ≤18px 合并；
4. 名称/来源/类别：取 pdftotext -bbox 的文字坐标，按行带归集；
5. 四个保存列：按暗像素比例 + 中心像素区分 ●（实心）/○（空心）/＊/空白。

已知局限（实测）：
- 表头横线较弱时，页首第一条数据行会被并进表头区而丢失；
- PDF 自带文字层存在字形混淆（B 被抽成 H/R、全角字母），需按表类别归一；
- 合并单元格的类别列是竖排，需拼接后向下填充。

用法：python3 scripts/appendix_table_extract.py 21 22 23
输出：TSV（page, y0, y1, 类别, 名称, 来源, 施工, 监理, 建设, 城建）
"""
"""附录 A 表 A.2.1 抽取：行带由图片横线确定，文字取 PDF 文字层坐标，符号取图片。

用法: python3 /tmp/extract_textlayer.py 21 [22 ...]
"""
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

from PIL import Image

PDF = os.environ.get("APPENDIX_PDF", "")
IMG = os.environ.get("APPENDIX_IMG", "page-%03d.png")
NS = "{http://www.w3.org/1999/xhtml}"
FRAC = [0.1645, 0.5750, 0.7095, 0.7755, 0.8425, 0.9090]
FW = {chr(0xFF01 + i): chr(0x21 + i) for i in range(94)}


def norm(s):
    s = s.translate(FW)
    s = re.sub(r"[\s\u3000]+", "", s)
    return s.replace("．", ".")


def words(page):
    out = subprocess.run(
        ["pdftotext", "-f", str(page), "-l", str(page), "-bbox", PDF, "-"],
        capture_output=True, text=True).stdout
    root = ET.fromstring(out)
    return [(float(w.get("xMin")), float(w.get("yMin")),
             float(w.get("xMax")), float(w.get("yMax")), w.text or "")
            for w in root.iter(NS + "word")]


def table_bounds(img):
    w, h = img.size
    px = img.load()
    y0, y1 = int(h * 0.26), h - 60
    def prof(xa, xb):
        best, bx = -1, xa
        for x in range(xa, xb):
            c = sum(1 for y in range(y0, y1) if px[x, y][0] < 128)
            if c > best:
                best, bx = c, x
        return best, bx
    _, L = prof(300, 520)
    _, R = prof(w - 460, w - 100)
    return L, R


def hlines(px, x0, x1, y0, y1):
    need = (x1 - x0) * 0.75
    ys = []
    for y in range(y0, y1):
        c = sum(1 for x in range(x0, x1, 2) if px[x, y][0] < 128)
        if c * 2 >= need:
            ys.append(y)
    merged = []
    for y in ys:
        if merged and y - merged[-1][-1] <= 18:
            merged[-1].append(y)
        else:
            merged.append([y])
    return [int(sum(g) / len(g)) for g in merged]


def classify(px, x0, x1, y0, y1):
    area = max((x1 - x0) * (y1 - y0), 1)
    cnt = sum(1 for x in range(x0, x1, 2) for y in range(y0, y1, 2)
              if px[x, y][0] < 128)
    ratio = cnt * 4 / area
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    center = px[cx, cy][0] < 128
    if ratio < 0.003:
        return ""
    if ratio > 0.010 and center:
        return "●"
    if ratio > 0.006 and not center:
        return "○"
    if ratio > 0.010:
        return "＊"
    return ""


def extract(page):
    img = Image.open(IMG % page).convert("RGB")
    px = img.load()
    W, H = img.size
    L, R = table_bounds(img)
    bnd = [L] + [int(L + f * (R - L)) for f in FRAC] + [R]
    scale = W / 1240.0

    ws = words(page)
    lines = hlines(px, bnd[3] + 6, R - 6, int(H * 0.20), H - 40)
    if lines:
        # 表头下边线：首个检测到的横线之上、表头区内的最强横线
        y_lo, y_hi = int(H * 0.18), lines[0] - 15
        best, by = -1, None
        for y in range(y_lo, y_hi):
            c = sum(1 for x in range(bnd[3] + 6, R - 6, 2) if px[x, y][0] < 128)
            if c > best:
                best, by = c, y
        if by and best > (R - bnd[3]) * 0.5:
            lines = [by] + lines

    out = []
    for i in range(len(lines) - 1):
        y0, y1 = lines[i], lines[i + 1]
        if y1 - y0 < 40:
            continue
        cell = [w for w in ws
                if y0 <= (w[1] + w[3]) / 2 * scale <= y1]
        def join(lo, hi):
            picked = [w for w in cell if lo <= (w[0] + w[2]) / 2 * scale <= hi]
            picked.sort(key=lambda r: (round(((r[1] + r[3]) / 2) / 25), r[0]))
            return norm("".join(w[4] for w in picked))

        cat = join(-1, bnd[1])
        name = join(bnd[1], bnd[2])
        src = join(bnd[2], bnd[3])
        yc = (y0 + y1) // 2
        half = max((y1 - y0) // 2 - 8, 8)
        syms = [classify(px, bnd[j] + 8, bnd[j + 1] - 8, yc - half, yc + half)
                for j in range(3, 7)]
        out.append((page, y0, y1, cat, name, src, *syms))
    return out


if __name__ == "__main__":
    if not PDF:
        raise SystemExit("请设置 APPENDIX_PDF 指向 PDF，APPENDIX_IMG 指向页图模板（含 %03d）")
    for p in [int(a) for a in sys.argv[1:]]:
        for row in extract(p):
            print("\t".join(str(c) for c in row))
