"""OCR 封装：RapidOCR（ONNX/CPU）+ 切片 + 多角度识别 + 去重合并。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

from .ingest import iter_tiles, to_np
from .models import TextLine

_ENGINE = None
_CPU_ENGINE = None


def _build_engine(use_dml: bool):
    from rapidocr import RapidOCR

    params = {"Global.log_level": "error"}
    if use_dml:
        params["EngineConfig.onnxruntime.use_dml"] = True
    return RapidOCR(params=params)


def _get_engine(use_gpu: bool = True):
    global _ENGINE
    if _ENGINE is None:
        use_dml = False
        if use_gpu:
            try:
                import onnxruntime as ort

                use_dml = "DmlExecutionProvider" in ort.get_available_providers()
            except Exception:
                use_dml = False
        _ENGINE = _build_engine(use_dml)
    return _ENGINE


def _get_cpu_engine():
    """DirectML 不可用/推理失败时的 CPU 兜底引擎（onnxruntime 自带 CPU EP）。"""
    global _CPU_ENGINE
    if _CPU_ENGINE is None:
        _CPU_ENGINE = _build_engine(False)
    return _CPU_ENGINE


def _infer(arr):
    """推理；DirectML 报错时自动降级到 CPU，并永久切换到 CPU 引擎。"""
    global _ENGINE
    engine = _get_engine(True)
    try:
        return engine(arr)
    except Exception:
        _ENGINE = _get_cpu_engine()
        return _ENGINE(arr)


# ---------------------------------------------------------------- RapidOCR 兼容层
def _parse_result(res: Any) -> List[Tuple[Any, str, float]]:
    """兼容 rapidocr 2.x / 3.x 的返回结构，统一为 [(box, text, score)]。"""
    if res is None:
        return []

    # 3.x: RapidOCROutput
    if hasattr(res, "boxes") and hasattr(res, "txts"):
        boxes = getattr(res, "boxes", None)
        txts = getattr(res, "txts", None)
        scores = getattr(res, "scores", None)
        if boxes is None or txts is None:
            return []
        if scores is None:
            scores = [0.0] * len(txts)
        return list(zip(boxes, txts, scores))

    # 2.x: (result, elapse)
    if isinstance(res, tuple) and len(res) == 2:
        res = res[0]

    if isinstance(res, dict):
        boxes = res.get("boxes") or res.get("dt_boxes")
        txts = res.get("txts") or res.get("text")
        scores = res.get("scores") or res.get("score")
        if boxes is not None and txts is not None:
            if scores is None:
                scores = [0.0] * len(txts)
            return list(zip(boxes, txts, scores))

    out: List[Tuple[Any, str, float]] = []
    if isinstance(res, (list, tuple)):
        for row in res:
            if row is None:
                continue
            if len(row) >= 3:
                out.append((row[0], str(row[1]), float(row[2])))
            elif len(row) == 2:
                out.append((row[0], str(row[1]), 0.0))
    return out


def _box_to_bbox(box: Any) -> Tuple[float, float, float, float]:
    arr = np.asarray(box, dtype=float).reshape(-1, 2)
    xs = arr[:, 0]
    ys = arr[:, 1]
    return float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max())


# ---------------------------------------------------------------- 坐标变换
def _map_bbox_back(
    bbox: Tuple[float, float, float, float], angle: int, w: int, h: int
) -> Tuple[float, float, float, float]:
    """把旋转后图上的 bbox 映射回旋转前坐标（np.rot90 规则）。"""
    x0, y0, x1, y1 = bbox
    if angle == 0:
        return bbox
    if angle == 90:  # rot90 k=1: (x,y)_new -> (W-1-y, x)_orig
        return (w - 1 - y1, x0, w - 1 - y0, x1)
    if angle == 270:  # rot90 k=3: (x,y)_new -> (y, H-1-x)_orig
        return (y0, h - 1 - x1, y1, h - 1 - x0)
    if angle == 180:
        return (w - 1 - x1, h - 1 - y1, w - 1 - x0, h - 1 - y0)
    return bbox


def _rotate_np(arr: np.ndarray, angle: int) -> np.ndarray:
    k = {0: 0, 90: 1, 180: 2, 270: 3}[angle]
    return np.ascontiguousarray(np.rot90(arr, k)) if k else arr


# ---------------------------------------------------------------- 文本工具
_NORM_MAP = {
    "＋": "+", "－": "-", "—": "-", "–": "-", "−": "-", "﹣": "-",
    "＊": "*", "×": "x", "✕": "x", "Φ": "φ", "Ø": "φ", "⌀": "φ",
    "∅": "φ", "ϕ": "φ", "ϕ": "φ", "ⓞ": "φ", "。": ".", "ø": "φ", "Ø": "φ", "⌀": "φ",
    "（": "(", "）": ")", "：": ":", "，": ",", "／": "/",
    "±": "±", "％": "%", "$": "φ", "¢": "φ", "￠": "φ",
}


def normalize_text(s: str) -> str:
    if not s:
        return ""
    s = s.replace("\u3000", " ")
    for k, v in _NORM_MAP.items():
        s = s.replace(k, v)
    s = re.sub(r"[ \t]+", " ", s).strip()
    return s


_VALID_CHARS = re.compile(r"[0-9A-Za-z\u4e00-\u9fffφ±°./+\-*x×RrCcMm()（）]")


def _validity(text: str) -> float:
    if not text:
        return 0.0
    good = len(_VALID_CHARS.findall(text))
    return good / max(1, len(text))


def _sim(a: str, b: str) -> float:
    a = re.sub(r"\s+", "", a).lower()
    b = re.sub(r"\s+", "", b).lower()
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if a in b or b in a:
        return 0.85
    # 字符集合 Jaccard
    sa, sb = set(a), set(b)
    return len(sa & sb) / max(1, len(sa | sb))


def _iou(a: Tuple[float, float, float, float], b: Tuple[float, float, float, float]) -> float:
    x0 = max(a[0], b[0]); y0 = max(a[1], b[1])
    x1 = min(a[2], b[2]); y1 = min(a[3], b[3])
    iw = max(0.0, x1 - x0); ih = max(0.0, y1 - y0)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = max(1.0, (a[2] - a[0]) * (a[3] - a[1]))
    area_b = max(1.0, (b[2] - b[0]) * (b[3] - b[1]))
    return inter / (area_a + area_b - inter)


# ---------------------------------------------------------------- 主流程
def ocr_image(
    img: Image.Image,
    tile_w: int = 2600,
    tile_h: int = 1600,
    overlap: int = 400,
    angles: Sequence[int] = (0, 90, 270),
    min_score: float = 0.35,
    use_gpu: bool = True,
) -> List[TextLine]:
    """切片 + 多角度 OCR，返回合并去重后的文本行（原图坐标）。"""
    engine = _get_engine(use_gpu)
    candidates: List[TextLine] = []
    W, H = img.size

    for tile_img, ox, oy in iter_tiles(img, tile_w=tile_w, tile_h=tile_h, overlap=overlap):
        base = to_np(tile_img)
        th, tw = base.shape[:2]
        for angle in angles:
            arr = _rotate_np(base, angle)
            try:
                res = _infer(arr)
            except Exception:
                continue
            for box, text, score in _parse_result(res):
                text = normalize_text(text)
                if not text or score < min_score:
                    continue
                bbox = _box_to_bbox(box)
                bbox = _map_bbox_back(bbox, angle, tw, th)
                x0, y0, x1, y1 = bbox
                candidates.append(
                    TextLine(
                        text=text,
                        x0=x0 + ox, y0=y0 + oy, x1=x1 + ox, y1=y1 + oy,
                        score=float(score), angle=angle,
                    )
                )

    return _merge_lines(candidates)


def _merge_lines(cands: List[TextLine]) -> List[TextLine]:
    """同一位置的多次识别结果合并，保留质量最高的一条。"""
    if not cands:
        return []

    def quality(t: TextLine) -> float:
        # 同等置信度下优先保留信息更完整的长文本（避免被截断片段覆盖）
        return t.score + 0.20 * _validity(t.text) + 0.02 * min(len(t.text), 12)

    cands = sorted(cands, key=quality, reverse=True)
    kept: List[TextLine] = []

    for c in cands:
        cbox = (c.x0, c.y0, c.x1, c.y1)
        merged = False
        for k in kept:
            kbox = (k.x0, k.y0, k.x1, k.y1)
            iou = _iou(cbox, kbox)
            near = (
                abs(c.cx - k.cx) < 0.6 * max(c.w, k.w)
                and abs(c.cy - k.cy) < 0.6 * max(c.h, k.h)
            )
            if iou > 0.35 or (near and _sim(c.text, k.text) >= 0.8):
                merged = True
                break
        if not merged:
            kept.append(c)

    kept.sort(key=lambda t: (round(t.cy / 12), t.cx))
    return kept


def ocr_path(
    path: str | Path,
    tile_w: int = 2600,
    tile_h: int = 1600,
    overlap: int = 400,
    angles: Sequence[int] = (0, 90, 270),
    min_score: float = 0.35,
    use_gpu: bool = True,
) -> List[TextLine]:
    from .ingest import load_image

    return ocr_image(load_image(path), tile_w, tile_h, overlap, angles, min_score, use_gpu)
