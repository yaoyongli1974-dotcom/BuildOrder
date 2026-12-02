"""5000 行 / 200 列导入上限：超限必须截断并给出显式告警，禁止静默丢数据。"""
import io

from openpyxl import Workbook

from app.core.config import settings
from app.services.xlsx_service import parse_workbook


def _workbook_bytes(rows: int, cols: int) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.cell(row=1, column=1, value="表头")
    ws.cell(row=rows, column=cols, value="末格")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_rows_over_limit_are_truncated_with_warning():
    limit = settings.MAX_IMPORT_ROWS
    parsed = parse_workbook(_workbook_bytes(limit + 1, 1), "big.xlsx")
    assert parsed["row_count"] == limit
    assert parsed["sheets"][0]["rows"] == limit
    assert any(f"超过 {limit} 行上限" in w for w in parsed["warnings"])


def test_cols_over_limit_are_truncated_with_warning():
    limit = settings.MAX_IMPORT_COLS
    parsed = parse_workbook(_workbook_bytes(2, limit + 1), "wide.xlsx")
    assert parsed["col_count"] == limit
    assert parsed["sheets"][0]["cols"] == limit
    assert any(f"超过 {limit} 列上限" in w for w in parsed["warnings"])


def test_workbook_within_limits_has_no_limit_warning():
    parsed = parse_workbook(_workbook_bytes(10, 5), "ok.xlsx")
    assert parsed["row_count"] == 10
    assert not any("上限" in w for w in parsed["warnings"])
