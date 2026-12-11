"""DX101A / RBSiC / SSiC 车铣工艺尺寸计算与红章标注引擎。"""

from __future__ import annotations

import re
from typing import List, Tuple

from app.models import (
    AppConfig,
    DrawingItem,
    FeatureAnnotation,
    MaterialSpec,
    StampAnnotation,
)


def find_material_spec(material_name: str, config: AppConfig) -> MaterialSpec:
    """查找材料规格；未命中时模糊匹配或返回第一个材料。"""
    for m in config.materials:
        if m.name == material_name:
            return m
    low = (material_name or "").lower()
    for m in config.materials:
        if m.name.lower() in low or low in m.name.lower():
            return m
    return config.materials[0]


def is_full_grind_unit(unit: str, drawing_no: str, config: AppConfig) -> bool:
    """判断客户单位是否属于全磨单位。"""
    u = (unit or "").strip().upper()
    dno = (drawing_no or "").strip().upper()
    if not u and not dno:
        return False
    for entry in config.full_grind_units:
        eu = entry.strip().upper()
        if not eu:
            continue
        if u == eu or u.startswith(eu):
            return True
    # 规则：以 DX001 开头后面是字母的单位（如 DX001-US-1）
    if re.match(r"^DX001[-_]?[A-Z]", u):
        return True
    # 规则：K49 的 R02-XXX 系列
    if "K49" in u and "R02-" in dno:
        return True
    return False


def resolve_effective_press_mode(item: DrawingItem, mat: MaterialSpec) -> str:
    """判定实际采用的成型/压制方式。"""
    if item.press_mode and item.press_mode != "自动":
        return item.press_mode
    if mat.category != "陶瓷":
        return "机加工成形"
    name_up = mat.name.upper()
    if "DX101A" in name_up or "RBSIC" in name_up:
        return "反应烧结"
    if mat.force_isostatic or "等静压" in name_up:
        return "等静压"
    if item.od >= 120.0 or item.height >= 30.0:
        return "等静压"
    return "双向压"


def is_high_density_candidate(item: DrawingItem, mat: MaterialSpec) -> bool:
    """SSiC 外圆<=120、高度<=15、单边壁厚<=15 时，可出 1.97-1.99 高密度版本。"""
    if "SSIC" not in mat.name.upper() or "+G" in mat.name.upper() or "+P" in mat.name.upper():
        return False
    wall = max(0.0, (item.od - item.id_val) / 2.0)
    return item.od <= 120.0 and item.height <= 15.0 and wall <= 15.0


def lookup_shrinkage(
    item: DrawingItem,
    mat: MaterialSpec,
    effective_press: str,
) -> Tuple[float, float, float, float, float]:
    """返回 (外径收缩比, 内径收缩比, 高度收缩比, 槽宽/孔径收缩比, 槽距/孔距收缩比)。"""
    if item.use_graphite_rod and "SSIC" in mat.name.upper():
        # Q/DX04-38-2025 撑石墨棒产品收缩比标准
        if "1.97" in mat.name or "高密度" in item.press_mode or effective_press == "等静压":
            return (1.183, 1.183, 1.200, 1.183, 1.183)
        if "+G" not in mat.name.upper():
            return (1.196, 1.194, 1.220, 1.200, 1.194)

    if effective_press == "等静压":
        s_od, s_id, s_h = mat.iso_shrink_od, mat.iso_shrink_id, mat.iso_shrink_h
    elif "1.97-1.99" in effective_press:
        s_od, s_id, s_h = 1.190, 1.186, 1.200
    else:
        s_od, s_id, s_h = mat.shrink_od, mat.shrink_id, mat.shrink_h

    slot_w = mat.slot_width_shrink if mat.slot_width_shrink > 0 else s_od
    slot_d = mat.slot_dist_shrink if mat.slot_dist_shrink > 0 else s_id
    return (s_od, s_id, s_h, slot_w, slot_d)


def lookup_allowances(
    item: DrawingItem,
    mat: MaterialSpec,
    config: AppConfig,
) -> Tuple[float, float, float, float, float, float]:
    """返回 (外径余量, 内径余量, 高度双面余量, 槽宽余量, 槽距单边余量, 槽深余量)。"""
    name_up = mat.name.upper()
    wall = max(0.0, (item.od - item.id_val) / 2.0)

    if mat.category != "陶瓷":
        # 金属零件一般单边留0.5~1.0mm，总余量1.0mm
        return (1.0, 1.0, 1.0, 0.2, 0.2, 0.2)

    if "RBSIC" in name_up or "DX101A" in name_up:
        od_allow = 0.4
        for row in config.rbsic_allowances:
            if row.d_min < item.od <= row.d_max or (item.od <= row.d_max and row.d_min == 0):
                od_allow = row.od_id_allowance
                break
        id_allow = od_allow
        if item.id_val > 0:
            for row in config.rbsic_allowances:
                if row.d_min < item.id_val <= row.d_max or (item.id_val <= row.d_max and row.d_min == 0):
                    id_allow = row.od_id_allowance
                    break
        h_allow = 0.5
        for row in config.rbsic_allowances:
            if row.d_min < item.od <= row.d_max or (item.od <= row.d_max and row.d_min == 0):
                h_allow = row.h_le30_allowance if item.height <= 30.0 else row.h_gt30_allowance
                break
        return (od_allow, id_allow, h_allow, 0.0, 0.0, 0.0)

    # SSiC 系列（Q/DX04-40-2025 & Q/DX04-43-2025）
    od_allow = 1.0
    for row in config.ssic_od_id_allowances:
        if row.d_min < item.od <= row.d_max or (item.od <= row.d_max and row.d_min == 0):
            od_allow = row.od_id_allowance
            break
    id_allow = od_allow
    if item.id_val > 0:
        for row in config.ssic_od_id_allowances:
            if row.d_min < item.id_val <= row.d_max or (item.id_val <= row.d_max and row.d_min == 0):
                id_allow = row.od_id_allowance
                break

    od_allow += mat.extra_od_id_allowance
    id_allow += mat.extra_od_id_allowance

    h_allow = 1.0
    for row in config.ssic_face_allowances:
        d_match = (row.d_min < item.od <= row.d_max) or (row.d_min == 0 and item.od <= row.d_max)
        h_match = (row.h_min < item.height <= row.h_max) or (row.h_min == 0 and item.height <= row.h_max)
        if d_match and h_match:
            if wall > 8.0 and item.height > 10.0:
                h_allow = row.double_thick_wall
            else:
                h_allow = row.double_thin_wall
            break

    slot_w, slot_dist_s, slot_depth = 0.6, 0.3, 0.3
    for row in config.ssic_slot_allowances:
        if row.d_min < item.od <= row.d_max or (row.d_min == 0 and item.od <= row.d_max):
            slot_w = row.slot_width
            slot_dist_s = row.slot_dist_single
            slot_depth = row.slot_depth
            break

    return (od_allow, id_allow, h_allow, slot_w, slot_dist_s, slot_depth)


def _format_tol_suffix(tol_u: float, tol_l: float, default_plus: bool = True) -> str:
    """根据成品公差正负决定车制公差记法（补充规则第4条）。"""
    if tol_u > 0 and tol_l < 0:
        return "±0.05"
    if tol_u <= 0 and tol_l < 0:
        return "-0.1"
    if tol_u > 0 and tol_l >= 0:
        return "+0.1"
    return "+0.1" if default_plus else "-0.1"


def _fmt_num(val: float, digits: int = 2) -> str:
    s = f"{val:.{digits}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s


def compute_feature_process_text(
    feat: FeatureAnnotation,
    item: DrawingItem,
    mat: MaterialSpec,
    effective_press: str,
    full_grind: bool,
    shrinks: Tuple[float, float, float, float, float],
    allowances: Tuple[float, float, float, float, float, float],
    config: AppConfig | None = None,
) -> Tuple[str, str]:
    """按 DOCX 工艺计算规则与补充规则生成 (车铣工艺标注, 命中规则说明)。"""
    s_od, s_id, s_h, s_slot_w, s_slot_d = shrinks
    a_od, a_id, a_h, a_slot_w, a_slot_dist_s, _a_slot_depth = allowances
    is_dx101a = "DX101A" in mat.name.upper()
    is_ssic = "SSIC" in mat.name.upper()
    is_rb = ("RBSIC" in mat.name.upper()) or is_dx101a
    std_name = "DX101A退火胀大规则" if is_dx101a else ("Q/DX04-39(RBSiC)" if is_rb else "Q/DX04-40/43(SSiC)")
    ftype = feat.feature_type
    val = feat.nominal

    # 重置动态克兰属性后按需重算
    feat.shrunk_tol_text = ""
    feat.grind_text = ""
    feat.std_annotation = feat.raw_text
    feat.transform_note = ""

    pr = config.process_rules if config else None
    is_crane = bool(item.is_crane_customer and pr and pr.enable_crane_shrink_tol)

    if ftype == "光带":
        spec = pr.is107_mating_ring_spec if (pr and "配合环" in item.part_category) else (pr.is107_seal_ring_spec if pr else "0.076 / 3条光带")
        feat.std_annotation = "3条光带内 ≤0.076" if "3条" in spec else "2条光带内 ≤0.076"
        feat.transform_note = f"{feat.raw_text} → 译为 {feat.std_annotation}"
        return "", f"表面抛光规范: {feat.std_annotation}"

    if ftype == "粗糙度":
        if "MATT" in feat.raw_text.upper() or "哑光" in feat.raw_text:
            feat.std_annotation = "0.178-0.33 哑光"
            feat.transform_note = f"{feat.raw_text} → 译为 0.178-0.33 哑光"
            return "", "TS.G001 哑光表面粗糙度范围 0.178-0.33μm"
        if feat.need_grind or "GRIND" in feat.raw_text.upper():
            feat.std_annotation = f"Ra{_fmt_num(val, 2)} (磨)"
            feat.transform_note = f"{feat.raw_text} → 磨削表面粗糙度 Ra{_fmt_num(val, 2)}"
            return "", f"磨削表面粗糙度 Ra{_fmt_num(val, 2)}"
        feat.std_annotation = f"其余 Ra{_fmt_num(val, 2)}"
        feat.transform_note = f"未注表面粗糙度 → 其余 Ra{_fmt_num(val, 2)}"
        return "", f"其余表面粗糙度 Ra{_fmt_num(val, 2)}"

    if ftype == "形位公差":
        disp_datum = "A" if (is_crane and feat.datum == "Z") else feat.datum
        sym = "◎ Ø" if "◎" in feat.raw_text else ("⊥ " if "⊥" in feat.raw_text else ("↗ " if "↗" in feat.raw_text else "// "))
        feat.std_annotation = f"{sym}{_fmt_num(val, 3)}" + (f" {disp_datum}" if disp_datum else "")
        if is_crane and feat.datum == "Z":
            feat.transform_note = f"{feat.raw_text} → 基准Z规范为A → {feat.std_annotation}"
        else:
            feat.transform_note = f"保留形位公差要求 {feat.std_annotation}"
        return "", f"形位公差 {feat.std_annotation}"

    if ftype == "基准":
        if is_crane and feat.datum == "Z":
            feat.std_annotation = "基准 A (原基准Z)"
            feat.transform_note = "主贴合端面基准 Z → 加工图规范为 A"
        else:
            feat.std_annotation = f"基准 {feat.datum}"
            feat.transform_note = f"保留检验基准 {feat.datum}"
        return "", feat.std_annotation

    if ftype == "圆角":
        is_max = "MAX" in feat.raw_text.upper() or "最大" in feat.raw_text
        feat.std_annotation = f"最大R{_fmt_num(val, 2)}" if is_max else f"R{_fmt_num(val, 2)}"
        feat.transform_note = f"{feat.raw_text} → {feat.std_annotation}"
        return "", f"圆角要求: {feat.std_annotation}"

    if val <= 0:
        return "", ""

    if ftype == "外径":
        if feat.need_grind:
            res = (val + a_od) * s_od
            tol_sfx = "+0.1"
            if is_crane:
                if abs(feat.tol_upper) > 0 and abs(feat.tol_upper + feat.tol_lower) < 1e-6:
                    feat.shrunk_tol_text = f"±{_fmt_num(abs(feat.tol_upper) * pr.crane_sym_tol_ratio, 3)}"
                elif feat.tol_upper == 0 and feat.tol_lower < 0:
                    half_l = abs(feat.tol_lower) * pr.crane_sym_tol_ratio
                    feat.shrunk_tol_text = f"0/-{_fmt_num(half_l, 3)}"
                    if is_dx101a:
                        tol_sfx = "-0.1"
            feat.std_annotation = f"φ{_fmt_num(val, 2)}" + (f" ({feat.shrunk_tol_text})" if feat.shrunk_tol_text else "")
            proc = f"(车φ{_fmt_num(res)}{tol_sfx})"
            basis = f"{std_name}: 需磨外径=({val}+{a_od})×{s_od:.4g}"
            feat.transform_note = f"{feat.raw_text} → 成品{feat.std_annotation} → {proc}"
            return proc, basis
        res = val * s_od
        proc = f"(车φ{_fmt_num(res)}{_format_tol_suffix(feat.tol_upper, feat.tol_lower, True)})"
        feat.std_annotation = f"φ{_fmt_num(val, 2)}"
        feat.transform_note = f"{feat.raw_text} → 不磨直车 {proc}"
        return (
            proc,
            f"{std_name}: 不磨外径={val}×{s_od:.4g}(按成品公差判正负)",
        )

    if ftype == "内径":
        if feat.need_grind:
            extra_id_allow = 0.0
            if is_crane:
                if abs(val - item.id_val) < 0.2 and feat.tol_upper > 0 and feat.tol_lower == 0 and feat.tol_upper <= 0.1:
                    feat.shrunk_tol_text = "+0.03/+0.01"
                    if is_dx101a:
                        extra_id_allow = 0.1
                elif abs(val - item.id_val) < 0.2 and abs(feat.tol_upper) > pr.crane_fit_id_tol:
                    feat.shrunk_tol_text = f"±{_fmt_num(pr.crane_fit_id_tol, 3)}"
                elif abs(feat.tol_upper) > 0 and abs(feat.tol_upper + feat.tol_lower) < 1e-6:
                    feat.shrunk_tol_text = f"±{_fmt_num(abs(feat.tol_upper) * pr.crane_sym_tol_ratio, 3)}"
            res = max(0.1, val - a_id - extra_id_allow) * s_id
            feat.std_annotation = f"φ{_fmt_num(val, 2)}" + (f" ({feat.shrunk_tol_text})" if feat.shrunk_tol_text else "")
            proc = f"(车φ{_fmt_num(res)}+0.1)"
            basis = f"{std_name}: 需磨内径=({val}-{a_id + extra_id_allow:g})×{s_id:.4g}"
            feat.transform_note = f"{feat.raw_text} → 成品{feat.std_annotation} → {proc}"
            return proc, basis
        res = val * s_id
        proc = f"(车φ{_fmt_num(res)}{_format_tol_suffix(feat.tol_upper, feat.tol_lower, False)})"
        feat.std_annotation = f"φ{_fmt_num(val, 2)}"
        feat.transform_note = f"{feat.raw_text} → 不磨直车 {proc}"
        return (
            proc,
            f"{std_name}: 不磨内径={val}×{s_id:.4g}(按成品公差判正负)",
        )

    if ftype == "总高":
        res = (val + (a_h if feat.need_grind else 0.0)) * s_h
        if is_crane and feat.need_grind:
            tol_pos = max(abs(feat.tol_upper), abs(feat.tol_lower), 0.05)
            feat.shrunk_tol_text = f"+{_fmt_num(tol_pos, 3)}/0"
            extra_lap = pr.crane_polish_grind_extra if "AFTER LAPPING" in feat.raw_text.upper() else 0.0
            grind_max = val + tol_pos + extra_lap
            feat.grind_text = f"磨{_fmt_num(grind_max, 2)}+{_fmt_num(pr.crane_polish_grind_extra, 2)}"
        feat.std_annotation = f"{_fmt_num(val, 2)}" + (f" ({feat.shrunk_tol_text})" if feat.shrunk_tol_text else "")
        proc = f"(车{_fmt_num(res)}+0.1)"
        feat.transform_note = f"{feat.raw_text} → 成品{feat.std_annotation}" + (f" → {feat.grind_text}" if feat.grind_text else "") + f" → {proc}"
        return (
            proc,
            f"{std_name}: 总高=({val}+{a_h if feat.need_grind else 0})×{s_h:.4g}"
            + (f"；克兰抛光留余量{feat.grind_text}" if feat.grind_text else ""),
        )

    if ftype == "台阶厚度":
        add_h = a_h if feat.both_ends_grind else (a_h * 0.5)
        if not feat.need_grind:
            add_h = 0.0
        res = (val + add_h) * s_h
        if is_crane and feat.need_grind:
            tol_pos = max(abs(feat.tol_upper), abs(feat.tol_lower), 0.05)
            feat.shrunk_tol_text = f"+{_fmt_num(tol_pos, 3)}/0"
            feat.grind_text = f"磨{_fmt_num(val + tol_pos, 2)}+{_fmt_num(pr.crane_polish_grind_extra, 2)}"
        mode_s = "两端磨(+全余量)" if feat.both_ends_grind else "单端磨(+半余量)"
        return (
            f"(车{_fmt_num(res)}+0.1)",
            f"{std_name}: 台阶厚{mode_s}=({val}+{add_h})×{s_h:.4g}",
        )

    if ftype == "台阶深度":
        if val < 1.0:
            return "(深度<1直接磨)", "补充规则第8条: 台阶深度<1mm直接磨，不写车制尺寸"
        auto_no_grind = (
            (not full_grind)
            and val < 5.0
            and item.od < 220.0
            and item.tightest_geom_tol >= 0.05
        )
        need_grind = feat.need_grind and (not auto_no_grind)
        if need_grind:
            res = val * s_h
            basis = f"{std_name}: 底部需磨台阶深度={val}×{s_h:.4g}"
            proc = f"(车{_fmt_num(res)}+0.1)"
        elif is_dx101a and feat.tol_upper >= 0.2 and feat.tol_lower == 0:
            # DX101A 单向正公差内台阶深度（如 9 +0.3/0）：加总高半余量 +0.1 正偏中值，按铣削标注 (铣9.4+0.1)
            res = (val + a_h * 0.5 + 0.1) * s_h
            basis = f"{std_name}: 单向正公差({val}+{a_h*0.5}+0.1)×{s_h:.4g}"
            proc = f"(铣{_fmt_num(res)}+0.1)"
        else:
            res = (val + a_h * 0.5) * s_h
            reason = "补充规则第1条(深度<5且非全磨/无跳动)" if auto_no_grind else "底部不磨"
            basis = f"{std_name}: {reason}台阶深度=({val}+{a_h*0.5})×{s_h:.4g}"
            proc = f"(车{_fmt_num(res)}+0.1)"
        feat.std_annotation = f"{_fmt_num(val, 2)}" + (f" (+{_fmt_num(feat.tol_upper, 2)}/0)" if feat.tol_upper > 0 and feat.tol_lower == 0 else "")
        feat.transform_note = f"{feat.raw_text} → 留磨面补偿 → {proc}"
        return proc, basis

    if ftype == "外环槽直径":
        if is_ssic:
            return "(内外环槽不用车)", "SSiC补充规则: 内外环形槽不用车"
        res = ((val + a_od) if feat.need_grind else val) * s_od
        return f"(车φ{_fmt_num(res)}+0.1)", f"{std_name}: 外环槽直径"

    if ftype == "外环槽宽度":
        if is_ssic:
            return "(内外环槽不用车)", "SSiC补充规则: 内外环形槽不用车"
        res = ((val - a_h) if feat.need_grind else val) * s_h
        return f"(车{_fmt_num(res)}+0.1)", f"{std_name}: 外环槽宽度"

    if ftype == "外环槽深":
        if is_ssic:
            return "(内外环槽不用车)", "SSiC补充规则: 内外环形槽不用车"
        res = (val if feat.need_grind else (val + a_h * 0.5)) * s_h
        return f"(车{_fmt_num(res)}+0.1)", f"{std_name}: 外环槽深"

    if ftype == "内环槽直径":
        if is_ssic:
            return "(内外环槽不用车)", "SSiC补充规则: 内外环形槽不用车"
        res = ((val - a_id) if feat.need_grind else val) * s_id
        return f"(车φ{_fmt_num(res)}-0.1)", f"{std_name}: 内环槽直径"

    if ftype == "内环槽宽度":
        if is_ssic:
            return "(内外环槽不用车)", "SSiC补充规则: 内外环形槽不用车"
        res = ((val - a_h) if feat.need_grind else val) * s_h
        return f"(车{_fmt_num(res)}+0.1)", f"{std_name}: 内环槽宽度"

    if ftype == "内环槽深":
        if is_ssic:
            return "(内外环槽不用车)", "SSiC补充规则: 内外环形槽不用车"
        res = (val if feat.need_grind else (val + a_h * 0.5)) * s_h
        return f"(车{_fmt_num(res)}+0.1)", f"{std_name}: 内环槽深"

    if ftype == "端面孔中心距":
        factor = 0.9993 if is_dx101a else s_slot_d
        res = val * factor
        rule = "DX101A补充规则第9条: 孔距×0.9993" if is_dx101a else f"{std_name}: 中心距×{factor}"
        return f"(铣/钻{_fmt_num(res, 2)}±0.05)", rule

    if ftype in ("端面孔径", "内槽宽", "外槽宽"):
        if is_ssic and val < 3.0:
            return "(<3mm磨床铣)", "SSiC补充规则: 端面槽/孔径<3mm直接磨床铣"
        if is_ssic and feat.need_grind:
            res = max(0.1, val - a_slot_w) * s_slot_w
            rule = f"SSiC槽孔规则: ({val}-{a_slot_w})×{s_slot_w}"
        else:
            res = val * (1.0 if is_dx101a else s_slot_w)
            rule = "DX101A/RBSiC补充规则第4条: 槽宽和孔径不留余量"
        if ftype == "内槽宽" and ("EQUISPACED" in feat.raw_text.upper() or item.slot_count >= 2):
            sc = item.slot_count or 3
            feat.std_annotation = f"{sc}-{_fmt_num(val, 2)}±0.07 均布"
            proc = f"(铣{sc}-{_fmt_num(res, 2)}±0.07)"
            feat.transform_note = f"{feat.raw_text} → 转为 {feat.std_annotation}（按规则不留余量）"
            return proc, rule
        return f"(铣{_fmt_num(res, 2)}{_format_tol_suffix(feat.tol_upper, feat.tol_lower, True)})", rule

    if ftype == "端面孔深":
        # 端面盲孔深度 = (孔深 + 总高度磨加工余量一半) * 高度收缩比
        res = (val + a_h * 0.5) * s_h
        tol = "+0.1" if item.od <= 100.0 else "±0.05"
        return f"(钻深{_fmt_num(res, 2)}{tol})", f"{std_name}: 端面孔深=({val}+{a_h*0.5})×{s_h:.4g}"

    if ftype in ("内槽深", "外槽深"):
        # DX101A/RBSiC 补充规则第5条：槽深不留磨加工余量，外径100以内+0.1，100以上±0.05
        tol = "+0.1" if item.od <= 100.0 else "±0.05"
        if is_dx101a or is_rb:
            res = val * s_h
            feat.std_annotation = f"{_fmt_num(val, 2)}±0.07" if is_crane else f"{_fmt_num(val, 2)}"
            proc = f"(铣深{_fmt_num(res, 2)}{tol})"
            feat.transform_note = f"{feat.raw_text} → {feat.std_annotation} → {proc}"
            return proc, "补充规则第5条: 槽深不留磨余量，OD≤100:+0.1 / >100:±0.05"
        res = (val + a_h * 0.5) * s_h
        return f"(铣深{_fmt_num(res, 2)}{tol})", f"SSiC槽深=({val}+{a_h*0.5})×{s_h:.4g}"

    if ftype == "内槽距":
        if "[内径" in feat.raw_text and is_dx101a:
            # 由内径+槽深推导的参考槽底距（如 112+5=(117)）：扣除内径单边磨量后精铣 (铣116.7±0.05)
            res = (val - a_id * 0.5)
            tol = "+0.1" if item.od <= 100.0 else "±0.05"
            feat.std_annotation = f"({_fmt_num(val, 2)})"
            proc = f"(铣{_fmt_num(res, 2)}{tol})"
            rule = f"内槽参考距=内径+槽深({val:g}) → 扣除内径单边磨量{a_id*0.5:g} → {proc}"
            feat.transform_note = rule
            return proc, rule
        if is_ssic and feat.need_grind:
            res = (val - a_slot_dist_s * 2.0) * s_id
            rule = f"SSiC槽距规则: ({val}-{a_slot_dist_s*2})×{s_id}"
        else:
            factor = 0.9993 if is_dx101a else s_id
            res = val * factor
            rule = "DX101A补充规则第9条: 槽距×0.9993" if is_dx101a else f"{std_name}: 内槽距×{factor}"
        return f"(铣{_fmt_num(res, 2)}{_format_tol_suffix(feat.tol_upper, feat.tol_lower, True)})", rule

    if ftype == "外槽距":
        if is_ssic and feat.need_grind:
            res = (val + a_slot_dist_s * 2.0) * s_od
            rule = f"SSiC槽距规则: ({val}+{a_slot_dist_s*2})×{s_od}"
        else:
            factor = 0.9993 if is_dx101a else s_od
            res = val * factor
            rule = "DX101A补充规则第9条: 槽距×0.9993" if is_dx101a else f"{std_name}: 外槽距×{factor}"
        return f"(铣{_fmt_num(res, 2)}{_format_tol_suffix(feat.tol_upper, feat.tol_lower, False)})", rule

    if ftype == "外圆孔距":
        res = (val + a_h * 0.5) * s_od
        return f"(铣{_fmt_num(res, 2)}±0.05)", f"{std_name}: 外圆孔距=({val}+{a_h*0.5})×{s_od:.4g}"

    if ftype == "外圆孔径":
        if is_ssic:
            res = val * s_slot_w
            return f"(钻φ{_fmt_num(res, 2)}+0.1)", "SSiC补充规则: 外圆上的孔直接钻到位"
        res = val * (1.0 if is_dx101a else s_slot_w)
        return f"(铣φ{_fmt_num(res, 2)}±0.05)", f"{std_name}: 外圆孔径不留余量"

    if ftype == "外圆孔深":
        res = (val + a_od * 0.5) * s_od
        return f"(钻深{_fmt_num(res, 2)}±0.05)", f"{std_name}: 外圆孔深=({val}+外圆单边余量{a_od*0.5})×{s_od:.4g}"

    if ftype == "倒角":
        if feat.need_grind:
            c_val = (val + a_h * 0.5 + a_od * 0.5) * s_h
            rule = f"补充规则第3条: 需磨台阶倒角=({val}+{a_h*0.5}+{a_od*0.5})×{s_h:.4g}"
        else:
            c_val = (val + a_h * 0.5) * s_h
            rule = f"补充规则第2条: 不磨台阶倒角=({val}+{a_h*0.5})×{s_h:.4g}"
        return f"(车C{_fmt_num(c_val, 2)})", rule

    if ftype == "斜度":
        deg = feat.angle_deg
        if (0 < deg < 15 and val <= 4.0) or (15 <= deg <= 30 and val <= 2.0):
            c_val = 0.6 if val <= 1.5 else 0.7
            return (
                f"(斜度不车,按图车C{_fmt_num(c_val, 1)})",
                f"斜度车制规定+第7条: {deg:g}°且长{val:g}mm≤阈值,车C{_fmt_num(c_val, 1)}",
            )
        deg_txt = f"X{_fmt_num(deg, 0)}°" if deg > 0 else ""
        if feat.need_grind and val > 2.0:
            proc = f"{_fmt_num(val, 2)} 磨(车{_fmt_num(val, 2)}{deg_txt})"
            feat.std_annotation = f"{_fmt_num(val, 2)}×{_fmt_num(deg, 0)}°"
            feat.transform_note = f"{feat.raw_text} → 斜面留磨 → {proc}"
            return (
                proc,
                f"斜度车制规定第1条: 台阶斜度({deg:g}°,长{val:g}mm)需先车后磨 Ra0.8",
            )
        return (
            f"(车{_fmt_num(val, 2)}{deg_txt})",
            f"斜度车制规定第1条: 台阶斜度({deg:g}°,长{val:g}mm)需车出并抛光后磨",
        )

    return "", ""


def _compute_chamfer_stamp(
    item: DrawingItem,
    mat: MaterialSpec,
    effective_press: str,
    config: AppConfig | None = None,
) -> str:
    """根据补充规则与克兰缩倒角规定生成两端面倒角及未注倒角工艺要求。"""
    name_up = mat.name.upper()
    pr = config.process_rules if config else None
    is_crane = bool(item.is_crane_customer and pr and pr.enable_crane_shrink_tol)
    if "DX101A" in name_up or "RBSIC" in name_up:
        base_c = 0.6
        if is_crane:
            base_c = max(0.3, round(base_c - pr.crane_chamfer_reduce, 2))
        return f"未注倒角车C{_fmt_num(base_c, 2)}"
    if "SSIC" in name_up:
        if effective_press == "等静压":
            c_val = 1.8 if item.od >= 180 else 1.5
        else:
            if item.id_val < 30:
                c_val = 1.0
            elif item.id_val <= 50:
                c_val = 1.1
            else:
                c_val = 1.3
        if is_crane:
            c_val = max(0.6, round(c_val - pr.crane_chamfer_reduce, 2))
        return f"两端面倒角车C{_fmt_num(c_val, 2)} / 未注倒角C0.2(去毛刺即可)"
    return "按图纸倒角要求去毛刺"


def compute_drawing_process(item: DrawingItem, config: AppConfig) -> DrawingItem:
    """对整张图纸执行工艺规则计算，更新每条特征、印章及中文规则核对日志。"""
    mat = find_material_spec(item.material, config)
    effective_press = resolve_effective_press_mode(item, mat)
    item.effective_press_mode = effective_press

    auto_full = is_full_grind_unit(item.customer_unit, item.drawing_no, config)
    if auto_full:
        item.is_full_grind = True

    shrinks = lookup_shrinkage(item, mat, effective_press)
    allowances = lookup_allowances(item, mat, config)

    for idx, feat in enumerate(item.features, start=1):
        feat.bubble_no = idx
        computed, basis = compute_feature_process_text(
            feat, item, mat, effective_press, item.is_full_grind, shrinks, allowances, config
        )
        if computed:
            feat.process_text = computed
        if basis:
            feat.rule_basis = basis

    # 仅刷新自动生成的红章，保留用户手工加盖或移动过的印章 (auto=False)
    manual_stamps = [st for st in item.stamps if not st.auto]
    auto_stamps: List[StampAnnotation] = []
    if mat.category == "陶瓷":
        if "DX101A" in mat.name.upper():
            auto_stamps.append(StampAnnotation(text="DX101A", x=0.50, y=0.05, framed=True, auto=True))
        elif "SSIC" in mat.name.upper():
            auto_stamps.append(StampAnnotation(text=effective_press, x=0.50, y=0.05, framed=True, auto=True))
            if is_high_density_candidate(item, mat):
                auto_stamps.append(StampAnnotation(text="压制密度1.97-1.99", x=0.50, y=0.10, framed=True, auto=True))
        else:
            auto_stamps.append(StampAnnotation(text="RBSiC", x=0.50, y=0.05, framed=True, auto=True))

    if item.is_double_grind:
        auto_stamps.append(StampAnnotation(text="双面磨", x=0.20, y=0.16, framed=True, auto=True))
    if item.use_graphite_rod:
        auto_stamps.append(StampAnnotation(text="加石墨棒烧结", x=0.20, y=0.22, framed=True, auto=True))
    if item.is_full_grind:
        auto_stamps.append(StampAnnotation(text="全磨单位", x=0.20, y=0.28, framed=True, auto=True))
    if item.customer_unit:
        auto_stamps.append(StampAnnotation(text=item.customer_unit, x=0.88, y=0.96, framed=False, auto=True))

    chamfer_note = _compute_chamfer_stamp(item, mat, effective_press, config)
    auto_stamps.append(StampAnnotation(text=chamfer_note, x=0.50, y=0.95, framed=False, auto=True))
    item.stamps = auto_stamps + manual_stamps

    a_od, a_id, a_h, a_sw, a_sd, a_sdp = allowances
    s_od, s_id, s_h, _, _ = shrinks
    item.process_summary = (
        f"成型:{effective_press} | 余量(外{a_od}/内{a_id}/高{a_h}) | "
        f"收缩比({s_od:.3f}/{s_id:.3f}/{s_h:.3f}) | {chamfer_note}"
    )

    # 生成面向非专业用户的中文工艺核对清单
    req_lines = [f"  - [{r.category}] {r.annotation_text} (原图:{r.source_text[:40]})" for r in item.requirements if r.enabled]
    crane_note = (
        f"是（已按克兰规范自动缩公差并生成抛光磨削余量 +{config.process_rules.crane_polish_grind_extra}，倒角缩减 {config.process_rules.crane_chamfer_reduce}）"
        if (item.is_crane_customer and config.process_rules.enable_crane_shrink_tol)
        else "否"
    )
    audit_parts = [
        f"【零件与材质】{item.part_category} | 材质：{mat.name}（成品密度 {mat.finished_density} g/cm³）",
        f"【客户与全磨判定】单位：{item.customer_unit or '未指定'} | 全磨单位：{'是' if item.is_full_grind else '否'} | 克兰生产图规范：{crane_note}",
        f"【成型方式】{effective_press}（规则：SSiC 外径≥120 或 总高≥30 用等静压，否则双向压；DX101A/RBSiC 用反应烧结）",
        f"【查表留磨余量】外径 +{a_od}mm / 内径 -{a_id}mm / 总高 +{a_h}mm（槽宽{a_sw}/槽距{a_sd}/槽深{a_sdp}）",
        f"【收缩比】外径 {s_od} / 内径 {s_id} / 总高 {s_h}" + ("（DX101A退火胀大万分之七：槽距/孔距×0.9993）" if "DX101A" in mat.name.upper() else ""),
        f"【倒角规定】{chamfer_note}",
        "【图纸附带技术要求识别】" + ("\n" + "\n".join(req_lines) if req_lines else "暂未检测到额外附带要求，可在右侧表格手动添加"),
    ]
    item.rule_audit_log = "\n".join(audit_parts)

    # 汇总「原图→加工图」分步处理链，供第②步/第③步/第⑤步可视化及识别表导出
    t_steps: List[Dict[str, str]] = [
        {
            "step": "1. 原图保留与加工图重绘",
            "source": "原始图纸全部信息（含标题栏/客户单位/视图）",
            "rule": "第②/③步完整保留原图且零遮挡；第⑤步融合去重并按我司标准图框重绘加工图",
            "result": f"已绑定材质印章与规范图框（原图内容100%保留无遮挡）",
        }
    ]
    if item.series_code:
        t_steps.append({
            "step": "2. 族表查表定规",
            "source": f"系列表行 SIZE CODE={item.series_code}",
            "rule": "将主剖面变量 ØA / ØB / C 替换为实测成品规格",
            "result": f"规格 {item.od:g}*{item.id_val:g}*{item.height:g}（单位 {item.customer_unit or 'A01'}）",
        })
    t_steps.append({
        "step": "3. 材质与全磨/余量查表",
        "source": f"材质={mat.name} | OD={item.od:g} | H={item.height:g}",
        "rule": f"{'全磨单位(' + item.customer_unit + ')' if item.is_full_grind else '常规单位'}，按余量标准表查取余量与收缩比",
        "result": f"余量: 外+{a_od} / 内-{a_id} / 高+{a_h}；收缩比: {s_od:.3f}/{s_id:.3f}/{s_h:.3f}",
    })
    for f in item.features:
        if f.transform_note or f.process_text or f.grind_text:
            res_bits = [x for x in (f.std_annotation, f.grind_text, f.process_text) if x]
            t_steps.append({
                "step": f"#{f.bubble_no} {f.feature_type}",
                "source": f.raw_text,
                "rule": f.rule_basis or f.transform_note,
                "result": " | ".join(dict.fromkeys(res_bits)),
            })
    for rq in item.requirements:
        if rq.enabled:
            t_steps.append({
                "step": f"技术要求({rq.category})",
                "source": rq.source_text,
                "rule": "英文/客户规范翻译与内部工艺转译",
                "result": rq.annotation_text,
            })
    t_steps.append({
        "step": "全局未注倒角与红章",
        "source": "图纸全局倒角及材料标识要求",
        "rule": "DX101A/RBSiC/SSiC 补充规则与印章规则",
        "result": chamfer_note + (" + 红框印章[DX101A]" if "DX101A" in mat.name.upper() else ""),
    })
    item.transform_steps = t_steps
    return item
