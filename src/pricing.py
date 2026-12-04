"""报价计算：材料成本 = 体积 × 密度 × 单价；单价 = 材料成本 × 精度系数。"""
from __future__ import annotations

from typing import Any, Dict, Optional, Sequence

from .geometry import ring_volume_cm3, weight_g
from .models import DrawingResult, DimensionItem
from .parser import tightest_tolerance
from .precision import it_grade


def get_material(materials_cfg: Dict[str, Any], key: str) -> Dict[str, Any]:
    mats = materials_cfg.get("materials", {})
    if key in mats:
        return {"key": key, **mats[key]}
    default = materials_cfg.get("default_material", "RBSIC")
    return {"key": default, **mats.get(default, {})}


def coeff_for_grade(grade: Optional[int], pricing_cfg: Dict[str, Any]) -> float:
    table = pricing_cfg.get("precision_coeff", [])
    if not table:
        return 1.0
    default_grade = pricing_cfg.get("default_grade", 11)
    g = grade if grade is not None else default_grade
    rows = sorted(table, key=lambda r: r["grade"])
    if g <= rows[0]["grade"]:
        return float(rows[0]["coeff"])
    if g >= rows[-1]["grade"]:
        return float(rows[-1]["coeff"])
    best = min(rows, key=lambda r: abs(r["grade"] - g))
    return float(best["coeff"])


def apply_pricing(
    result: DrawingResult,
    items: Sequence[DimensionItem],
    materials_cfg: Dict[str, Any],
    pricing_cfg: Dict[str, Any],
) -> DrawingResult:
    mat = get_material(materials_cfg, result.material_key)
    result.material_key = mat.get("key", result.material_key)
    result.density = mat.get("density_g_cm3")
    result.price_per_kg = mat.get("price_per_kg")

    # 体积：优先人工覆盖，其次规格圆环公式
    if result.volume_override:
        result.volume_cm3 = result.volume_cm3 or ring_volume_cm3(result.od, result.id, result.height)
    else:
        result.volume_cm3 = ring_volume_cm3(result.od, result.id, result.height)

    vol = result.effective_volume
    result.weight_g = weight_g(vol, result.density)
    if result.weight_g is not None and result.price_per_kg is not None:
        result.material_cost = round(result.weight_g / 1000.0 * result.price_per_kg, 2)
    else:
        result.material_cost = None

    tol = tightest_tolerance(items)
    result.tightest_tol = tol
    result.it_grade = it_grade(result.od or result.id or 100.0, tol)
    result.coeff = coeff_for_grade(result.it_grade, pricing_cfg)

    if result.material_cost is not None:
        price = result.material_cost * result.coeff
        price += float(pricing_cfg.get("fixed_fee_per_piece", 0.0) or 0.0)
        price = max(price, float(pricing_cfg.get("min_unit_price", 0.0) or 0.0))
        result.unit_price = round(price, int(pricing_cfg.get("round_digits", 2)))
    else:
        result.unit_price = None

    if result.unit_price is None:
        result.status = "待补参数"
    elif result.spec_estimated:
        result.status = "待确认"
    elif result.warnings:
        result.status = "需复核"
    else:
        result.status = "ok"
    return result
