"""红色批注/气泡编号过滤。

气泡图里的序号通常用红色圆圈+红字标注；这些数字不是零件尺寸。
按文本行所在区域的红色像素占比判定，避免把红字编号当成尺寸。
"""
from __future__ import annotations

from typing import List, Sequence

import numpy as np
from PIL import Image

from .models import TextLine


def red_mask(img: Image.Image) -> np.ndarray:
    arr = np.asarray(img.convert("RGB"), dtype=np.int16)
    r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
    return (r > 120) & (r - g > 30) & (r - b > 30)


def is_red_annotation(line: TextLine, mask: np.ndarray, ratio: float = 0.04) -> bool:
    h, w = mask.shape[:2]
    pad = int(max(line.h, line.w) * 0.15)
    x0 = max(0, int(line.x0) - pad)
    y0 = max(0, int(line.y0) - pad)
    x1 = min(w, int(line.x1) + pad)
    y1 = min(h, int(line.y1) + pad)
    if x1 <= x0 or y1 <= y0:
        return False
    region = mask[y0:y1, x0:x1]
    if region.size == 0:
        return False
    return float(region.mean()) > ratio


def drop_red_lines(lines: Sequence[TextLine], img: Image.Image) -> List[TextLine]:
    mask = red_mask(img)
    return [l for l in lines if not is_red_annotation(l, mask)]
