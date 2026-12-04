"""尺寸/公差解析：把 OCR 文本行解析为结构化尺寸项。

支持：
  线性尺寸、直径、半径、倒角、角度、螺纹、粗糙度、形位公差、基准符号
  对称公差 ±x、上下偏差 +a/b、单向公差 +a、0/-a、-a
  堆叠公差（上下两行）自动合并
  括号内 (车 …) / (磨 …) 工艺尺寸单独标记，不参与精度与体积
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Sequence, Tuple

from .models import DimensionItem, TextLine
from .ocr import normalize_text
from .precision import it_grade

NUM = r"[0-9]+(?:\.[0-9]+)?"

GDT_SYMBOLS = {
    "↗": "圆跳动", "↘": "圆跳动", "∥": "平行度", "//": "平行度",
    "⊥": "垂直度", "⌖": "位置度", "◎": "同轴度", "⌓": "面轮廓度",
    "⌒": "线轮廓度", "∠": "倾斜度", "⏥": "平面度", "▱": "平面度",
    "○": "圆度", "⌭": "圆柱度", "⌰": "全跳动", "⌯": "对称度",
}
GDT_CHARS = "".join(GDT_SYMBOLS.keys()) + "⏤⌐"

SKIP_KEYWORDS = [
    "技术要求", "未注", "打字", "生产批号", "标记", "版权", "COPYRIGHT",
    "DRAWING", "SHEET", "SCALE", "REV", "单位", "材质", "规格", "品号",
    "型号", "图号", "日期", "审核", "批准", "制图", "比例", "页码",
    "粗糙度", "去除毛刺", "锐角倒钝",
]

DATE_RE = re.compile(r"\d{4}\s*[/\-.年]\s*\d{1,2}\s*[/\-.月]\s*\d{1,2}")
PURE_TOL_RE = re.compile(rf"^([+-])\s*({NUM})$")
ZERO_RE = re.compile(r"^0(?:\.0+)?$")

TB_LABEL_RE = re.compile(
    r"(品\s*号|型\s*号|材\s*质|规\s*格|单\s*位|图\s*号|比\s*例|日\s*期|"
    r"制\s*图|审\s*核|批\s*准|重\s*量|名\s*称|图\s*样|DRAWING|MATL|TITLE|SCALE|DATE|REV)",
    re.I,
)


def _title_block_zone(lines: Sequence[TextLine]):
    """由标题栏标签行估计标题栏区域，用于排除栏内编号。"""
    boxes = [l for l in lines if TB_LABEL_RE.search(l.text)]
    if not boxes:
        return None
    x0 = min(l.x0 for l in boxes); x1 = max(l.x1 for l in boxes)
    y0 = min(l.y0 for l in boxes); y1 = max(l.y1 for l in boxes)
    dx = (x1 - x0) * 0.6 + 50
    dy = (y1 - y0) * 0.6 + 50
    return (x0 - dx, y0 - dy, x1 + dx, y1 + dy)


def _inside(line: TextLine, zone) -> bool:
    if not zone:
        return False
    return zone[0] <= line.cx <= zone[2] and zone[1] <= line.cy <= zone[3]


# ------------------------------------------------------------------ 文本切分
def split_parenthetical(text: str) -> Tuple[str, List[str]]:
    """拆出括号内容：'4.19±0.06（车3.6+0.1）' -> ('4.19±0.06', ['车3.6+0.1'])"""
    inner: List[str] = []
    main_parts: List[str] = []
    depth = 0
    buf = ""
    for ch in text:
        if ch in "(（":
            if depth == 0:
                main_parts.append(buf)
                buf = ""
            else:
                buf += ch
            depth += 1
        elif ch in ")）":
            depth = max(0, depth - 1)
            if depth == 0:
                inner.append(buf)
                buf = ""
            else:
                buf += ch
        else:
            buf += ch
    if buf:
        main_parts.append(buf)
    return "".join(main_parts).strip(), [i.strip() for i in inner if i.strip()]


def _has_cjk(s: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", s))


# ------------------------------------------------------------------ 公差解析
def _num(s: str) -> Optional[float]:
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def parse_tail(tail: str) -> Tuple[Optional[float], Optional[float], str]:
    """解析尺寸尾部公差，返回 (上偏差, 下偏差, 其余后缀)。"""
    t = tail.strip()
    if not t:
        return None, None, ""

    # ±0.2 / +/-0.2
    m = re.match(rf"^±\s*({NUM})", t)
    if m:
        v = _num(m.group(1))
        return v, (-v if v is not None else None), t[m.end():]

    m = re.match(rf"^\+/-\s*({NUM})", t)
    if m:
        v = _num(m.group(1))
        return v, (-v if v is not None else None), t[m.end():]

    # 0/-0.035
    m = re.match(rf"^0\s*/\s*-\s*({NUM})", t)
    if m:
        v = _num(m.group(1))
        return 0.0, (-v if v is not None else None), t[m.end():]

    # +0.035/0 或 +0.08/-0.02
    m = re.match(rf"^\+\s*({NUM})\s*/\s*([+-]?{NUM})", t)
    if m:
        up = _num(m.group(1))
        low = _num(m.group(2))
        return up, low, t[m.end():]

    # 单向 +0.1
    m = re.match(rf"^\+\s*({NUM})", t)
    if m:
        return _num(m.group(1)), None, t[m.end():]

    # 单向 -0.035（注意排除 "X45°" 之类）
    m = re.match(rf"^-\s*({NUM})", t)
    if m:
        return None, -_num(m.group(1)), t[m.end():]

    return None, None, t


def _band(up: Optional[float], low: Optional[float]) -> Optional[float]:
    if up is not None and low is not None:
        return abs(up - low)
    if up is not None:
        return abs(up)
    if low is not None:
        return abs(low)
    return None


def parse_numeric(text: str) -> Optional[Dict]:
    """解析一个数值尺寸，返回 nominal/upper/lower/band/kind。"""
    t = text.strip()
    if not t:
        return None

    kind = "线性尺寸"
    if t.startswith("φ") or t.startswith("Φ"):
        kind = "直径"
        t = t[1:].lstrip()
    elif re.match(r"^R\s*\d", t):
        kind = "圆角半径"
        t = t[1:].lstrip()
    elif re.match(r"^C\s*\d", t):
        kind = "倒角"
        t = t[1:].lstrip()
    elif re.match(r"^M\s*\d", t):
        kind = "螺纹"
        t = t[1:].lstrip()

    m = re.match(rf"^({NUM})(.*)$", t)
    if not m:
        return None
    nominal = _num(m.group(1))
    tail = m.group(2).strip()

    # 只有尾部一个孤立的 0（+0.10/0 的上偏差在 OCR 中丢失）
    if tail in ("0", "0."):
        tail = ""

    up, low, rest = parse_tail(tail)
    rest = rest.strip().rstrip(".")

    if "°" in tail and up is None and low is None:
        kind = "角度" if kind == "线性尺寸" else kind
    if re.match(r"^[xX]\s*\d+\s*°", rest):
        kind = "倒角"

    # 尾部只允许明确的后缀，其他残留（比例/日期/编号/OCR 碎片）一律丢弃
    if rest:
        allowed = (
            re.fullmatch(r"(?i)(TYP|REF|CCL)\.?", rest)
            or re.fullmatch(r"(?i)TYP\.?\s*\d.*", rest)
            or re.fullmatch(r"[xX]\s*\d+\s*°.*", rest)
            or re.fullmatch(r"°+", rest)
        )
        if not allowed:
            return None

    return {
        "kind": kind,
        "nominal": nominal,
        "upper": up,
        "lower": low,
        "band": _band(up, low),
    }


def parse_gdt(text: str) -> Optional[Dict]:
    """解析形位公差，如 '↗0.02B'、'//0.05A'。"""
    t = text.strip()
    sym = ""
    for s in sorted(GDT_SYMBOLS.keys(), key=len, reverse=True):
        if t.startswith(s):
            sym = s
            t = t[len(s):].strip()
            break
    if not sym:
        # 形位公差框格常被 OCR 成 "0.02B" / "0.02 B"（数值 + 基准字母）
        m = re.fullmatch(rf"({NUM})\s*([A-F])", t)
        if not m:
            return None
        return {"gdt": True, "symbol": "?", "value": _num(m.group(1)), "datum": m.group(2)}

    t = t.lstrip("|").strip()
    m = re.match(rf"^({NUM})\s*([A-Z])?", t)
    if not m:
        return None
    return {
        "gdt": True,
        "symbol": sym,
        "value": _num(m.group(1)),
        "datum": m.group(2) or "",
    }


def parse_datum(text: str) -> Optional[str]:
    t = text.strip()
    if re.fullmatch(r"[A-F]", t):
        return t
    return None


# ------------------------------------------------------------------ 堆叠公差合并
def merge_stacked_tolerances(lines: List[TextLine]) -> List[TextLine]:
    """把紧邻的 +0.035 / 0 等公差片段合并到尺寸行尾部。"""
    frags: List[TextLine] = []
    dims: List[TextLine] = []

    for ln in lines:
        t = normalize_text(ln.text)
        if PURE_TOL_RE.match(t) or ZERO_RE.match(t):
            frags.append(ln)
        else:
            dims.append(ln)

    if not frags:
        return lines

    used: set[int] = set()
    for d in dims:
        near = []
        for i, f in enumerate(frags):
            if i in used:
                continue
            ox = min(d.x1, f.x1) - max(d.x0, f.x0)
            if ox <= 0.25 * min(d.w, f.w):
                continue
            if abs(f.cy - d.cy) <= 2.2 * max(d.h, f.h):
                near.append((f.cy, i, f))
        if not near:
            continue
        near.sort(key=lambda x: x[0])
        base_cy = near[0][0]
        group = [x for x in near if abs(x[0] - base_cy) <= 2.6 * d.h]
        parts = [x[2].text.strip() for x in group]
        if len(group) >= 2:
            d.text = d.text.rstrip() + " " + parts[0] + "/" + parts[1]
        else:
            d.text = d.text.rstrip() + " " + parts[0]
        for _, i, _ in group:
            used.add(i)

    result = []
    for i, ln in enumerate(lines):
        if i in used:
            continue
        result.append(ln)
    return result


# ------------------------------------------------------------------ 主解析
def merge_gdt_frames(lines: List[TextLine]) -> List[TextLine]:
    """把形位公差框格里的「数值 + 基准字母」拼成 '0.05 A'。

    框格符号常被 OCR 丢失，只能靠数值与基准字母的邻近关系还原。
    """
    letters = [l for l in lines if re.fullmatch(r"[A-F]", normalize_text(l.text))]
    used = set()
    for ln in lines:
        t = normalize_text(ln.text)
        if not re.fullmatch(NUM, t):
            continue
        try:
            val = float(t)
        except ValueError:
            continue
        if val >= 2:
            continue
        for d in letters:
            if id(d) in used:
                continue
            same_row = abs(d.cy - ln.cy) < 0.8 * max(ln.h, d.h) and 0 <= d.x0 - ln.x1 < 3.0 * ln.h
            same_col = abs(d.cx - ln.cx) < 0.8 * max(ln.w, d.w) and 0 <= d.y0 - ln.y1 < 3.0 * ln.h
            if same_row or same_col:
                ln.text = ln.text.strip() + " " + d.text.strip()
                used.add(id(d))
                break
    return [l for l in lines if id(l) not in used]


def parse_dimensions(
    lines: Sequence[TextLine],
    process_keywords: Sequence[str] = ("车", "磨", "铣", "钻", "半成品", "工艺"),
) -> List[DimensionItem]:
    lines = merge_stacked_tolerances(list(lines))
    lines = merge_gdt_frames(lines)
    items: List[DimensionItem] = []
    seen_boxes: List[Tuple[float, float, float, float]] = []
    zone = _title_block_zone(lines)
    W = max((l.x1 for l in lines), default=0)
    Hh = max((l.y1 for l in lines), default=0)
    has_tol_table = any(
        re.search(r"General\s*Tolerances|未注公差|一般公差", l.text, re.I) for l in lines
    )

    def add(item: DimensionItem):
        # 同一位置重复识别去重
        for (x0, y0, x1, y1) in seen_boxes:
            if abs(item.bbox[0] - x0) < 8 and abs(item.bbox[1] - y0) < 8:
                return
        seen_boxes.append(item.bbox)
        items.append(item)

    for ln in lines:
        raw = normalize_text(ln.text)
        if not raw:
            continue
        if len(raw) < 1 or len(raw) > 60:
            continue
        if DATE_RE.search(raw):
            continue
        if any(k.lower() in raw.lower() for k in SKIP_KEYWORDS):
            continue
        if re.fullmatch(r"\d{7,}", raw):
            continue
        # 左上角是未注公差表（"100 0"、"±0.05" 等），不是零件尺寸
        if has_tol_table and W and Hh and ln.cx < 0.20 * W and ln.cy < 0.30 * Hh:
            continue
        # 标题栏内的纯数字（编号/日期/页码）不是尺寸
        if _inside(ln, zone) and re.fullmatch(rf"φ?{NUM}", raw):
            continue

        main, inners = split_parenthetical(raw)

        # 主尺寸
        if main and not _has_cjk(main):
            item = _build_item(main, ln, is_process=False)
            if item:
                add(item)

        # 括号内工艺尺寸
        for inner in inners:
            if not inner or not _has_cjk(inner):
                continue
            if any(k in inner for k in process_keywords):
                core = inner
                for k in process_keywords:
                    core = core.replace(k, "")
                item = _build_item(core.strip(), ln, is_process=True)
                if item:
                    add(item)

        # 无括号但带工艺关键字（如 "磨19.94+0.02"）
        if _has_cjk(raw) and any(raw.startswith(k) for k in process_keywords):
            core = raw
            for k in process_keywords:
                core = core.replace(k, "", 1)
            item = _build_item(core.strip(), ln, is_process=True)
            if item:
                add(item)

    items.sort(key=lambda i: (round(i.bbox[1] / 25), i.bbox[0]))
    for idx, it in enumerate(items, 1):
        it.seq = idx
    return items


def _build_item(text: str, ln: TextLine, is_process: bool) -> Optional[DimensionItem]:
    text = text.strip()
    if not text:
        return None

    gdt = parse_gdt(text)
    if gdt:
        return DimensionItem(
            seq=0, raw=ln.text.strip(), feature_type="形位公差",
            nominal=gdt["value"], tolerance=gdt["value"],
            is_gdt=True, gdt_symbol=GDT_SYMBOLS.get(gdt["symbol"], gdt["symbol"]),
            datum=gdt["datum"], confidence=round(ln.score, 3),
            bbox=(ln.x0, ln.y0, ln.x1, ln.y1),
        )

    datum = parse_datum(text)
    if datum:
        return DimensionItem(
            seq=0, raw=ln.text.strip(), feature_type="基准符号",
            datum=datum, confidence=round(min(ln.score, 0.65), 3),
            bbox=(ln.x0, ln.y0, ln.x1, ln.y1),
        )

    if text.upper().startswith("RA"):
        v = _num(re.sub(r"^RA\s*", "", text, flags=re.I))
        if v is not None:
            return DimensionItem(
                seq=0, raw=ln.text.strip(), feature_type="粗糙度",
                nominal=v, unit="μm", confidence=round(ln.score, 3),
                bbox=(ln.x0, ln.y0, ln.x1, ln.y1),
            )

    parsed = parse_numeric(text)
    if not parsed:
        return None

    nominal = parsed["nominal"]
    up, low, band = parsed["upper"], parsed["lower"], parsed["band"]
    kind = parsed["kind"]
    if nominal == 0 and up is None and low is None:
        return None
    if is_process:
        kind = "工艺尺寸"

    grade = None if is_process else it_grade(nominal, band)

    return DimensionItem(
        seq=0,
        raw=ln.text.strip(),
        feature_type=kind,
        nominal=nominal,
        tol_upper=up,
        tol_lower=low,
        tolerance=band,
        it_grade=grade,
        unit="°" if kind == "角度" else "mm",
        is_process=is_process,
        confidence=round(ln.score, 3),
        bbox=(ln.x0, ln.y0, ln.x1, ln.y1),
    )


def tightest_tolerance(items: Sequence[DimensionItem]) -> Optional[float]:
    """最严公差（排除工艺尺寸/角度/螺纹/基准/粗糙度）。"""
    vals = []
    for it in items:
        if it.is_process or it.is_gdt:
            continue
        if it.feature_type in ("基准符号", "粗糙度", "角度", "螺纹", "倒角", "圆角半径"):
            continue
        if it.tolerance and 0 < it.tolerance < 2.0:
            vals.append(it.tolerance)
    return min(vals) if vals else None
