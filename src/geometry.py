"""几何计算：圆环体积、重量。"""
from __future__ import annotations

import math
from typing import Optional


def ring_volume_cm3(od: Optional[float], id_: Optional[float], h: Optional[float]) -> Optional[float]:
    """圆环体积 cm³：V = π/4 × (OD² − ID²) × H（输入 mm）。"""
    if not od or not id_ or not h:
        return None
    if od <= 0 or id_ < 0 or h <= 0 or od <= id_:
        return None
    v_mm3 = math.pi / 4.0 * (od ** 2 - id_ ** 2) * h
    return round(v_mm3 / 1000.0, 3)


def weight_g(volume_cm3: Optional[float], density_g_cm3: Optional[float]) -> Optional[float]:
    if not volume_cm3 or not density_g_cm3:
        return None
    return round(volume_cm3 * density_g_cm3, 2)
