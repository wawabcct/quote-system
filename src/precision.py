"""精度等级判定：按 ISO 286 公差单位近似计算 IT 等级。"""
from __future__ import annotations

import math
from typing import Optional

# IT 等级对应的公差单位倍数
IT_MULT = {
    5: 7, 6: 10, 7: 16, 8: 25, 9: 40, 10: 64,
    11: 100, 12: 160, 13: 250, 14: 400, 15: 640, 16: 1000,
}


def it_grade(nominal_mm: Optional[float], tolerance_mm: Optional[float]) -> Optional[int]:
    """由公称尺寸与公差带宽度估算 IT 等级（5~16）。"""
    if not nominal_mm or not tolerance_mm or nominal_mm <= 0 or tolerance_mm <= 0:
        return None
    d = max(float(nominal_mm), 1.0)
    i_um = 0.45 * (d ** (1.0 / 3.0)) + 0.001 * d  # 公差单位 μm
    ratio = max(tolerance_mm * 1000.0 / i_um, 1e-6)
    best_grade, best_err = 11, float("inf")
    for grade, mult in IT_MULT.items():
        err = abs(math.log(ratio) - math.log(mult))
        if err < best_err:
            best_grade, best_err = grade, err
    return best_grade
