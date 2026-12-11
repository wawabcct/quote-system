"""与 Excel 公式 100% 同源的机加工报价计算引擎。"""

from __future__ import annotations

import math
from typing import List, Tuple

from app.models import AppConfig, DrawingItem, QuoteBreakdown, TierRule
from app.process_engine import (
    find_material_spec,
    lookup_allowances,
    lookup_shrinkage,
    resolve_effective_press_mode,
)


def match_upper_tier(val: float, tiers: List[TierRule]) -> TierRule:
    """按 threshold 升序匹配第一个满足 val <= threshold 的阶梯（用于公差/Ra）。"""
    ordered = sorted(tiers, key=lambda x: x.threshold)
    for t in ordered:
        if val <= t.threshold:
            return t
    return ordered[-1] if ordered else TierRule(label="默认", threshold=99999, factor=1.0, extra_fee=0.0)


def match_qty_tier(qty: int, tiers: List[TierRule]) -> TierRule:
    """按 threshold 降序匹配第一个满足 qty >= threshold 的批量阶梯。"""
    ordered = sorted(tiers, key=lambda x: x.threshold, reverse=True)
    for t in ordered:
        if qty >= t.threshold:
            return t
    return ordered[-1] if ordered else TierRule(label="默认", threshold=1, factor=1.0, extra_fee=0.0)


def calculate_quote(item: DrawingItem, config: AppConfig) -> QuoteBreakdown:
    """计算单张图纸的完整机加工报价明细。"""
    mat = find_material_spec(item.material, config)
    effective_press = resolve_effective_press_mode(item, mat)
    s_od, s_id, s_h, _, _ = lookup_shrinkage(item, mat, effective_press)
    a_od, a_id, a_h, _, _, _ = lookup_allowances(item, mat, config)
    p = config.pricing

    od = max(0.1, float(item.od))
    id_val = max(0.0, min(float(item.id_val), od - 0.1))
    h = max(0.1, float(item.height))
    shape_factor = max(0.1, min(1.5, float(item.shape_factor)))
    qty = max(1, int(item.quantity))

    # 毛坯尺寸（车/压制后生坯外形尺寸，mm）
    blank_od = (od + a_od) * s_od
    blank_id = max(0.0, (id_val - a_id) * s_id) if id_val > 0 else 0.0
    blank_h = (h + a_h) * s_h

    # 成品密度与材料单价支持单图自定义覆盖
    eff_density = float(item.override_density) if item.override_density > 0 else mat.finished_density
    eff_price_kg = float(item.override_material_price) if item.override_material_price > 0 else mat.price_per_kg

    # 体积 (cm3) 与重量 (g)
    net_vol = math.pi * ((od / 2.0) ** 2 - (id_val / 2.0) ** 2) * h * shape_factor / 1000.0
    net_wt = net_vol * eff_density
    blank_vol = math.pi * ((blank_od / 2.0) ** 2 - (blank_id / 2.0) ** 2) * blank_h / 1000.0
    blank_wt = blank_vol * mat.pressed_density

    # 1. 材料费
    material_cost = (blank_wt / 1000.0) * eff_price_kg * p.material_util_factor

    # 2. 成型与烧结费
    if mat.category == "陶瓷":
        press_coeff = p.isostatic_coeff if effective_press == "等静压" else (
            p.high_density_coeff if "1.97-1.99" in effective_press else 1.0
        )
        forming_sinter_cost = (
            (p.forming_base_fee + (blank_wt / 1000.0) * p.forming_per_kg_fee) * press_coeff
            + (blank_wt / 1000.0) * p.sintering_per_kg_fee
        ) * max(0.0, float(item.forming_coeff))
    else:
        forming_sinter_cost = 0.0

    # 3. 车铣加工费（生坯/粗加工 + 特征费）
    removed_vol = max(0.0, blank_vol - net_vol)
    turning_milling_cost = (
        p.turning_base_fee
        + (blank_vol * 0.25 + removed_vol) * p.turning_per_cm3_fee
        + item.step_count * p.step_fee
        + item.ring_groove_count * p.ring_groove_fee
        + item.hole_count * p.hole_fee
        + item.slot_count * p.slot_fee
        + item.fine_mill_slot_count * p.fine_mill_slot_fee
    ) * mat.difficulty_factor * max(0.0, float(item.turning_coeff))

    # 4. 磨削与研磨抛光费（外圆/内孔/双端面表面积，cm2）
    surface_cm2 = (
        math.pi * od * h
        + math.pi * id_val * h
        + 2.0 * math.pi * ((od / 2.0) ** 2 - (id_val / 2.0) ** 2)
    ) / 100.0
    grind_coeff = p.full_grind_coeff if item.is_full_grind else 1.0
    polish_fee = 0.0
    if "双面" in item.polish_level:
        polish_fee = p.polish_double_fee
    elif "单面" in item.polish_level or "光带" in item.polish_level:
        polish_fee = p.polish_single_fee

    grinding_polish_cost = (
        (p.grinding_base_fee + surface_cm2 * p.grinding_per_cm2_fee)
        * grind_coeff
        * mat.difficulty_factor
        + (p.double_face_grind_fee if item.is_double_grind else 0.0)
        + polish_fee
    ) * max(0.0, float(item.grinding_coeff))

    # 5. 精度 / 形位 / 粗糙度 / 加工标准 / 批量系数
    dim_tier = match_upper_tier(item.tightest_dim_tol, p.dim_tol_tiers)
    geom_tier = match_upper_tier(item.tightest_geom_tol, p.geom_tol_tiers)
    ra_tier = match_upper_tier(item.surface_ra, p.ra_tiers)
    qty_tier = match_qty_tier(qty, p.qty_tiers)

    precision_std_coeff = (
        dim_tier.factor
        * geom_tier.factor
        * ra_tier.factor
        * max(0.1, float(item.extra_std_coeff))
    )
    std_extra_fee = (
        dim_tier.extra_fee
        + geom_tier.extra_fee
        + ra_tier.extra_fee
        + (p.laser_mark_fee if item.has_marking else 0.0)
        + (p.blister_pack_fee if item.has_special_pack else 0.0)
        + (p.full_inspect_fee if item.has_full_inspect else 0.0)
    )

    mfg_unit_cost = (
        material_cost
        + forming_sinter_cost
        + (turning_milling_cost + grinding_polish_cost) * precision_std_coeff
        + std_extra_fee
    )
    loss_included_cost = mfg_unit_cost / max(0.1, (1.0 - mat.loss_rate))
    mgmt_cost = loss_included_cost * p.mgmt_rate
    raw_unit_price = (
        (loss_included_cost + mgmt_cost)
        * (1.0 + p.profit_rate)
        * qty_tier.factor
        * max(0.1, float(item.manual_adj_coeff))
    )
    unit_price_excl_tax = max(p.min_unit_price, raw_unit_price)
    unit_price_incl_tax = unit_price_excl_tax * (1.0 + p.tax_rate)

    qb = QuoteBreakdown(
        finished_density=round(eff_density, 4),
        pressed_density=round(mat.pressed_density, 4),
        material_price_kg=round(eff_price_kg, 2),
        material_difficulty=round(mat.difficulty_factor, 3),
        loss_rate=round(mat.loss_rate, 4),
        shrink_od=round(s_od, 4),
        shrink_id=round(s_id, 4),
        shrink_h=round(s_h, 4),
        allowance_od=round(a_od, 3),
        allowance_id=round(a_id, 3),
        allowance_h=round(a_h, 3),
        blank_od=round(blank_od, 2),
        blank_id=round(blank_id, 2),
        blank_h=round(blank_h, 2),
        net_volume_cm3=round(net_vol, 3),
        net_weight_g=round(net_wt, 2),
        blank_volume_cm3=round(blank_vol, 3),
        blank_weight_g=round(blank_wt, 2),
        material_cost=round(material_cost, 2),
        forming_sinter_cost=round(forming_sinter_cost, 2),
        turning_milling_cost=round(turning_milling_cost, 2),
        grinding_polish_cost=round(grinding_polish_cost, 2),
        precision_std_coeff=round(precision_std_coeff, 4),
        mfg_unit_cost=round(mfg_unit_cost, 2),
        loss_included_cost=round(loss_included_cost, 2),
        mgmt_cost=round(mgmt_cost, 2),
        unit_price_excl_tax=round(unit_price_excl_tax, 2),
        unit_price_incl_tax=round(unit_price_incl_tax, 2),
        subtotal_excl_tax=round(unit_price_excl_tax * qty, 2),
        subtotal_incl_tax=round(unit_price_incl_tax * qty, 2),
        qty_discount_coeff=round(qty_tier.factor, 4),
    )
    item.quote = qb
    return qb


def summarize_cost_composition(items: List[DrawingItem], config: AppConfig) -> List[Tuple[str, float]]:
    """汇总各成本构成类别的总金额，供第⑥步实时饼图使用。"""
    mat_sum = 0.0
    form_sum = 0.0
    turn_sum = 0.0
    grind_sum = 0.0
    std_sum = 0.0
    loss_mgmt_sum = 0.0
    profit_sum = 0.0

    for it in items:
        if not it.selected:
            continue
        q = it.quote
        qty = max(1, int(it.quantity))
        coeff = max(0.1, float(q.precision_std_coeff))
        mat_sum += q.material_cost * qty
        form_sum += q.forming_sinter_cost * qty
        turn_sum += q.turning_milling_cost * coeff * qty
        grind_sum += q.grinding_polish_cost * coeff * qty

        core_mfg = (
            q.material_cost
            + q.forming_sinter_cost
            + (q.turning_milling_cost + q.grinding_polish_cost) * coeff
        )
        std_extra = max(0.0, q.mfg_unit_cost - core_mfg)
        std_sum += std_extra * qty

        loss_part = max(0.0, q.loss_included_cost - q.mfg_unit_cost)
        loss_mgmt_sum += (loss_part + q.mgmt_cost) * qty

        base_cost = q.loss_included_cost + q.mgmt_cost
        profit_sum += max(0.0, q.unit_price_excl_tax - base_cost) * qty

    return [
        ("材料费", round(mat_sum, 2)),
        ("成型与烧结", round(form_sum, 2)),
        ("精密车铣", round(turn_sum, 2)),
        ("磨削与精研", round(grind_sum, 2)),
        ("标准/检验附加", round(std_sum, 2)),
        ("损耗与管理费", round(loss_mgmt_sum, 2)),
        ("报价利润", round(profit_sum, 2)),
    ]
