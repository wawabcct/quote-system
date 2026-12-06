"""标题栏字段提取：图号 / 品号 / 型号 / 材质 / 规格(外径*内径*高) / 单位。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from .material import build_aliases, resolve_material, resolve_material_with_fallback
from .models import TextLine
from .ocr import normalize_text

SPEC_RE = re.compile(
    r"(\d{1,4}(?:\.\d+)?)\s*[*xX×米]\s*(\d{1,4}(?:\.\d+)?)\s*[*xX×米]\s*(\d{1,4}(?:\.\d+)?)"
)
LABELS = {
    "drawing_no": [r"图\s*号", r"DRAWING\s*NO"],
    "part_no": [r"品\s*号"],
    "model": [r"型\s*号"],
    "unit": [r"单\s*位"],
    "material": [r"材\s*质"],
}
VALUE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\-/\._]{1,30}$")


def _region(lines: Sequence[TextLine], xr: float, yr: float) -> List[TextLine]:
    if not lines:
        return []
    w = max(t.x1 for t in lines)
    h = max(t.y1 for t in lines)
    return [t for t in lines if t.cx >= w * xr and t.cy >= h * yr]


def _join(lines: Sequence[TextLine]) -> str:
    return " ".join(t.text for t in lines)


def _field_from_text(text: str, patterns: Sequence[str]) -> str:
    for p in patterns:
        m = re.search(p + r"\s*[:：]?\s*([A-Za-z0-9][A-Za-z0-9\-/\._]{1,30})", text, re.I)
        if m:
            val = m.group(1)
            if val.upper() not in ("NO", "NA"):
                return val
    return ""


def _field_near_label(lines: Sequence[TextLine], patterns: Sequence[str]) -> str:
    """标签与值被 OCR 拆成两行时，取右侧/下方最近的候选值。"""
    for ln in lines:
        if not any(re.search(p, ln.text, re.I) for p in patterns):
            continue
        cands = []
        for other in lines:
            if other is ln:
                continue
            if other.x0 >= ln.x0 - 0.2 * ln.w and abs(other.cy - ln.cy) <= 1.6 * max(ln.h, other.h):
                if other.x0 > ln.x1 - 0.1 * ln.w:
                    cands.append((other.x0, other.text.strip()))
            elif other.y0 > ln.y1 and abs(other.cx - ln.cx) <= 1.2 * max(ln.w, other.w):
                cands.append((other.y0, other.text.strip()))
        cands.sort()
        for _, text in cands:
            text = normalize_text(text)
            if VALUE_RE.match(text):
                return text
    return ""


def _pick_spec(lines: Sequence[TextLine], region: Sequence[TextLine]) -> Tuple[str, Optional[float], Optional[float], Optional[float]]:
    def candidates(pool):
        out = []
        for ln in pool:
            for m in SPEC_RE.finditer(normalize_text(ln.text)):
                a, b, c = (float(m.group(i)) for i in (1, 2, 3))
                out.append((m.group(0), a, b, c, ln))
        return out

    for pool in (region, list(lines)):
        cands = candidates(pool)
        if not cands:
            continue
        # 优先 外径>内径，且高度>0
        cands.sort(key=lambda x: (x[1] <= x[2], -x[1]))
        raw, a, b, c, _ = cands[0]
        if a > b > 0 and c > 0:
            return raw, a, b, c
        if a > 0 and b > 0 and c > 0:
            return raw, max(a, b), min(a, b), c
    return "", None, None, None


def extract_fields(
    lines: Sequence[TextLine],
    cfg: dict,
    filename: str = "",
    materials_cfg: Optional[dict] = None,
) -> Dict:
    tb = cfg.get("titleblock", {})
    xr = float(tb.get("x_min_ratio", 0.45))
    yr = float(tb.get("y_min_ratio", 0.70))
    region = _region(lines, xr, yr)
    pool = region if region else list(lines)
    text_region = _join(pool)
    text_all = _join(lines)

    spec_raw, od, id_, h = _pick_spec(lines, pool)

    aliases = build_aliases(materials_cfg, cfg.get("fields", {}).get("material_aliases", {}))
    text_material = resolve_material(text_region, aliases) or resolve_material(text_all, aliases)
    path = Path(filename) if filename else None
    folder = "" if not path or str(path.parent) in ("", ".") else path.parent.name
    material_key, material_source = resolve_material_with_fallback(
        "", path.stem if path else "", folder, aliases
    )
    if text_material:
        material_key, material_source = text_material, "drawing"

    drawing_no = _field_from_text(text_region, LABELS["drawing_no"]) or _field_from_text(text_all, LABELS["drawing_no"])
    part_no = _field_from_text(text_region, LABELS["part_no"]) or _field_from_text(text_all, LABELS["part_no"])
    model = _field_from_text(text_region, LABELS["model"]) or _field_from_text(text_all, LABELS["model"])
    unit = _field_from_text(text_region, LABELS["unit"]) or _field_from_text(text_all, LABELS["unit"])

    if not drawing_no:
        drawing_no = _field_near_label(pool, LABELS["drawing_no"]) or _field_near_label(lines, LABELS["drawing_no"])
    if not part_no:
        part_no = _field_near_label(pool, LABELS["part_no"]) or _field_near_label(lines, LABELS["part_no"])
    if not model:
        model = _field_near_label(pool, LABELS["model"]) or _field_near_label(lines, LABELS["model"])
    if not unit:
        unit = _field_near_label(pool, LABELS["unit"]) or _field_near_label(lines, LABELS["unit"])

    stem = Path(filename).stem if filename else ""
    for suf in cfg.get("filename_suffixes", []):
        stem = re.sub(rf"\s*{re.escape(suf)}\s*$", "", stem, flags=re.I)

    # 品号被切片截断时，用标题栏内最长的字母数字串兜底
    if len(part_no) < 6:
        tokens = re.findall(r"[A-Z0-9][A-Z0-9\-]{7,}", text_region)
        tokens = [t for t in tokens if re.search(r"\d", t) and not t.startswith("ZHEJIANG")]
        if tokens:
            part_no = max(tokens, key=len)

    if not model and stem:
        model = stem
    # 英文模板的标题栏 DRAWING No. 常与值分离/旋转，直接用文件名更稳
    english_tb = any(re.search(r"DRAWING\s*NO|MATL", l.text, re.I) for l in lines)
    if english_tb and stem:
        drawing_no = stem
    if not drawing_no:
        drawing_no = part_no or model or stem

    warnings: List[str] = []
    if od and id_ and od <= id_:
        warnings.append("外径不大于内径，请复核规格")

    return {
        "drawing_no": drawing_no,
        "part_no": part_no,
        "model": model,
        "unit": unit,
        "material": text_material,
        "material_key": material_key,
        "material_source": material_source,
        "spec_raw": spec_raw,
        "od": od,
        "id": id_,
        "height": h,
        "warnings": warnings,
    }
