"""标题栏没有“规格”字段时，按图纸中的大尺寸估算环形件的外径/内径/高。

仅作为初值，交付前必须人工确认（界面中可直接改）。
"""
from __future__ import annotations

from typing import Optional, Sequence, Tuple

from .models import DimensionItem

# 这些类型不是零件外形尺寸
_EXCLUDE_TYPES = {
    "基准符号", "粗糙度", "角度", "螺纹", "倒角", "圆角半径", "形位公差",
}


def _plausible(it: DimensionItem) -> bool:
    if it.nominal is None or it.is_gdt:
        return False
    if it.feature_type in _EXCLUDE_TYPES:
        return False
    v = float(it.nominal)
    if v < 2.0 or v > 3000.0:
        return False
    # 5A、9.5±0.75 这类噪声/非配合尺寸
    if it.tolerance is not None and it.tolerance >= 2.0:
        return False
    return True


def estimate_ring(
    items: Sequence[DimensionItem],
) -> Optional[Tuple[float, float, Optional[float]]]:
    """返回 (OD, ID, H)。

    - OD/ID 只用成品尺寸（工艺尺寸如“车 φ369.4”会略大，不能当外径）
    - OD：最大的成品尺寸
    - ID：与外径同一量级（≥ 0.55×OD）的成品尺寸中最小者
    - H：明显小于内径（≤ 0.45×ID）的尺寸中最大者；若成品厚度缺失，
      而工艺厚度明显更大（如“磨 27.1”），用工艺厚度
    """
    vals = [(float(it.nominal), it) for it in items if _plausible(it)]
    if not vals:
        return None

    finished = [(v, it) for v, it in vals if not it.is_process]
    if not finished:
        return None

    od = max(v for v, _ in finished)
    if od < 20:
        return None

    bores = [v for v, _ in finished if od * 0.55 <= v <= od * 0.999]
    if not bores:
        return None
    id_ = min(bores)
    if id_ <= 0 or id_ >= od * 0.995:
        return None

    limit = id_ * 0.45
    h_finished = [v for v, it in finished if 2.0 <= v <= limit]
    h_process = [v for v, it in vals if it.is_process and 2.0 <= v <= limit]

    h = max(h_finished) if h_finished else None
    hp = max(h_process) if h_process else None
    # 成品尺寸里没有真实厚度时（只找到倒角/退刀槽），工艺厚度会明显更大
    if h is None:
        h = hp
    elif hp is not None and hp > h * 1.5:
        h = hp

    # “磨 xx”通常是最终厚度（研磨后尺寸），与成品尺寸差距大时以它为准
    grinds = [
        float(it.nominal)
        for v, it in vals
        if it.is_process and "磨" in it.raw and 2.0 <= float(it.nominal) <= limit
    ]
    if grinds:
        hg = max(grinds)
        if h is None or abs(hg - h) > max(1.0, 0.15 * h):
            h = hg

    return round(od, 3), round(id_, 3), (round(h, 3) if h else None)
