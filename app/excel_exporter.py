"""全公式 4-Sheet 联动 Excel 报价单生成器（兼容 MS Excel 与 WPS）。"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any, Dict, List

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from app.models import AppConfig, DrawingItem, StageReview
from app.process_engine import compute_drawing_process, resolve_effective_press_mode, find_material_spec


def _build_styles() -> Dict[str, Any]:
    thin = Side(style="thin", color="CBD5E1")
    med = Side(style="medium", color="1E3A8A")
    return {
        "border": Border(left=thin, right=thin, top=thin, bottom=thin),
        "total_border": Border(left=thin, right=thin, top=med, bottom=med),
        "title_font": Font(name="微软雅黑", size=15, bold=True, color="0F172A"),
        "sec_font": Font(name="微软雅黑", size=11, bold=True, color="FFFFFF"),
        "hdr_font": Font(name="微软雅黑", size=10, bold=True, color="FFFFFF"),
        "sub_hdr_font": Font(name="微软雅黑", size=10, bold=True, color="1E293B"),
        "body_font": Font(name="微软雅黑", size=10, color="0F172A"),
        "input_font": Font(name="微软雅黑", size=10, color="1D4ED8"),
        "formula_font": Font(name="微软雅黑", size=10, color="0F172A"),
        "total_font": Font(name="微软雅黑", size=10, bold=True, color="991B1B"),
        "hdr_fill": PatternFill("solid", fgColor="1E3A8A"),
        "sec_fill": PatternFill("solid", fgColor="334155"),
        "input_fill": PatternFill("solid", fgColor="EFF6FF"),
        "formula_fill": PatternFill("solid", fgColor="F8FAFC"),
        "price_fill": PatternFill("solid", fgColor="ECFDF5"),
        "total_fill": PatternFill("solid", fgColor="FEF2F2"),
        "center": Alignment(horizontal="center", vertical="center", wrap_text=True),
        "left": Alignment(horizontal="left", vertical="center", wrap_text=True),
        "right": Alignment(horizontal="right", vertical="center", wrap_text=True),
    }


def _write_config_sheet(wb: openpyxl.Workbook, config: AppConfig, st: Dict[str, Any]) -> Dict[str, Any]:
    """写入 Sheet 3 `参数与系数配置`，并返回全部引用坐标字典 ref_map。"""
    ws = wb.create_sheet("参数与系数配置")
    ref: Dict[str, Any] = {}
    sheet_q = "'参数与系数配置'"

    ws.merge_cells("A1:Q1")
    ws["A1"] = "机加工报价参数与工艺系数配置中心（修改此处任意黄色/蓝色基础参数，所有报价公式自动重算）"
    ws["A1"].font = st["title_font"]
    ws["A1"].alignment = st["left"]
    ws.row_dimensions[1].height = 30

    # --- 区块 A：商务与全局费率 (A3:B10) ---
    ws.merge_cells("A3:B3")
    ws["A3"] = "一、商务与全局费率"
    ws["A3"].font = st["sec_font"]
    ws["A3"].fill = st["sec_fill"]
    ws["A3"].alignment = st["left"]

    p = config.pricing
    biz_items = [
        ("tax_rate", "增值税率", p.tax_rate, "0.00%"),
        ("profit_rate", "期望利润率", p.profit_rate, "0.00%"),
        ("mgmt_rate", "管理/运营费率", p.mgmt_rate, "0.00%"),
        ("mat_util", "材料下料/料损系数", p.material_util_factor, "0.00"),
        ("min_price", "最低单价保护(元)", p.min_unit_price, "0.00"),
        ("currency", "报价币种", p.currency, "@"),
    ]
    for idx, (key, label, val, num_fmt) in enumerate(biz_items, start=4):
        ws.cell(idx, 1, label).font = st["sub_hdr_font"]
        ws.cell(idx, 1).border = st["border"]
        c = ws.cell(idx, 2, val)
        c.font = st["input_font"]
        c.fill = st["input_fill"]
        c.border = st["border"]
        c.number_format = num_fmt
        c.alignment = st["right"] if num_fmt != "@" else st["center"]
        ref[key] = f"{sheet_q}!$B${idx}"

    # --- 区块 B：工序基础费率与标准附加费 (D3:E20) ---
    ws.merge_cells("D3:E3")
    ws["D3"] = "二、工序单价与标准附加费"
    ws["D3"].font = st["sec_font"]
    ws["D3"].fill = st["sec_fill"]
    ws["D3"].alignment = st["left"]

    proc_items = [
        ("form_base", "成型基础费(元/件)", p.forming_base_fee),
        ("form_kg", "成型按重费(元/kg)", p.forming_per_kg_fee),
        ("iso_coeff", "等静压成型系数", p.isostatic_coeff),
        ("hd_coeff", "高密度(1.97-1.99)系数", p.high_density_coeff),
        ("sinter_kg", "烧结费(元/kg)", p.sintering_per_kg_fee),
        ("turn_base", "车铣基础费(元/件)", p.turning_base_fee),
        ("turn_cm3", "车铣体积费(元/cm3)", p.turning_per_cm3_fee),
        ("step_fee", "单处台阶附加费(元)", p.step_fee),
        ("groove_fee", "单处环槽附加费(元)", p.ring_groove_fee),
        ("hole_fee", "单孔钻铣费(元)", p.hole_fee),
        ("slot_fee", "单槽铣削费(元)", p.slot_fee),
        ("fine_slot_fee", "磨床细铣小槽费(元)", p.fine_mill_slot_fee),
        ("grind_base", "磨削基础费(元/件)", p.grinding_base_fee),
        ("grind_cm2", "磨削面积费(元/cm2)", p.grinding_per_cm2_fee),
        ("full_grind_coeff", "全磨工艺系数", p.full_grind_coeff),
        ("double_grind_fee", "双面磨附加费(元/件)", p.double_face_grind_fee),
        ("polish_single", "单面抛光/2条光带(元)", p.polish_single_fee),
        ("polish_double", "双面抛光/IS-107(元)", p.polish_double_fee),
        ("mark_fee", "打字/批号费(元)", p.laser_mark_fee),
        ("pack_fee", "吸塑/防护包装费(元)", p.blister_pack_fee),
        ("inspect_fee", "全尺寸检验费(元)", p.full_inspect_fee),
    ]
    for idx, (key, label, val) in enumerate(proc_items, start=4):
        ws.cell(idx, 4, label).font = st["sub_hdr_font"]
        ws.cell(idx, 4).border = st["border"]
        c = ws.cell(idx, 5, val)
        c.font = st["input_font"]
        c.fill = st["input_fill"]
        c.border = st["border"]
        c.number_format = "0.00"
        c.alignment = st["right"]
        ref[key] = f"{sheet_q}!$E${idx}"

    # --- 区块 C：材料库与收缩比表 (G3:W...) ---
    mat_start = 4
    ws.merge_cells("G3:V3")
    ws["G3"] = "三、材料库、密度、单价与收缩比标准表 (Q/DX04-38-2025)"
    ws["G3"].font = st["sec_font"]
    ws["G3"].fill = st["sec_fill"]
    ws["G3"].alignment = st["left"]

    mat_headers = [
        "材料名称", "类别", "成品密度", "压制密度", "单价(元/kg)", "难度系数",
        "损耗率", "常规外径收缩", "常规内径收缩", "常规高度收缩",
        "等静压外径收缩", "等静压内径收缩", "等静压高度收缩",
        "槽宽收缩", "额外内外径余量", "强制等静压",
    ]
    for c_off, h in enumerate(mat_headers):
        cell = ws.cell(mat_start, 7 + c_off, h)
        cell.font = st["hdr_font"]
        cell.fill = st["hdr_fill"]
        cell.alignment = st["center"]
        cell.border = st["border"]

    r = mat_start + 1
    for m in config.materials:
        vals = [
            m.name, m.category, m.finished_density, m.pressed_density, m.price_per_kg,
            m.difficulty_factor, m.loss_rate, m.shrink_od, m.shrink_id, m.shrink_h,
            m.iso_shrink_od, m.iso_shrink_id, m.iso_shrink_h, m.slot_width_shrink,
            m.extra_od_id_allowance, "是" if m.force_isostatic else "否",
        ]
        for c_off, v in enumerate(vals):
            cell = ws.cell(r, 7 + c_off, v)
            cell.font = st["input_font"]
            cell.fill = st["input_fill"]
            cell.border = st["border"]
            cell.alignment = st["center"] if isinstance(v, str) else st["right"]
        r += 1
    mat_end = r - 1
    ref["mat_range"] = f"{sheet_q}!$G${mat_start + 1}:$V${mat_end}"
    ref["mat_name_range"] = f"{sheet_q}!$G${mat_start + 1}:$G${mat_end}"

    # --- 区块 D：RBSiC / DX101A 留磨余量阶梯表 (A27:E...) ---
    rb_hdr_row = 27
    ws.merge_cells(f"A{rb_hdr_row - 1}:E{rb_hdr_row - 1}")
    ws.cell(rb_hdr_row - 1, 1, "四、RBSiC / DX101A 留磨余量表 (Q/DX04-39-2025)").font = st["sec_font"]
    ws.cell(rb_hdr_row - 1, 1).fill = st["sec_fill"]

    for c_off, h in enumerate(["径下限>", "径上限<=", "内外径余量", "高<=30余量", "高>30余量"]):
        cell = ws.cell(rb_hdr_row, 1 + c_off, h)
        cell.font = st["hdr_font"]
        cell.fill = st["hdr_fill"]
        cell.border = st["border"]
        cell.alignment = st["center"]

    rb_r = rb_hdr_row + 1
    for row in sorted(config.rbsic_allowances, key=lambda x: x.d_min):
        for c_off, v in enumerate([row.d_min, row.d_max, row.od_id_allowance, row.h_le30_allowance, row.h_gt30_allowance]):
            cell = ws.cell(rb_r, 1 + c_off, v)
            cell.font = st["input_font"]
            cell.fill = st["input_fill"]
            cell.border = st["border"]
            cell.alignment = st["right"]
        rb_r += 1
    rb_end = rb_r - 1
    ref["rb_dmin"] = f"{sheet_q}!$A${rb_hdr_row + 1}:$A${rb_end}"
    ref["rb_odid"] = f"{sheet_q}!$C${rb_hdr_row + 1}:$C${rb_end}"
    ref["rb_hle30"] = f"{sheet_q}!$D${rb_hdr_row + 1}:$D${rb_end}"
    ref["rb_hgt30"] = f"{sheet_q}!$E${rb_hdr_row + 1}:$E${rb_end}"

    # --- 区块 E：SSiC 内外径余量阶梯表 (G27:I...) & 端面余量简表 (K27:N...) ---
    ws.merge_cells(f"G{rb_hdr_row - 1}:I{rb_hdr_row - 1}")
    ws.cell(rb_hdr_row - 1, 7, "五、SSiC 内外径余量表 (Q/DX04-40-2025)").font = st["sec_font"]
    ws.cell(rb_hdr_row - 1, 7).fill = st["sec_fill"]
    for c_off, h in enumerate(["径下限>", "径上限<=", "内外径余量"]):
        cell = ws.cell(rb_hdr_row, 7 + c_off, h)
        cell.font = st["hdr_font"]
        cell.fill = st["hdr_fill"]
        cell.border = st["border"]
        cell.alignment = st["center"]

    ss_r = rb_hdr_row + 1
    for row in sorted(config.ssic_od_id_allowances, key=lambda x: x.d_min):
        for c_off, v in enumerate([row.d_min, row.d_max, row.od_id_allowance]):
            cell = ws.cell(ss_r, 7 + c_off, v)
            cell.font = st["input_font"]
            cell.fill = st["input_fill"]
            cell.border = st["border"]
            cell.alignment = st["right"]
        ss_r += 1
    ss_end = ss_r - 1
    ref["ss_dmin"] = f"{sheet_q}!$G${rb_hdr_row + 1}:$G${ss_end}"
    ref["ss_odid"] = f"{sheet_q}!$I${rb_hdr_row + 1}:$I${ss_end}"

    # SSiC 端面余量按外径档（高<=30与高>30代表值，匹配 Q/DX04-40-2025）
    ws.merge_cells(f"K{rb_hdr_row - 1}:N{rb_hdr_row - 1}")
    ws.cell(rb_hdr_row - 1, 11, "六、SSiC 端面余量表 (Q/DX04-40-2025)").font = st["sec_font"]
    ws.cell(rb_hdr_row - 1, 11).fill = st["sec_fill"]
    for c_off, h in enumerate(["外径下限>", "壁厚<=8双面", "壁厚>8且高>10", "高>30双面"]):
        cell = ws.cell(rb_hdr_row, 11 + c_off, h)
        cell.font = st["hdr_font"]
        cell.fill = st["hdr_fill"]
        cell.border = st["border"]
        cell.alignment = st["center"]

    # 按外径唯一分组写入
    od_buckets = [0, 120, 180, 250, 300, 350, 400, 450, 500, 550]
    sf_r = rb_hdr_row + 1
    for dmin in od_buckets:
        le30 = next((x for x in config.ssic_face_allowances if x.d_min == dmin and x.h_min == 0), None)
        gt30 = next((x for x in config.ssic_face_allowances if x.d_min == dmin and x.h_min >= 30), le30)
        if not le30:
            continue
        vals = [dmin, le30.double_thin_wall, le30.double_thick_wall, gt30.double_thin_wall if gt30 else le30.double_thin_wall]
        for c_off, v in enumerate(vals):
            cell = ws.cell(sf_r, 11 + c_off, v)
            cell.font = st["input_font"]
            cell.fill = st["input_fill"]
            cell.border = st["border"]
            cell.alignment = st["right"]
        sf_r += 1
    sf_end = sf_r - 1
    ref["sf_dmin"] = f"{sheet_q}!$K${rb_hdr_row + 1}:$K${sf_end}"
    ref["sf_thin"] = f"{sheet_q}!$L${rb_hdr_row + 1}:$L${sf_end}"
    ref["sf_thick"] = f"{sheet_q}!$M${rb_hdr_row + 1}:$M${sf_end}"
    ref["sf_hgt30"] = f"{sheet_q}!$N${rb_hdr_row + 1}:$N${sf_end}"

    # --- 区块 F：公差 / 形位 / 粗糙度 / 批量阶梯系数 (P27:S...) ---
    ws.merge_cells(f"P{rb_hdr_row - 1}:S{rb_hdr_row - 1}")
    ws.cell(rb_hdr_row - 1, 16, "七、精度与批量阶梯系数").font = st["sec_font"]
    ws.cell(rb_hdr_row - 1, 16).fill = st["sec_fill"]
    for c_off, h in enumerate(["项目档位", "阈值", "倍率系数", "附加费(元)"]):
        cell = ws.cell(rb_hdr_row, 16 + c_off, h)
        cell.font = st["hdr_font"]
        cell.fill = st["hdr_fill"]
        cell.border = st["border"]
        cell.alignment = st["center"]

    tr_r = rb_hdr_row + 1
    dim_sorted = sorted(p.dim_tol_tiers, key=lambda x: x.threshold)
    geom_sorted = sorted(p.geom_tol_tiers, key=lambda x: x.threshold)
    ra_sorted = sorted(p.ra_tiers, key=lambda x: x.threshold)
    qty_sorted = sorted(p.qty_tiers, key=lambda x: x.threshold, reverse=True)

    ref["dim_tiers"] = []
    for t in dim_sorted:
        for c_off, v in enumerate(["尺寸公差:" + t.label, t.threshold, t.factor, t.extra_fee]):
            cell = ws.cell(tr_r, 16 + c_off, v)
            cell.font = st["input_font"]
            cell.fill = st["input_fill"]
            cell.border = st["border"]
        ref["dim_tiers"].append((f"{sheet_q}!$Q${tr_r}", f"{sheet_q}!$R${tr_r}", f"{sheet_q}!$S${tr_r}"))
        tr_r += 1

    ref["geom_tiers"] = []
    for t in geom_sorted:
        for c_off, v in enumerate(["形位公差:" + t.label, t.threshold, t.factor, t.extra_fee]):
            cell = ws.cell(tr_r, 16 + c_off, v)
            cell.font = st["input_font"]
            cell.fill = st["input_fill"]
            cell.border = st["border"]
        ref["geom_tiers"].append((f"{sheet_q}!$Q${tr_r}", f"{sheet_q}!$R${tr_r}", f"{sheet_q}!$S${tr_r}"))
        tr_r += 1

    ref["ra_tiers"] = []
    for t in ra_sorted:
        for c_off, v in enumerate(["粗糙度:" + t.label, t.threshold, t.factor, t.extra_fee]):
            cell = ws.cell(tr_r, 16 + c_off, v)
            cell.font = st["input_font"]
            cell.fill = st["input_fill"]
            cell.border = st["border"]
        ref["ra_tiers"].append((f"{sheet_q}!$Q${tr_r}", f"{sheet_q}!$R${tr_r}", f"{sheet_q}!$S${tr_r}"))
        tr_r += 1

    ref["qty_tiers"] = []
    for t in qty_sorted:
        for c_off, v in enumerate(["批量折扣:" + t.label, t.threshold, t.factor, t.extra_fee]):
            cell = ws.cell(tr_r, 16 + c_off, v)
            cell.font = st["input_font"]
            cell.fill = st["input_fill"]
            cell.border = st["border"]
        ref["qty_tiers"].append((f"{sheet_q}!$Q${tr_r}", f"{sheet_q}!$R${tr_r}"))
        tr_r += 1

    # 设置列宽
    col_widths = {
        1: 20, 2: 14, 3: 11, 4: 22, 5: 12, 6: 4,
        7: 25, 8: 10, 9: 10, 10: 10, 11: 12, 12: 10, 13: 10,
        14: 12, 15: 12, 16: 26, 17: 11, 18: 11, 19: 11, 20: 10, 21: 12, 22: 10,
    }
    for col_i, w in col_widths.items():
        ws.column_dimensions[get_column_letter(col_i)].width = w

    return ref


def _nested_upper_if(cell_ref: str, tiers: List[tuple], val_idx: int) -> str:
    """生成按 <= 阈值匹配的嵌套 IF 公式（100% 兼容 Excel 2010+/WPS）。"""
    if not tiers:
        return "1"
    expr = tiers[-1][val_idx]
    for thresh_ref, fac_ref, fee_ref in reversed(tiers[:-1]):
        target = fac_ref if val_idx == 1 else fee_ref
        expr = f"IF({cell_ref}<={thresh_ref},{target},{expr})"
    return expr


def _nested_qty_if(cell_ref: str, tiers: List[tuple]) -> str:
    """生成按 >= 批量阈值匹配的嵌套 IF 公式。"""
    if not tiers:
        return "1"
    expr = tiers[-1][1]
    for thresh_ref, fac_ref in reversed(tiers[:-1]):
        expr = f"IF({cell_ref}>={thresh_ref},{fac_ref},{expr})"
    return expr


def _write_detail_sheet(
    wb: openpyxl.Workbook,
    items: List[DrawingItem],
    config: AppConfig,
    ref: Dict[str, Any],
    st: Dict[str, Any],
) -> int:
    """写入 Sheet 2 `报价计算明细`（全公式列），返回明细数据结束行号。"""
    ws = wb.create_sheet("报价计算明细")
    ws.freeze_panes = "C4"

    ws.merge_cells("A1:BI1")
    ws["A1"] = "机加工报价计算明细表（浅蓝底色为可修改基础参数，其余全部为自动关联公式）"
    ws["A1"].font = st["title_font"]
    ws["A1"].alignment = st["left"]
    ws.row_dimensions[1].height = 28

    # 分组表头 Row 2
    groups = [
        (1, 27, "基础图纸参数（可任意修改，自动驱动下方/右侧重算）", "1D4ED8"),
        (28, 40, "材料与工艺查表参数（公式自动匹配）", "334155"),
        (41, 47, "毛坯尺寸与体积重量（公式自动计算）", "0F766E"),
        (48, 61, "分项费用与最终报价（全公式联动）", "991B1B"),
    ]
    for c1, c2, title, color in groups:
        ws.merge_cells(start_row=2, start_column=c1, end_row=2, end_column=c2)
        cell = ws.cell(2, c1, title)
        cell.font = st["sec_font"]
        cell.fill = PatternFill("solid", fgColor=color)
        cell.alignment = st["center"]
    ws.row_dimensions[2].height = 22

    headers = [
        # 1..27 基础输入列 (A..AA)
        "序号", "图号", "零件名称", "客户单位", "材质", "压制方式设置",
        "外径(mm)", "内径(mm)", "总高(mm)", "形状体积系数", "数量(件)",
        "台阶数", "环槽数", "孔数", "槽数", "磨床铣小槽数",
        "最严尺寸公差", "最严形位公差", "粗糙度Ra", "抛光/光带要求",
        "是否全磨", "是否双面磨", "打字要求", "特殊包装", "全尺寸检验",
        "标准附加系数", "人工微调系数",
        # 28..40 查表派生列 (AB..AN)
        "实际成型方式", "材料类别", "成品密度", "压制密度", "材料单价(元/kg)",
        "材料难度系数", "废品损耗率", "外径收缩比", "内径收缩比", "高度收缩比",
        "外径余量(mm)", "内径余量(mm)", "高度余量(mm)",
        # 41..47 毛坯与物理量 (AO..AU)
        "毛坯外径(mm)", "毛坯内径(mm)", "毛坯高度(mm)",
        "成品净体积(cm3)", "成品净重(g)", "毛坯体积(cm3)", "毛坯重量(g)",
        # 48..60 费用与报价 (AV..BH)
        "材料费(元/件)", "成型烧结费(元/件)", "生坯车铣费(元/件)", "磨削抛光费(元/件)",
        "精度标准综合系数", "标准附加费(元/件)", "单件制造成本", "含损耗成本",
        "管理费", "批量折扣系数", "不含税单价(元)", "含税单价(元)", "不含税小计(元)", "含税小计(元)",
    ]
    # 注意上面总共 61 列 (1..61 -> A..BI)
    for idx, h in enumerate(headers, start=1):
        cell = ws.cell(3, idx, h)
        cell.font = st["hdr_font"]
        cell.fill = st["hdr_fill"]
        cell.alignment = st["center"]
        cell.border = st["border"]
    ws.row_dimensions[3].height = 30

    start_row = 4
    mat_rng = ref["mat_range"]
    for i, item in enumerate(items, start=1):
        r = start_row + i - 1
        compute_drawing_process(item, config)
        inputs = [
            i, item.drawing_no, item.part_name, item.customer_unit, item.material, item.press_mode,
            float(item.od), float(item.id_val), float(item.height), float(item.shape_factor), int(item.quantity),
            int(item.step_count), int(item.ring_groove_count), int(item.hole_count), int(item.slot_count), int(item.fine_mill_slot_count),
            float(item.tightest_dim_tol), float(item.tightest_geom_tol), float(item.surface_ra), item.polish_level,
            "是" if item.is_full_grind else "否",
            "是" if item.is_double_grind else "否",
            "是" if item.has_marking else "否",
            "是" if item.has_special_pack else "否",
            "是" if item.has_full_inspect else "否",
            float(item.extra_std_coeff), float(item.manual_adj_coeff),
        ]
        for c, v in enumerate(inputs, start=1):
            cell = ws.cell(r, c, v)
            cell.font = st["input_font"]
            cell.fill = st["input_fill"]
            cell.border = st["border"]
            cell.alignment = st["center"] if isinstance(v, str) or c in (1, 11, 12, 13, 14, 15, 16) else st["right"]

        # 公式列 (28..61)
        # 28 AB: 实际成型方式
        f_press = (
            f'=IF(F{r}="自动",'
            f'IF(VLOOKUP(E{r},{mat_rng},16,FALSE)="是","等静压",'
            f'IF(VLOOKUP(E{r},{mat_rng},2,FALSE)<>"陶瓷","机加工成形",'
            f'IF(OR(IFERROR(SEARCH("DX101A",E{r}),0)>0,IFERROR(SEARCH("RBSIC",UPPER(E{r})),0)>0),"反应烧结",'
            f'IF(OR(G{r}>=120,I{r}>=30),"等静压","双向压")))),F{r})'
        )
        # 29 AC: 材料类别
        f_cat = f'=VLOOKUP(E{r},{mat_rng},2,FALSE)'
        # 30 AD: 成品密度
        f_fden = f'=VLOOKUP(E{r},{mat_rng},3,FALSE)'
        # 31 AE: 压制密度
        f_pden = f'=VLOOKUP(E{r},{mat_rng},4,FALSE)'
        # 32 AF: 材料单价
        f_mprice = f'=VLOOKUP(E{r},{mat_rng},5,FALSE)'
        # 33 AG: 难度系数
        f_diff = f'=VLOOKUP(E{r},{mat_rng},6,FALSE)'
        # 34 AH: 损耗率
        f_loss = f'=VLOOKUP(E{r},{mat_rng},7,FALSE)'
        # 35 AI: 外径收缩比
        f_sod = f'=IF(AB{r}="等静压",VLOOKUP(E{r},{mat_rng},11,FALSE),IF(AB{r}="双向压(高密度1.97-1.99)",1.19,VLOOKUP(E{r},{mat_rng},8,FALSE)))'
        # 36 AJ: 内径收缩比
        f_sid = f'=IF(AB{r}="等静压",VLOOKUP(E{r},{mat_rng},12,FALSE),IF(AB{r}="双向压(高密度1.97-1.99)",1.186,VLOOKUP(E{r},{mat_rng},9,FALSE)))'
        # 37 AK: 高度收缩比
        f_sh = f'=IF(AB{r}="等静压",VLOOKUP(E{r},{mat_rng},13,FALSE),IF(AB{r}="双向压(高密度1.97-1.99)",1.2,VLOOKUP(E{r},{mat_rng},10,FALSE)))'

        # 38 AL: 外径余量 (按类别查 RBSiC 或 SSiC 表 + 额外余量)
        is_rb_expr = f'OR(IFERROR(SEARCH("DX101A",E{r}),0)>0,IFERROR(SEARCH("RBSIC",UPPER(E{r})),0)>0)'
        f_aod = (
            f'=IF(AC{r}<>"陶瓷",1,'
            f'IF({is_rb_expr},INDEX({ref["rb_odid"]},MATCH(MAX(0,G{r}-0.001),{ref["rb_dmin"]},1)),'
            f'INDEX({ref["ss_odid"]},MATCH(MAX(0,G{r}-0.001),{ref["ss_dmin"]},1))+VLOOKUP(E{r},{mat_rng},15,FALSE)))'
        )
        # 39 AM: 内径余量
        f_aid = (
            f'=IF(H{r}<=0,0,IF(AC{r}<>"陶瓷",1,'
            f'IF({is_rb_expr},INDEX({ref["rb_odid"]},MATCH(MAX(0,H{r}-0.001),{ref["rb_dmin"]},1)),'
            f'INDEX({ref["ss_odid"]},MATCH(MAX(0,H{r}-0.001),{ref["ss_dmin"]},1))+VLOOKUP(E{r},{mat_rng},15,FALSE))))'
        )
        # 40 AN: 高度余量
        f_ah = (
            f'=IF(AC{r}<>"陶瓷",1,'
            f'IF({is_rb_expr},IF(I{r}<=30,INDEX({ref["rb_hle30"]},MATCH(MAX(0,G{r}-0.001),{ref["rb_dmin"]},1)),INDEX({ref["rb_hgt30"]},MATCH(MAX(0,G{r}-0.001),{ref["rb_dmin"]},1))),'
            f'IF(I{r}>30,INDEX({ref["sf_hgt30"]},MATCH(MAX(0,G{r}-0.001),{ref["sf_dmin"]},1)),'
            f'IF(AND((G{r}-H{r})/2>8,I{r}>10),INDEX({ref["sf_thick"]},MATCH(MAX(0,G{r}-0.001),{ref["sf_dmin"]},1)),'
            f'INDEX({ref["sf_thin"]},MATCH(MAX(0,G{r}-0.001),{ref["sf_dmin"]},1))))))'
        )

        # 41 AO..47 AU: 毛坯尺寸与体积重量
        f_bod = f'=ROUND((G{r}+AL{r})*AI{r},2)'
        f_bid = f'=ROUND(IF(H{r}>0,MAX(0,(H{r}-AM{r})*AJ{r}),0),2)'
        f_bh = f'=ROUND((I{r}+AN{r})*AK{r},2)'
        f_nvol = f'=ROUND(PI()*(POWER(G{r}/2,2)-POWER(H{r}/2,2))*I{r}*J{r}/1000,3)'
        f_nwt = f'=ROUND(AR{r}*AD{r},2)'
        f_bvol = f'=ROUND(PI()*(POWER(AO{r}/2,2)-POWER(AP{r}/2,2))*AQ{r}/1000,3)'
        f_bwt = f'=ROUND(AT{r}*AE{r},2)'

        # 48 AV..61 BI: 费用与报价
        f_mat_cost = f'=ROUND((AU{r}/1000)*AF{r}*{ref["mat_util"]},2)'
        f_form_cost = (
            f'=ROUND(IF(AC{r}="陶瓷",'
            f'({ref["form_base"]}+(AU{r}/1000)*{ref["form_kg"]})*IF(AB{r}="等静压",{ref["iso_coeff"]},IF(AB{r}="双向压(高密度1.97-1.99)",{ref["hd_coeff"]},1))'
            f'+(AU{r}/1000)*{ref["sinter_kg"]},0),2)'
        )
        f_turn_cost = (
            f'=ROUND(({ref["turn_base"]}+(AT{r}*0.25+MAX(0,AT{r}-AR{r}))*{ref["turn_cm3"]}'
            f'+L{r}*{ref["step_fee"]}+M{r}*{ref["groove_fee"]}+N{r}*{ref["hole_fee"]}+O{r}*{ref["slot_fee"]}+P{r}*{ref["fine_slot_fee"]})*AG{r},2)'
        )
        surf_expr = f'(PI()*G{r}*I{r}+PI()*H{r}*I{r}+2*PI()*(POWER(G{r}/2,2)-POWER(H{r}/2,2)))/100'
        f_grind_cost = (
            f'=ROUND(({ref["grind_base"]}+{surf_expr}*{ref["grind_cm2"]})*IF(U{r}="是",{ref["full_grind_coeff"]},1)*AG{r}'
            f'+IF(V{r}="是",{ref["double_grind_fee"]},0)'
            f'+IF(IFERROR(SEARCH("双面",T{r}),0)>0,{ref["polish_double"]},IF(OR(IFERROR(SEARCH("单面",T{r}),0)>0,IFERROR(SEARCH("光带",T{r}),0)>0),{ref["polish_single"]},0)),2)'
        )

        dim_fac = _nested_upper_if(f"Q{r}", ref["dim_tiers"], 1)
        geom_fac = _nested_upper_if(f"R{r}", ref["geom_tiers"], 1)
        ra_fac = _nested_upper_if(f"S{r}", ref["ra_tiers"], 1)
        f_prec_coeff = f'=ROUND(({dim_fac})*({geom_fac})*({ra_fac})*MAX(0.1,Z{r}),4)'

        dim_fee = _nested_upper_if(f"Q{r}", ref["dim_tiers"], 2)
        geom_fee = _nested_upper_if(f"R{r}", ref["geom_tiers"], 2)
        ra_fee = _nested_upper_if(f"S{r}", ref["ra_tiers"], 2)
        f_extra_fee = (
            f'=ROUND(({dim_fee})+({geom_fee})+({ra_fee})'
            f'+IF(W{r}="是",{ref["mark_fee"]},0)+IF(X{r}="是",{ref["pack_fee"]},0)+IF(Y{r}="是",{ref["inspect_fee"]},0),2)'
        )

        f_mfg = f'=ROUND(AV{r}+AW{r}+(AX{r}+AY{r})*AZ{r}+BA{r},2)'
        f_loss_cost = f'=ROUND(BB{r}/MAX(0.1,1-AH{r}),2)'
        f_mgmt = f'=ROUND(BC{r}*{ref["mgmt_rate"]},2)'
        f_qty_disc = f'={_nested_qty_if(f"K{r}", ref["qty_tiers"])}'
        f_u_excl = f'=ROUND(MAX({ref["min_price"]},(BC{r}+BD{r})*(1+{ref["profit_rate"]})*BE{r}*AA{r}),2)'
        f_u_incl = f'=ROUND(BF{r}*(1+{ref["tax_rate"]}),2)'
        f_sub_excl = f'=ROUND(BF{r}*K{r},2)'
        f_sub_incl = f'=ROUND(BG{r}*K{r},2)'

        formulas = [
            f_press, f_cat, f_fden, f_pden, f_mprice, f_diff, f_loss,
            f_sod, f_sid, f_sh, f_aod, f_aid, f_ah,
            f_bod, f_bid, f_bh, f_nvol, f_nwt, f_bvol, f_bwt,
            f_mat_cost, f_form_cost, f_turn_cost, f_grind_cost,
            f_prec_coeff, f_extra_fee, f_mfg, f_loss_cost, f_mgmt, f_qty_disc,
            f_u_excl, f_u_incl, f_sub_excl, f_sub_incl,
        ]
        for off, formula in enumerate(formulas, start=28):
            cell = ws.cell(r, off, formula)
            cell.font = st["formula_font"]
            cell.fill = st["price_fill"] if off >= 58 else st["formula_fill"]
            cell.border = st["border"]
            cell.alignment = st["center"] if off in (28, 29) else st["right"]
            if off >= 48 and off not in (52, 57):
                cell.number_format = "#,##0.00"
        ws.row_dimensions[r].height = 22

    end_row = start_row + len(items) - 1
    if end_row < start_row:
        end_row = start_row

    # 汇总行
    tot_r = end_row + 1
    ws.cell(tot_r, 1, "合计").font = st["total_font"]
    ws.cell(tot_r, 1).alignment = st["center"]
    ws.cell(tot_r, 11, f"=SUM(K{start_row}:K{end_row})").font = st["total_font"]
    for col_i in (60, 61):
        col_l = get_column_letter(col_i)
        c = ws.cell(tot_r, col_i, f"=SUM({col_l}{start_row}:{col_l}{end_row})")
        c.font = st["total_font"]
        c.number_format = "#,##0.00"
        c.alignment = st["right"]
    for c in range(1, 62):
        cell = ws.cell(tot_r, c)
        cell.fill = st["total_fill"]
        cell.border = st["total_border"]
    ws.row_dimensions[tot_r].height = 24

    # 添加下拉数据验证
    dv_mat = DataValidation(type="list", formula1=f"={ref['mat_name_range']}", allow_blank=False)
    ws.add_data_validation(dv_mat)
    dv_mat.add(f"E{start_row}:E{end_row}")

    dv_press = DataValidation(type="list", formula1='"自动,双向压,双向压(高密度1.97-1.99),等静压,机加工成形"', allow_blank=False)
    ws.add_data_validation(dv_press)
    dv_press.add(f"F{start_row}:F{end_row}")

    dv_polish = DataValidation(type="list", formula1='"无抛光/一般面,单面抛光(2条光带),双面抛光(IS-107)"', allow_blank=False)
    ws.add_data_validation(dv_polish)
    dv_polish.add(f"T{start_row}:T{end_row}")

    dv_yn = DataValidation(type="list", formula1='"是,否"', allow_blank=False)
    ws.add_data_validation(dv_yn)
    for col_l in ("U", "V", "W", "X", "Y"):
        dv_yn.add(f"{col_l}{start_row}:{col_l}{end_row}")

    for c in range(1, 62):
        col_l = get_column_letter(c)
        if c in (2, 3, 5, 20):
            ws.column_dimensions[col_l].width = 22
        elif c in (6, 28):
            ws.column_dimensions[col_l].width = 16
        else:
            ws.column_dimensions[col_l].width = 13

    return end_row


def _write_summary_sheet(
    wb: openpyxl.Workbook,
    items: List[DrawingItem],
    config: AppConfig,
    ref: Dict[str, Any],
    detail_end_row: int,
    st: Dict[str, Any],
    customer_name: str,
    quote_no: str,
    delivery_days: int = 15,
    valid_days: int = 30,
    review: StageReview | None = None,
) -> None:
    """写入 Sheet 1 `报价汇总单`（全公式引用 Sheet 2）。"""
    ws = wb.active
    ws.title = "报价汇总单"

    ws.merge_cells("A1:N1")
    ws["A1"] = f"{config.supplier_name} · 机加工产品报价单"
    ws["A1"].font = st["title_font"]
    ws["A1"].alignment = st["center"]
    ws.row_dimensions[1].height = 34

    rv_text = f"{review.reviewer or '-'} / {review.date or '-'} ({review.status})" if review else "待审核"
    meta_rows = [
        ("报价单号", quote_no, "报价日期", dt.date.today().strftime("%Y-%m-%d"), "增值税率", f"={ref['tax_rate']}"),
        ("客户名称", customer_name, "币    种", f"={ref['currency']}", "制 单 人", config.default_author),
        ("交    期", f"{delivery_days} 天", "报价有效期", f"{valid_days} 天", "报价审核", rv_text),
    ]
    for r_i, (k1, v1, k2, v2, k3, v3) in enumerate(meta_rows, start=2):
        ws.cell(r_i, 1, k1).font = st["sub_hdr_font"]
        ws.merge_cells(start_row=r_i, start_column=2, end_row=r_i, end_column=4)
        ws.cell(r_i, 2, v1).font = st["body_font"]
        ws.cell(r_i, 5, k2).font = st["sub_hdr_font"]
        ws.merge_cells(start_row=r_i, start_column=6, end_row=r_i, end_column=8)
        ws.cell(r_i, 6, v2).font = st["body_font"]
        ws.cell(r_i, 9, k3).font = st["sub_hdr_font"]
        ws.merge_cells(start_row=r_i, start_column=10, end_row=r_i, end_column=14)
        c3 = ws.cell(r_i, 10, v3)
        c3.font = st["body_font"]
        if k3 == "增值税率":
            c3.number_format = "0.00%"
        ws.row_dimensions[r_i].height = 22
        for c in range(1, 15):
            ws.cell(r_i, c).border = st["border"]
            ws.cell(r_i, c).alignment = st["center"]

    headers = [
        "序号", "图号", "零件名称", "客户单位", "材质", "成型工艺",
        "规格(OD*ID*H)", "数量(件)", "净重(g/件)", "毛重(g/件)",
        "不含税单价", "含税单价", "不含税金额", "含税金额",
    ]
    for c, h in enumerate(headers, start=1):
        cell = ws.cell(5, c, h)
        cell.font = st["hdr_font"]
        cell.fill = st["hdr_fill"]
        cell.border = st["border"]
        cell.alignment = st["center"]
    ws.row_dimensions[5].height = 26

    dq = "'报价计算明细'"
    for idx in range(len(items)):
        dr = 4 + idx
        sr = 6 + idx
        row_formulas = [
            f"={dq}!A{dr}",
            f"={dq}!B{dr}",
            f"={dq}!C{dr}",
            f"={dq}!D{dr}",
            f"={dq}!E{dr}",
            f"={dq}!AB{dr}",
            f'={dq}!G{dr}&"*"&{dq}!H{dr}&"*"&{dq}!I{dr}',
            f"={dq}!K{dr}",
            f"={dq}!AS{dr}",
            f"={dq}!AU{dr}",
            f"={dq}!BF{dr}",
            f"={dq}!BG{dr}",
            f"={dq}!BH{dr}",
            f"={dq}!BI{dr}",
        ]
        for c, f in enumerate(row_formulas, start=1):
            cell = ws.cell(sr, c, f)
            cell.font = st["formula_font"]
            cell.border = st["border"]
            cell.alignment = st["right"] if c >= 8 else st["center"]
            if c >= 11:
                cell.number_format = "#,##0.00"
                cell.fill = st["price_fill"]
        ws.row_dimensions[sr].height = 22

    end_sr = max(6, 6 + len(items) - 1)
    tot_sr = end_sr + 1
    ws.merge_cells(f"A{tot_sr}:G{tot_sr}")
    ws.cell(tot_sr, 1, "报价合计").font = st["total_font"]
    ws.cell(tot_sr, 1).alignment = st["center"]
    ws.cell(tot_sr, 8, f"=SUM(H6:H{end_sr})").font = st["total_font"]
    ws.cell(tot_sr, 9, f"=SUMPRODUCT(H6:H{end_sr},I6:I{end_sr})").font = st["total_font"]
    ws.cell(tot_sr, 10, f"=SUMPRODUCT(H6:H{end_sr},J6:J{end_sr})").font = st["total_font"]
    ws.cell(tot_sr, 11, "税额合计:").font = st["total_font"]
    c_tax = ws.cell(tot_sr, 12, f"=N{tot_sr}-M{tot_sr}")
    c_tax.font = st["total_font"]
    c_tax.number_format = "#,##0.00"
    ws.cell(tot_sr, 13, f"=SUM(M6:M{end_sr})").font = st["total_font"]
    ws.cell(tot_sr, 14, f"=SUM(N6:N{end_sr})").font = st["total_font"]
    for c in range(1, 15):
        cell = ws.cell(tot_sr, c)
        cell.fill = st["total_fill"]
        cell.border = st["total_border"]
        if c >= 8:
            cell.alignment = st["right"]
        if c in (13, 14):
            cell.number_format = "#,##0.00"
    ws.row_dimensions[tot_sr].height = 25

    widths = [7, 20, 16, 12, 22, 14, 18, 10, 12, 12, 13, 13, 15, 15]
    for c, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(c)].width = w


def _write_process_features_sheet(
    wb: openpyxl.Workbook,
    items: List[DrawingItem],
    config: AppConfig,
    ref: Dict[str, Any],
    st: Dict[str, Any],
) -> None:
    """写入 Sheet 4 `工艺尺寸与检验明细`（包含参考车铣工艺计算公式、缩公差/磨削标注与附带技术要求）。"""
    ws = wb.create_sheet("工艺尺寸与检验明细")
    ws.merge_cells("A1:M1")
    ws["A1"] = "图纸特征气泡、车铣/磨削工艺尺寸与附带技术要求明细表"
    ws["A1"].font = st["title_font"]
    ws["A1"].alignment = st["left"]
    ws.row_dimensions[1].height = 28

    headers = [
        "图号", "材质", "气泡序号", "原图尺寸标注", "特征类型",
        "名义尺寸(mm)", "是否需磨", "引用余量(mm)", "引用收缩比",
        "公式计算车铣尺寸", "内控缩公差", "磨削尺寸参考", "命中规则依据",
    ]
    for c, h in enumerate(headers, start=1):
        cell = ws.cell(2, c, h)
        cell.font = st["hdr_font"]
        cell.fill = st["hdr_fill"]
        cell.border = st["border"]
        cell.alignment = st["center"]
    ws.row_dimensions[2].height = 24

    mat_rng = ref["mat_range"]
    r = 3
    for item_idx, item in enumerate(items):
        dr = 4 + item_idx
        dq = "'报价计算明细'"
        for idx, feat in enumerate(item.features, start=1):
            ws.cell(r, 1, item.drawing_no).font = st["body_font"]
            ws.cell(r, 2, item.material).font = st["body_font"]
            ws.cell(r, 3, feat.bubble_no or idx).font = st["body_font"]
            ws.cell(r, 4, feat.raw_text).font = st["input_font"]
            ws.cell(r, 5, feat.feature_type).font = st["input_font"]
            ws.cell(r, 6, feat.nominal).font = st["input_font"]
            ws.cell(r, 7, "是" if feat.need_grind else "否").font = st["input_font"]

            # 引用余量
            f_allow = (
                f'=IF(G{r}="否",0,'
                f'IF(OR(E{r}="外径",E{r}="外环槽直径"),{dq}!AL{dr},'
                f'IF(OR(E{r}="内径",E{r}="内环槽直径"),-{dq}!AM{dr},'
                f'IF(OR(E{r}="总高",E{r}="台阶厚度"),{dq}!AN{dr},0))))'
            )
            # 引用收缩比
            f_shrink = (
                f'=IF(OR(E{r}="外径",E{r}="外环槽直径"),{dq}!AI{dr},'
                f'IF(OR(E{r}="内径",E{r}="内环槽直径"),{dq}!AJ{dr},'
                f'IF(OR(E{r}="总高",E{r}="台阶厚度",E{r}="台阶深度"),{dq}!AK{dr},'
                f'VLOOKUP(B{r},{mat_rng},14,FALSE))))'
            )
            f_calc = f'=IF(F{r}<=0,"-",ROUND((F{r}+H{r})*I{r},2))'

            ws.cell(r, 8, f_allow).font = st["formula_font"]
            ws.cell(r, 9, f_shrink).font = st["formula_font"]
            ws.cell(r, 10, f_calc).font = st["formula_font"]
            ws.cell(r, 11, feat.shrunk_tol_text or "").font = st["body_font"]
            ws.cell(r, 12, feat.grind_text or "").font = st["body_font"]
            ws.cell(r, 13, feat.rule_basis or "").font = st["body_font"]
            for c in range(1, 14):
                cell = ws.cell(r, c)
                cell.border = st["border"]
                cell.alignment = st["right"] if c in (6, 8, 9, 10) else (st["left"] if c == 13 else st["center"])
            ws.row_dimensions[r].height = 20
            r += 1

    # 附加图纸附带技术要求区块
    r += 1
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=13)
    ws.cell(r, 1, "二、图纸附带技术要求识别与标注汇总").font = st["sec_font"]
    ws.cell(r, 1).fill = st["sec_fill"]
    ws.cell(r, 1).alignment = st["left"]
    r += 1
    req_hdrs = ["图号", "零件分类", "要求类别", "中文工艺标注内容", "原图依据"]
    for c_i, h_t in enumerate(req_hdrs, start=1):
        cell = ws.cell(r, c_i, h_t)
        cell.font = st["hdr_font"]
        cell.fill = st["hdr_fill"]
        cell.border = st["border"]
        cell.alignment = st["center"]
    r += 1
    for item in items:
        for req in item.requirements:
            if not req.enabled:
                continue
            ws.cell(r, 1, item.drawing_no).font = st["body_font"]
            ws.cell(r, 2, item.part_category).font = st["body_font"]
            ws.cell(r, 3, req.category).font = st["body_font"]
            ws.merge_cells(start_row=r, start_column=4, end_row=r, end_column=8)
            ws.cell(r, 4, req.annotation_text).font = st["body_font"]
            ws.merge_cells(start_row=r, start_column=9, end_row=r, end_column=13)
            ws.cell(r, 9, req.source_text).font = st["body_font"]
            for c_i in range(1, 14):
                ws.cell(r, c_i).border = st["border"]
            r += 1

    widths = [20, 22, 10, 22, 14, 14, 10, 14, 14, 18, 14, 16, 40]
    for c, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(c)].width = w


def export_quote_workbook(
    items: List[DrawingItem],
    config: AppConfig,
    out_path: str | Path,
    customer_name: str | None = None,
    quote_no: str | None = None,
    delivery_days: int = 15,
    valid_days: int = 30,
    review: StageReview | None = None,
) -> Path:
    """生成完整的 4-Sheet 全公式机加工报价单 Excel 文件。"""
    target_items = [it for it in items if it.selected] or list(items)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    wb = openpyxl.Workbook()
    st = _build_styles()
    q_no = quote_no or f"{config.quote_prefix}{dt.datetime.now().strftime('%Y%m%d-%H%M')}"
    cust = customer_name or config.default_customer_name

    ref = _write_config_sheet(wb, config, st)
    detail_end = _write_detail_sheet(wb, target_items, config, ref, st)
    _write_summary_sheet(
        wb, target_items, config, ref, detail_end, st, cust, q_no,
        delivery_days=delivery_days, valid_days=valid_days, review=review,
    )
    _write_process_features_sheet(wb, target_items, config, ref, st)

    # 调整 Sheet 顺序：报价汇总单 -> 报价计算明细 -> 参数与系数配置 -> 工艺尺寸与检验明细
    wb._sheets = [wb["报价汇总单"], wb["报价计算明细"], wb["参数与系数配置"], wb["工艺尺寸与检验明细"]]
    wb.save(str(out))
    return out
