"""Excel 报价单导出（4 个 Sheet）。"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Sequence

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .models import DrawingResult

HEADER_FILL = PatternFill("solid", fgColor="1F4E78")
HEADER_FONT = Font(color="FFFFFF", bold=True, size=10)
TITLE_FONT = Font(bold=True, size=14, color="1F4E78")
THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
WARN_FILL = PatternFill("solid", fgColor="FFF2CC")
BAD_FILL = PatternFill("solid", fgColor="F8CBAD")

QUOTE_HEADERS = [
    ("序号", 6), ("图号", 16), ("品号", 20), ("型号", 18), ("材质", 10),
    ("规格(外径*内径*高)", 22), ("外径mm", 10), ("内径mm", 10), ("高mm", 9),
    ("体积cm³", 10), ("重量g", 10), ("材料单价元/kg", 13), ("材料成本元", 12),
    ("最严公差mm", 12), ("精度等级", 10), ("报价系数", 10), ("单价元/件", 12),
    ("状态", 10), ("估算", 8), ("备注", 40),
]

DETAIL_HEADERS = [
    ("图号", 16), ("型号", 18), ("序号", 6), ("图纸尺寸(原文)", 24),
    ("特征类型", 12), ("公称值", 10), ("上偏差", 10), ("下偏差", 10),
    ("公差带", 10), ("精度等级", 9), ("工艺尺寸", 9), ("形位公差", 12),
    ("基准", 7), ("置信度", 9), ("复核", 8),
]


def _style_header(ws, headers, row=1):
    for c, (name, width) in enumerate(headers, 1):
        cell = ws.cell(row=row, column=c, value=name)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER
        ws.column_dimensions[get_column_letter(c)].width = width
    ws.row_dimensions[row].height = 30
    ws.freeze_panes = ws.cell(row=row + 1, column=1)


def _put_row(ws, row, values, num_formats=None, fill=None):
    for c, v in enumerate(values, 1):
        cell = ws.cell(row=row, column=c, value=v)
        cell.border = BORDER
        cell.alignment = Alignment(vertical="center", wrap_text=(c == len(values)))
        if num_formats and c in num_formats:
            cell.number_format = num_formats[c]
        if fill:
            cell.fill = fill


def _fmt_num(v, digits=3):
    return v if v is not None else ""


def export_quote(results: Sequence[DrawingResult], path: str | Path, cfg: Dict[str, Any]) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()

    # ---------------- Sheet1 报价单
    ws = wb.active
    ws.title = "报价单"
    ws["A1"] = "零件报价单"
    ws["A1"].font = TITLE_FONT
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(QUOTE_HEADERS))
    ws["A1"].alignment = Alignment(horizontal="center")
    ws.row_dimensions[1].height = 26

    _style_header(ws, QUOTE_HEADERS, row=2)
    r = 3
    for i, res in enumerate(results, 1):
        fill = None
        if res.status in ("需复核", "待补参数", "待确认"):
            fill = WARN_FILL
        elif res.status in ("识别失败",):
            fill = BAD_FILL
        spec = ""
        if res.od and res.id and res.height:
            spec = f"{res.od:g}*{res.id:g}*{res.height:g}"
        note = "；".join(res.warnings)
        _put_row(
            ws, r,
            [
                i, res.drawing_no, res.part_no, res.model, res.material_key or res.material, spec,
                _fmt_num(res.od, 2), _fmt_num(res.id, 2), _fmt_num(res.height, 2),
                _fmt_num(res.effective_volume), _fmt_num(res.weight_g, 2),
                _fmt_num(res.price_per_kg, 2), _fmt_num(res.material_cost, 2),
                _fmt_num(res.tightest_tol, 3), f"IT{res.it_grade}" if res.it_grade else "",
                _fmt_num(res.coeff, 2), _fmt_num(res.unit_price, 2),
                res.status, "是" if res.spec_estimated else "", note,
            ],
            num_formats={
                7: "0.00", 8: "0.00", 9: "0.00", 10: "0.000",
                11: "0.00", 12: "0.00", 13: "0.00", 14: "0.000",
                16: "0.00", 17: "0.00",
            },
            fill=fill,
        )
        r += 1

    total_row = r
    ws.cell(row=total_row, column=1, value="合计")
    ws.cell(row=total_row, column=1).font = Font(bold=True)
    ws.cell(row=total_row, column=17, value=f"=SUM(Q3:Q{total_row - 1})").number_format = "0.00"
    for c in range(1, len(QUOTE_HEADERS) + 1):
        ws.cell(row=total_row, column=c).border = BORDER
        ws.cell(row=total_row, column=c).font = Font(bold=True)
    ws.auto_filter.ref = f"A2:{get_column_letter(len(QUOTE_HEADERS))}{total_row - 1}"

    # ---------------- Sheet2 尺寸明细
    ws2 = wb.create_sheet("尺寸明细")
    _style_header(ws2, DETAIL_HEADERS)
    r = 2
    for res in results:
        for it in res.items:
            review = ""
            if it.confidence < 0.8:
                review = "待复核"
            _put_row(
                ws2, r,
                [
                    res.drawing_no, res.model, it.seq, it.raw, it.feature_type,
                    _fmt_num(it.nominal), _fmt_num(it.tol_upper), _fmt_num(it.tol_lower),
                    _fmt_num(it.tolerance), f"IT{it.it_grade}" if it.it_grade else "",
                    "是" if it.is_process else "", it.gdt_symbol, it.datum,
                    round(it.confidence, 2), review,
                ],
                num_formats={6: "0.000", 7: "0.000", 8: "0.000", 9: "0.000"},
                fill=WARN_FILL if review else None,
            )
            r += 1
    ws2.auto_filter.ref = f"A1:{get_column_letter(len(DETAIL_HEADERS))}{max(1, r - 1)}"

    # ---------------- Sheet3 异常复核
    ws3 = wb.create_sheet("异常复核")
    _style_header(ws3, [("文件", 40), ("图号", 18), ("问题", 60), ("建议", 40)])
    r = 2
    for res in results:
        if not res.warnings and res.status == "ok":
            continue
        for w in (res.warnings or ["状态异常"]):
            _put_row(ws3, r, [Path(res.file).name, res.drawing_no, w, "人工核对图纸后修正"], fill=WARN_FILL)
            r += 1
    if r == 2:
        ws3.cell(row=2, column=1, value="无异常")

    # ---------------- Sheet4 参数说明
    ws4 = wb.create_sheet("参数说明")
    ws4["A1"] = "报价参数与公式"
    ws4["A1"].font = TITLE_FONT
    lines = [
        ("计算公式", ""),
        ("体积", "V = π/4 × (外径² − 内径²) × 高  (cm³)"),
        ("重量", "W = V × 密度  (g)"),
        ("材料成本", "C = W ÷ 1000 × 单价  (元)"),
        ("报价", "P = C × 精度系数 + 固定附加费  (元/件)"),
        ("", ""),
        ("材料参数", ""),
    ]
    for k, v in cfg.get("materials", {}).get("materials", {}).items():
        lines.append((k, f"密度 {v.get('density_g_cm3')} g/cm³，单价 {v.get('price_per_kg')} 元/kg"))
    lines.append(("", ""))
    lines.append(("精度系数表", ""))
    for row in cfg.get("pricing", {}).get("precision_coeff", []):
        lines.append((f"IT{row.get('grade')}", f"×{row.get('coeff')}"))
    lines.append(("", ""))
    lines.append(("说明", "系数已包含磨削/加工费；参数为占位值，请按财务数据在 config/*.yaml 中替换。"))
    lines.append(("规格估算", "标题栏无规格时按图纸最大尺寸估算外径/内径/高；「估算」列为「是」的行必须人工核对。"))
    for i, (a, b) in enumerate(lines, 2):
        ws4.cell(row=i, column=1, value=a).font = Font(bold=bool(b) and not a.startswith("IT"))
        ws4.cell(row=i, column=2, value=b)
    ws4.column_dimensions["A"].width = 18
    ws4.column_dimensions["B"].width = 80

    wb.save(path)
    return path
