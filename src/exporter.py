"""Excel 报价单导出（4 个 Sheet）。

「报价单」采用「输入列 + 公式列」：材质、系数、外径/内径/高、体积覆盖都是
表内可改的输入；密度/材料单价按 E 列材质从「参数说明」查表带出，体积/重量/
成本/单价全部是 Excel 公式。未识别材质时显示「未识别」、单价按 0 计。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Sequence

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from .material import (
    UNRECOGNIZED,
    UNKNOWN_STATUS,
    material_warning,
    strip_unrecognized_warning,
)
from .models import DrawingResult
from .pricing import status_for

HEADER_FILL = PatternFill("solid", fgColor="1F4E78")
HEADER_FONT = Font(color="FFFFFF", bold=True, size=10)
TITLE_FONT = Font(bold=True, size=14, color="1F4E78")
THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
WARN_FILL = PatternFill("solid", fgColor="FFF2CC")
BAD_FILL = PatternFill("solid", fgColor="F8CBAD")
INPUT_FILL = PatternFill("solid", fgColor="FFF9E6")

# 报价单布局：第 1 行标题，第 3 行全局参数，第 5 行表头，第 6 行起数据
GLOBAL_ROW = 3
HEADER_ROW = 5
DATA_START_ROW = 6

QUOTE_HEADERS = [
    ("序号", 6), ("图号", 16), ("品号", 20), ("型号", 18), ("材质", 10),
    ("规格(外径*内径*高)", 22),
    ("外径mm", 10), ("内径mm", 10), ("高mm", 9), ("体积覆盖cm³", 12),
    ("体积cm³", 10), ("密度g/cm³", 11), ("重量g", 10),
    ("材料单价元/kg", 13), ("材料成本元", 12),
    ("最严公差mm", 12), ("精度等级", 10), ("报价系数", 10), ("单价元/件", 12),
    ("状态", 10), ("估算", 8), ("备注", 40),
    ("内部状态", 10), ("内部备注", 40),
]
# 输入列（浅黄底）：E 材质、G/H/I 尺寸、J 体积覆盖、R 报价系数
INPUT_COLS = {5, 7, 8, 9, 10, 18}

# 内部状态/备注列，用公式按 E 列材质切换显示，默认隐藏
INTERNAL_STATUS_COL = 23
INTERNAL_NOTE_COL = 24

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
    ws.row_dimensions[row].height = 36
    ws.freeze_panes = ws.cell(row=row + 1, column=1)


def _put_row(ws, row, values, num_formats=None, fill=None, input_cols=()):
    for c, v in enumerate(values, 1):
        cell = ws.cell(row=row, column=c, value=v)
        cell.border = BORDER
        cell.alignment = Alignment(vertical="center", wrap_text=(c == len(values)))
        if num_formats and c in num_formats:
            cell.number_format = num_formats[c]
        if c in input_cols:
            cell.fill = INPUT_FILL
        elif fill:
            cell.fill = fill


def _fmt_num(v):
    return v if v is not None else ""


def _write_params_sheet(ws, cfg: Dict[str, Any], fixed_fee: float, min_price: float):
    """写「参数说明」并返回材料查表区域的首末行。"""
    pricing_cfg = cfg.get("pricing", {})
    ws["A1"] = "报价参数与公式"
    ws["A1"].font = TITLE_FONT
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=4)
    ws.column_dimensions["A"].width = 26
    ws.column_dimensions["B"].width = 30
    ws.column_dimensions["C"].width = 16
    ws.column_dimensions["D"].width = 40

    r = 3
    ws.cell(row=r, column=1, value="一、报价单公式（对应「报价单」工作表）").font = Font(bold=True, size=11)
    r += 1
    formula_rows = [
        ("体积cm³ (K列)", '=IF(AND(G>0,I>0),IF(J<>"",J,ROUND(PI()/4*(G^2-N(H)^2)*I/1000,3)),"")'),
        ("密度g/cm³ (L列)", '=IF(E="未识别","",IFERROR(VLOOKUP(E,材料表,3,FALSE),""))'),
        ("重量g (M列)", '=IF(OR(K="",L=""),"",ROUND(K*L,2))'),
        ("材料单价元/kg (N列)", '=IF(E="未识别","",IFERROR(VLOOKUP(E,材料表,4,FALSE),""))'),
        ("材料成本元 (O列)", '=IF(OR(M="",N=""),"",ROUND(M/1000*N,2))'),
        ("单价元/件 (S列)", '=IF(OR(E="",E="未识别",O=""),0,ROUND(MAX(O*R+$B$3,$D$3),2))'),
        ("状态 (T列)", '=IF(E="未识别","未识别材质",IF(W="","",W列内部状态))'),
        ("备注 (V列)", '=IF(E="未识别","未识别到材质，请人工选择材质后报价（当前单价按 0 计）",IF(X="","",X列内部备注))'),
        ("合计 (O/S列末行)", "=SUM(数据区)"),
    ]
    for label, formula in formula_rows:
        ws.cell(row=r, column=1, value=label)
        cell = ws.cell(row=r, column=2, value=formula)
        # 这里只是公式说明文字，强制按文本保存，避免 Excel 把未定义的
        # 「材料表/数据区」名称当成真实公式导致文件打不开
        cell.data_type = "s"
        cell.font = Font(name="Consolas", size=9)
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=4)
        r += 1

    r += 1
    ws.cell(row=r, column=1, value="二、材料参数（报价单 L/N 列按 E 列材质查表带出）").font = Font(bold=True, size=11)
    r += 1
    for c, name in enumerate(["材质代码", "名称", "密度g/cm³", "单价元/kg"], 1):
        cell = ws.cell(row=r, column=c, value=name)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.border = BORDER
        cell.alignment = Alignment(horizontal="center")
    r += 1

    first = r
    material_rows = [(UNRECOGNIZED, "未识别（请手动选择）", None, None)]
    for key, val in cfg.get("materials", {}).get("materials", {}).items():
        material_rows.append((key, val.get("label", ""), val.get("density_g_cm3"), val.get("price_per_kg")))
    for key, label, density, price in material_rows:
        ws.cell(row=r, column=1, value=key).border = BORDER
        ws.cell(row=r, column=2, value=label).border = BORDER
        c = ws.cell(row=r, column=3, value=density)
        c.number_format = "0.000"
        c.border = BORDER
        c = ws.cell(row=r, column=4, value=price)
        c.number_format = "0.00"
        c.border = BORDER
        r += 1
    last = r - 1

    r += 1
    ws.cell(row=r, column=1, value="三、精度系数（报价单 R 列按 IT 等级带出）").font = Font(bold=True, size=11)
    r += 1
    for c, name in enumerate(["IT 等级", "系数", "", ""], 1):
        if name:
            cell = ws.cell(row=r, column=c, value=name)
            cell.fill = HEADER_FILL
            cell.font = HEADER_FONT
            cell.border = BORDER
            cell.alignment = Alignment(horizontal="center")
    r += 1
    for item in pricing_cfg.get("precision_coeff", []):
        ws.cell(row=r, column=1, value=f"IT{item.get('grade')}").border = BORDER
        c = ws.cell(row=r, column=2, value=item.get("coeff"))
        c.number_format = "0.00"
        c.border = BORDER
        r += 1

    r += 1
    ws.cell(row=r, column=1, value="四、其他参数").font = Font(bold=True, size=11)
    r += 1
    for label, value in [
        ("固定附加费(元/件)", fixed_fee),
        ("最低单价(元/件)", min_price),
        ("默认精度等级", pricing_cfg.get("default_grade", "")),
        ("未识别材质处理", "显示「未识别」，单价按 0 计，需人工选择"),
    ]:
        ws.cell(row=r, column=1, value=label)
        ws.cell(row=r, column=2, value=value)
        r += 1

    r += 1
    ws.cell(
        row=r, column=1,
        value="说明：系数已包含磨削/加工费；参数为占位值时请按财务数据在「参数设置」页替换。",
    ).font = Font(color="C00000")
    return first, last


def export_quote(results: Sequence[DrawingResult], path: str | Path, cfg: Dict[str, Any]) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()

    # 先建好 4 个工作表，保证顺序，并提前写「参数说明」以取得材料查表区域
    ws = wb.active
    ws.title = "报价单"
    ws2 = wb.create_sheet("尺寸明细")
    ws3 = wb.create_sheet("异常复核")
    ws4 = wb.create_sheet("参数说明")

    pricing_cfg = cfg.get("pricing", {})
    fixed_fee = float(pricing_cfg.get("fixed_fee_per_piece", 0.0) or 0.0)
    min_price = float(pricing_cfg.get("min_unit_price", 0.0) or 0.0)
    mat_first, mat_last = _write_params_sheet(ws4, cfg, fixed_fee, min_price)
    mat_range = f"'参数说明'!$A${mat_first}:$D${mat_last}"
    mat_codes = f"'参数说明'!$A${mat_first}:$A${mat_last}"

    # ---------------- Sheet1 报价单（输入 + 公式）
    ncols = len(QUOTE_HEADERS)
    last_col = get_column_letter(ncols)

    ws["A1"] = "零件报价单"
    ws["A1"].font = TITLE_FONT
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ncols)
    ws["A1"].alignment = Alignment(horizontal="center")
    ws.row_dimensions[1].height = 26

    ws["A2"] = (
        "浅黄色底纹为输入格；E 列下拉选择材质后，密度/单价/重量/成本/单价自动计算；"
        "材质为「未识别」时单价按 0 计。"
    )
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=ncols)
    ws["A2"].alignment = Alignment(horizontal="left", vertical="center")
    ws["A2"].font = Font(italic=True, color="7F6000")

    ws.cell(row=GLOBAL_ROW, column=1, value="固定附加费(元/件)").font = Font(bold=True)
    c = ws.cell(row=GLOBAL_ROW, column=2, value=fixed_fee)
    c.number_format = "0.00"
    c.fill = INPUT_FILL
    c.border = BORDER
    ws.cell(row=GLOBAL_ROW, column=3, value="最低单价(元/件)").font = Font(bold=True)
    c = ws.cell(row=GLOBAL_ROW, column=4, value=min_price)
    c.number_format = "0.00"
    c.fill = INPUT_FILL
    c.border = BORDER
    ws.cell(
        row=GLOBAL_ROW, column=5,
        value="公式引用：单价 = MAX(材料成本 × 报价系数 + $B$3, $D$3)",
    ).font = Font(color="808080")
    ws.merge_cells(
        start_row=GLOBAL_ROW, start_column=5, end_row=GLOBAL_ROW, end_column=ncols
    )

    _style_header(ws, QUOTE_HEADERS, row=HEADER_ROW)

    unknown_prompt = material_warning("none")
    row = DATA_START_ROW
    for i, res in enumerate(results, 1):
        fill = None
        if res.status in ("需复核", "待补参数", "待确认"):
            fill = WARN_FILL
        elif res.status in ("识别失败",):
            fill = BAD_FILL

        coeff = res.coeff if res.coeff is not None else 1.0
        base_warnings = strip_unrecognized_warning(res.warnings)
        note = "；".join(base_warnings)
        failed = res.status == "识别失败"
        base_status = "识别失败" if failed else status_for(
            res.material_key or "?",
            res.unit_price,
            res.spec_estimated,
            base_warnings,
        )
        material = res.material_key or UNRECOGNIZED

        _put_row(
            ws,
            row,
            [
                i,
                res.drawing_no,
                res.part_no,
                res.model,
                material,
                # 规格由尺寸生成，保持文字即可
                f"{res.od:g}*{res.id:g}*{res.height:g}"
                if res.od and res.id and res.height else "",
                _fmt_num(res.od),
                _fmt_num(res.id),
                _fmt_num(res.height),
                _fmt_num(res.volume_override),
                # 体积 cm³：优先用体积覆盖，否则 π/4×(外径²−内径²)×高 /1000
                f'=IF(AND(G{row}>0,I{row}>0),'
                f'IF(J{row}<>"",J{row},'
                f'ROUND(PI()/4*(G{row}^2-N(H{row})^2)*I{row}/1000,3)),"")',
                # 密度 g/cm³：按 E 列材质查「参数说明」材料表
                f'=IF($E{row}="{UNRECOGNIZED}","",'
                f'IFERROR(VLOOKUP($E{row},{mat_range},3,FALSE),""))',
                # 重量 g = 体积 × 密度
                f'=IF(OR(K{row}="",L{row}=""),"",ROUND(K{row}*L{row},2))',
                # 材料单价元/kg：按 E 列材质查表
                f'=IF($E{row}="{UNRECOGNIZED}","",'
                f'IFERROR(VLOOKUP($E{row},{mat_range},4,FALSE),""))',
                # 材料成本 = 重量 ÷ 1000 × 单价
                f'=IF(OR(M{row}="",N{row}=""),"",ROUND(M{row}/1000*N{row},2))',
                _fmt_num(res.tightest_tol),
                f"IT{res.it_grade}" if res.it_grade else "",
                _fmt_num(coeff),
                # 单价：未识别材质直接按 0；否则 MAX(材料成本 × 系数 + 固定附加费, 最低单价)
                f'=IF(OR($E{row}="",$E{row}="{UNRECOGNIZED}",O{row}=""),0,'
                f'ROUND(MAX(O{row}*R{row}+$B$3,$D$3),2))',
                # 状态：选材质后自动恢复内部状态；识别失败保持原状态
                res.status if failed else
                f'=IF($E{row}="{UNRECOGNIZED}","{UNKNOWN_STATUS}",'
                f'IF(W{row}="","",W{row}))',
                "是" if res.spec_estimated else "",
                # 备注：未识别时显示提示，选材质后恢复内部备注；识别失败保留异常信息
                note if failed else
                f'=IF($E{row}="{UNRECOGNIZED}","{unknown_prompt}",'
                f'IF(X{row}="","",X{row}))',
                base_status,
                note,
            ],
            num_formats={
                7: "0.00", 8: "0.00", 9: "0.00", 10: "0.000",
                11: "0.000", 12: "0.000", 13: "0.000",
                14: "0.00", 15: "0.00", 16: "0.000",
                18: "0.00", 19: "0.00",
            },
            fill=fill,
            input_cols=INPUT_COLS,
        )
        row += 1

    last_data_row = row - 1
    total_row = row
    ws.cell(row=total_row, column=1, value="合计")
    ws.cell(row=total_row, column=15, value=f"=SUM(O{DATA_START_ROW}:O{last_data_row})").number_format = "0.00"
    ws.cell(row=total_row, column=19, value=f"=SUM(S{DATA_START_ROW}:S{last_data_row})").number_format = "0.00"
    for c in range(1, ncols + 1):
        cell = ws.cell(row=total_row, column=c)
        cell.border = BORDER
        cell.font = Font(bold=True)

    # 材质下拉：E 列从「参数说明」材料表取值，含「未识别」
    dv = DataValidation(type="list", formula1=mat_codes, allow_blank=False)
    dv.error = "请从下拉列表选择材质"
    dv.errorTitle = "材质无效"
    dv.prompt = "选择材质后，密度/单价/重量/成本/单价自动重算"
    dv.promptTitle = "选择材质"
    ws.add_data_validation(dv)
    if last_data_row >= DATA_START_ROW:
        dv.add(f"E{DATA_START_ROW}:E{last_data_row}")

    # 内部状态/备注列只给公式引用，默认隐藏
    for col in (INTERNAL_STATUS_COL, INTERNAL_NOTE_COL):
        ws.column_dimensions[get_column_letter(col)].hidden = True
        ws.column_dimensions[get_column_letter(col)].width = 12

    ws.auto_filter.ref = f"A{HEADER_ROW}:{last_col}{last_data_row}"
    ws.sheet_view.showGridLines = False

    # ---------------- Sheet2 尺寸明细
    _style_header(ws2, DETAIL_HEADERS)
    row = 2
    for res in results:
        for it in res.items:
            review = "待复核" if it.confidence < 0.8 else ""
            _put_row(
                ws2, row,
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
            row += 1
    ws2.auto_filter.ref = f"A1:{get_column_letter(len(DETAIL_HEADERS))}{max(1, row - 1)}"

    # ---------------- Sheet3 异常复核
    _style_header(ws3, [("文件", 40), ("图号", 18), ("问题", 60), ("建议", 40)])
    row = 2
    for res in results:
        if not res.warnings and res.status == "ok":
            continue
        for w in (res.warnings or ["状态异常"]):
            _put_row(ws3, row, [Path(res.file).name, res.drawing_no, w, "人工核对图纸后修正"], fill=WARN_FILL)
            row += 1
    if row == 2:
        ws3.cell(row=2, column=1, value="无异常")

    # 打开文件时强制重算所有公式
    wb.calculation.fullCalcOnLoad = True

    wb.save(path)
    return path
