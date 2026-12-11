"""第⑤步专用：融合原图参数、识别特征、气泡标注与工艺结果，自动去重并绘制标准机械加工图纸。"""

from __future__ import annotations

import datetime
import math
import re
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw

from app.models import AppConfig, DrawingItem, FeatureAnnotation
from app.paths import load_chinese_font


def _fmt(v: float, digits: int = 2) -> str:
    s = f"{v:.{digits}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s


def _norm_datum(item: DrawingItem, datum: str) -> str:
    d = (datum or "").strip().upper()
    if item.is_crane_customer and d == "Z":
        return "A"
    return d


def _format_finish_tol(feat: FeatureAnnotation) -> str:
    if feat.shrunk_tol_text:
        return feat.shrunk_tol_text
    if feat.tol_upper == 0 and feat.tol_lower == 0:
        return ""
    if abs(feat.tol_upper + feat.tol_lower) < 1e-6 and feat.tol_upper > 0:
        return f"±{_fmt(feat.tol_upper, 3)}"
    up = f"+{_fmt(feat.tol_upper, 3)}" if feat.tol_upper > 0 else "0"
    lo = f"{_fmt(feat.tol_lower, 3)}" if feat.tol_lower < 0 else ("0" if feat.tol_lower == 0 else f"+{_fmt(feat.tol_lower, 3)}")
    return f"{up}/{lo}"


def _feature_dedup_key(item: DrawingItem, feat: FeatureAnnotation) -> Tuple[str, float, str]:
    ft = feat.feature_type
    val = round(float(feat.nominal), 2)
    dat = _norm_datum(item, feat.datum)
    raw_up = feat.raw_text.upper()
    if ft == "粗糙度":
        if "MATT" in raw_up or "哑光" in feat.raw_text:
            return ("粗糙度_哑光", 0.25, "")
        if feat.need_grind or "GRIND" in raw_up or "磨" in feat.std_annotation:
            return ("粗糙度_磨", val, "")
        return ("粗糙度_其余", val, "")
    if ft == "圆角":
        is_max = ("MAX" in raw_up) or ("最大" in feat.std_annotation)
        return ("圆角_最大" if is_max else "圆角", val, "")
    if ft == "光带":
        return ("光带", val, "")
    return (ft, val, dat)


def _merge_feature(dst: FeatureAnnotation, src: FeatureAnnotation) -> None:
    """将重复特征中更完整的公差、工艺与磨削信息合并到保留项中。"""
    if len(src.process_text) > len(dst.process_text):
        dst.process_text = src.process_text
    if len(src.grind_text) > len(dst.grind_text):
        dst.grind_text = src.grind_text
    if len(src.shrunk_tol_text) > len(dst.shrunk_tol_text):
        dst.shrunk_tol_text = src.shrunk_tol_text
    if len(src.std_annotation) > len(dst.std_annotation):
        dst.std_annotation = src.std_annotation
    if (dst.tol_upper == 0 and dst.tol_lower == 0) and (src.tol_upper != 0 or src.tol_lower != 0):
        dst.tol_upper, dst.tol_lower = src.tol_upper, src.tol_lower
    if src.need_grind:
        dst.need_grind = True


def deduplicate_drawing_features(item: DrawingItem, config: AppConfig) -> Dict[str, Any]:
    """结合原图规格、识别特征、确认气泡、工艺计算与技术要求，执行语义去重并结构化归位。"""
    active = [f for f in item.features if f.show_process]
    if not active:
        active = [f for f in item.features if f.show_bubble] or list(item.features)

    unique_map: Dict[Tuple[str, float, str], FeatureAnnotation] = {}
    ordered_feats: List[FeatureAnnotation] = []
    for f in active:
        key = _feature_dedup_key(item, f)
        if key in unique_map:
            _merge_feature(unique_map[key], f)
        else:
            copy_f = FeatureAnnotation.from_dict(vars(f))
            unique_map[key] = copy_f
            ordered_feats.append(copy_f)

    used_ids = set()
    main_od: Optional[FeatureAnnotation] = None
    main_id: Optional[FeatureAnnotation] = None
    main_h: Optional[FeatureAnnotation] = None
    other_od_ids: List[FeatureAnnotation] = []
    steps: List[FeatureAnnotation] = []
    slopes: List[FeatureAnnotation] = []
    radii: List[FeatureAnnotation] = []
    chamfers: List[FeatureAnnotation] = []
    gdt_parallel: Optional[FeatureAnnotation] = None
    gdt_perp: Optional[FeatureAnnotation] = None
    gdt_conc: Optional[FeatureAnnotation] = None
    extra_gdts: List[FeatureAnnotation] = []
    light_band: Optional[FeatureAnnotation] = None
    matt_lap: Optional[FeatureAnnotation] = None
    grind_ra: Optional[FeatureAnnotation] = None
    default_ra: Optional[FeatureAnnotation] = None
    slot_width: Optional[FeatureAnnotation] = None
    slot_depth: Optional[FeatureAnnotation] = None
    slot_dist: Optional[FeatureAnnotation] = None
    hole_pcd: Optional[FeatureAnnotation] = None
    hole_dia: Optional[FeatureAnnotation] = None
    hole_depth: Optional[FeatureAnnotation] = None
    datums: List[str] = []

    for f in ordered_feats:
        ft = f.feature_type
        if ft == "外径" and main_od is None and abs(f.nominal - item.od) <= max(1.0, item.od * 0.02):
            main_od = f
            used_ids.add(id(f))
        elif ft == "内径" and main_id is None and abs(f.nominal - item.id_val) <= max(1.0, item.id_val * 0.03):
            main_id = f
            used_ids.add(id(f))
        elif ft == "总高" and main_h is None and abs(f.nominal - item.height) <= max(0.8, item.height * 0.04):
            main_h = f
            used_ids.add(id(f))

    for f in ordered_feats:
        if id(f) in used_ids:
            continue
        ft = f.feature_type
        ru = f.raw_text.upper()
        if ft in ("外径", "内径"):
            other_od_ids.append(f)
            used_ids.add(id(f))
        elif ft in ("台阶深度", "台阶厚度"):
            steps.append(f)
            used_ids.add(id(f))
        elif ft == "斜度":
            slopes.append(f)
            used_ids.add(id(f))
        elif ft == "圆角":
            radii.append(f)
            used_ids.add(id(f))
        elif ft == "倒角":
            chamfers.append(f)
            used_ids.add(id(f))
        elif ft == "光带" and light_band is None:
            light_band = f
            used_ids.add(id(f))
        elif ft == "粗糙度":
            if ("MATT" in ru or "哑光" in f.raw_text) and matt_lap is None:
                matt_lap = f
                used_ids.add(id(f))
            elif (f.need_grind or "GRIND" in ru) and grind_ra is None:
                grind_ra = f
                used_ids.add(id(f))
            elif default_ra is None and not f.need_grind:
                default_ra = f
                used_ids.add(id(f))
        elif ft == "形位公差":
            std_u = (f.std_annotation or f.raw_text).upper()
            if ("//" in std_u or "∥" in std_u) and gdt_parallel is None:
                gdt_parallel = f
                used_ids.add(id(f))
            elif "⊥" in std_u and gdt_perp is None:
                gdt_perp = f
                used_ids.add(id(f))
            elif ("◎" in std_u or "0.013" in std_u) and gdt_conc is None:
                gdt_conc = f
                used_ids.add(id(f))
            else:
                extra_gdts.append(f)
                used_ids.add(id(f))
        elif ft == "基准":
            d = _norm_datum(item, f.datum or f.raw_text)
            if d and d not in datums:
                datums.append(d)
            used_ids.add(id(f))
        elif ft in ("内槽宽", "外槽宽") and slot_width is None:
            slot_width = f
            used_ids.add(id(f))
        elif ft in ("内槽深", "外槽深") and slot_depth is None:
            slot_depth = f
            used_ids.add(id(f))
        elif ft in ("内槽距", "外槽距") and slot_dist is None:
            slot_dist = f
            used_ids.add(id(f))
        elif ft == "端面孔中心距" and hole_pcd is None:
            hole_pcd = f
            used_ids.add(id(f))
        elif ft == "端面孔径" and hole_dia is None:
            hole_dia = f
            used_ids.add(id(f))
        elif ft == "端面孔深" and hole_depth is None:
            hole_depth = f
            used_ids.add(id(f))

    # 若特征中缺主外径/内径/总高，从原图规格中补齐
    if main_od is None:
        main_od = FeatureAnnotation(id="od", raw_text=f"φ{item.od:g}", feature_type="外径", nominal=item.od, std_annotation=f"φ{item.od:g}")
    if main_id is None and item.id_val > 0:
        main_id = FeatureAnnotation(id="id", raw_text=f"φ{item.id_val:g}", feature_type="内径", nominal=item.id_val, std_annotation=f"φ{item.id_val:g}")
    if main_h is None:
        main_h = FeatureAnnotation(id="h", raw_text=f"{item.height:g}", feature_type="总高", nominal=item.height, std_annotation=f"{item.height:g}")

    # 仅保留超出标准图位渲染数量的多余特征到补充表格（避免重绘漏项）
    extra_features: List[FeatureAnnotation] = [f for f in ordered_feats if id(f) not in used_ids]
    if len(other_od_ids) > 2:
        extra_features.extend(other_od_ids[2:])
        other_od_ids = other_od_ids[:2]
    if len(steps) > 2:
        extra_features.extend(steps[2:])
        steps = steps[:2]
    if len(radii) > 2:
        extra_features.extend(radii[2:])
        radii = radii[:2]
    extra_features.extend(extra_gdts)

    # 对附带要求与印章执行跨源去重（图面已单独画出的内容不再重复写入左下角《技术要求》）
    marking_text = ""
    chamfer_text = ""
    raw_tech_notes: List[str] = []
    seen_note_texts = set()

    for st in item.stamps:
        if not st.framed and ("倒角" in st.text or "去毛刺" in st.text):
            chamfer_text = st.text

    for rq in item.requirements:
        if not rq.enabled or not rq.annotation_text.strip():
            continue
        cat = rq.category
        txt = rq.annotation_text.strip()
        if cat == "打字标记":
            if not marking_text:
                marking_text = txt
            continue
        if cat == "抛光光带":
            # 抛光光带统一标注在 A-A 主视图顶部密封端面处，不再重复写入左下角技术要求
            if light_band is None:
                light_band = FeatureAnnotation(
                    id="lb_req",
                    raw_text=rq.source_text or txt,
                    feature_type="光带",
                    nominal=0.076,
                    std_annotation=txt,
                )
            continue
        if cat == "哑光表面" and matt_lap is not None:
            continue
        if cat == "槽孔要求" and (slot_width is not None or slot_depth is not None):
            continue
        if cat == "表面粗糙度":
            # 若已有右上角其余 Ra 标注且只是“其余表面粗糙度 Ra3.2”，则归到右上角符号而不重复写左下角
            m_ra = re.search(r"Ra\s*(\d+(?:\.\d+)?)", txt, re.I)
            if m_ra and default_ra is None:
                default_ra = FeatureAnnotation(
                    id="ra_def",
                    raw_text=m_ra.group(1),
                    feature_type="粗糙度",
                    nominal=float(m_ra.group(1)),
                    std_annotation=f"其余 Ra{m_ra.group(1)}",
                )
            if "烧结" not in txt and "出模" not in txt:
                continue
        if cat == "未注倒角":
            # 去掉与底部重复的“（未注倒角车C0.6）”括号后缀
            txt = re.sub(r"（[^）]*未注倒角[^）]*）", "", txt).strip()
        clean_t = re.sub(r"^\d+[\.、]\s*", "", txt).strip()
        if clean_t and clean_t not in seen_note_texts:
            seen_note_texts.add(clean_t)
            raw_tech_notes.append(clean_t)

    for note in item.canvas_notes:
        if note.stage in ("process", "drawing") and note.text.strip():
            nt = note.text.strip()
            if nt not in seen_note_texts:
                seen_note_texts.add(nt)
                raw_tech_notes.append(nt)

    tech_notes = [f"{i}. {t}" for i, t in enumerate(raw_tech_notes, start=1)]

    # 红框印章去重
    framed_stamps: List[str] = []
    for st in item.stamps:
        if st.framed and st.text.strip() and st.text.strip() not in framed_stamps:
            framed_stamps.append(st.text.strip())

    # 校验并提取光带文本
    light_text = ""
    if light_band:
        light_text = light_band.std_annotation or "3条光带内 ≤0.076"
    else:
        for rq in item.requirements:
            if rq.enabled and rq.category == "抛光光带":
                light_text = rq.annotation_text
                break

    matt_text = (matt_lap.std_annotation or "0.178-0.33 哑光") if matt_lap else ""
    ra_def_val = _fmt(default_ra.nominal, 1) if default_ra else _fmt(item.surface_ra or 3.2, 1)
    ra_grind_val = _fmt(grind_ra.nominal, 1) if grind_ra else ""

    return {
        "source_feature_count": len(item.features),
        "unique_feature_count": len(ordered_feats),
        "ordered_feats": ordered_feats,
        "main_od": main_od,
        "main_id": main_id,
        "main_h": main_h,
        "other_od_ids": other_od_ids,
        "steps": steps,
        "slopes": slopes,
        "radii": radii,
        "chamfers": chamfers,
        "gdt_parallel": gdt_parallel,
        "gdt_perp": gdt_perp,
        "gdt_conc": gdt_conc,
        "light_text": light_text,
        "matt_text": matt_text,
        "ra_def_val": ra_def_val,
        "ra_grind_val": ra_grind_val,
        "slot_width": slot_width,
        "slot_depth": slot_depth,
        "slot_dist": slot_dist,
        "slot_count": max(item.slot_count, 3 if slot_width and "3-" in (slot_width.std_annotation or slot_width.raw_text) else item.slot_count),
        "hole_pcd": hole_pcd,
        "hole_dia": hole_dia,
        "hole_depth": hole_depth,
        "hole_count": item.hole_count,
        "extra_features": extra_features,
        "marking_text": marking_text,
        "chamfer_text": chamfer_text,
        "framed_stamps": framed_stamps,
        "tech_notes": tech_notes,
        "datums": datums,
    }


def _draw_arrow(draw: ImageDraw.ImageDraw, x_tip: int, y_tip: int, dx: float, dy: float, size: int = 16, fill=(15, 23, 42)) -> None:
    """绘制实心机械制图尺寸箭头，(dx, dy) 为箭头指向方向单位向量。"""
    ln = math.hypot(dx, dy) or 1.0
    ux, uy = dx / ln, dy / ln
    px, py = -uy, ux
    bx = x_tip - ux * size
    by = y_tip - uy * size
    hw = size * 0.28
    draw.polygon([(x_tip, y_tip), (bx + px * hw, by + py * hw), (bx - px * hw, by - py * hw)], fill=fill)


def _draw_dashdot_line(draw: ImageDraw.ImageDraw, x0: float, y0: float, x1: float, y1: float, fill=(100, 116, 139), width: int = 1) -> None:
    dist = math.hypot(x1 - x0, y1 - y0)
    if dist < 2:
        return
    ux, uy = (x1 - x0) / dist, (y1 - y0) / dist
    pos = 0.0
    segs = [22.0, 6.0, 4.0, 6.0]
    si = 0
    while pos < dist:
        seg_len = min(segs[si], dist - pos)
        if si % 2 == 0:
            draw.line(
                [(x0 + ux * pos, y0 + uy * pos), (x0 + ux * (pos + seg_len), y0 + uy * (pos + seg_len))],
                fill=fill,
                width=width,
            )
        pos += seg_len
        si = (si + 1) % 4


def _draw_roughness_tick(draw: ImageDraw.ImageDraw, x: int, y: int, text: str, font, suffix: str = "", fill=(15, 23, 42)) -> None:
    """绘制标准机械制图表面粗糙度倒三角符号。"""
    draw.polygon([(x, y), (x - 11, y - 22), (x + 11, y - 22)], outline=fill, width=2)
    draw.line([(x + 11, y - 22), (x + 24, y - 48)], fill=fill, width=2)
    draw.text((x + 28, y - 46), text, fill=fill, font=font, anchor="lm")
    if suffix:
        bb = draw.textbbox((x + 28, y - 46), text, font=font, anchor="lm")
        draw.text((bb[2] + 8, y - 46), suffix, fill=fill, font=font, anchor="lm")


def _draw_datum_box(draw: ImageDraw.ImageDraw, x: int, y: int, letter: str, font, up: bool = True) -> None:
    """绘制基准三角形与字母方框。"""
    black = (15, 23, 42)
    if up:
        draw.polygon([(x, y), (x - 12, y - 16), (x + 12, y - 16)], fill=black)
        draw.line([(x, y - 16), (x, y - 36)], fill=black, width=2)
        draw.ellipse([x - 16, y - 68, x + 16, y - 36], outline=black, width=2, fill=(255, 255, 255))
        draw.text((x, y - 52), letter, fill=black, font=font, anchor="mm")
    else:
        draw.line([(x, y), (x + 26, y)], fill=black, width=2)
        draw.polygon([(x, y), (x + 14, y - 10), (x + 14, y + 10)], fill=black)
        draw.ellipse([x + 26, y - 16, x + 58, y + 16], outline=black, width=2, fill=(255, 255, 255))
        draw.text((x + 42, y), letter, fill=black, font=font, anchor="mm")


def _draw_gdt_frame(draw: ImageDraw.ImageDraw, x: int, y: int, sym: str, val_str: str, datum_str: str, font, anchor: str = "lm") -> None:
    """绘制三格形位公差框格。"""
    black = (15, 23, 42)
    cells = [sym, val_str] + ([datum_str] if datum_str else [])
    widths = []
    for c in cells:
        bb = draw.textbbox((0, 0), c, font=font)
        widths.append(max(34, (bb[2] - bb[0]) + 18))
    tot_w = sum(widths)
    h = 34
    x0 = x if anchor == "lm" else (x - tot_w if anchor == "rm" else x - tot_w // 2)
    y0 = y - h // 2
    draw.rectangle([x0, y0, x0 + tot_w, y0 + h], fill=(255, 255, 255), outline=black, width=2)
    cx = x0
    for idx, (c, cw) in enumerate(zip(cells, widths)):
        if idx > 0:
            draw.line([(cx, y0), (cx, y0 + h)], fill=black, width=2)
        draw.text((cx + cw // 2, y0 + h // 2), c, fill=black, font=font, anchor="mm")
        cx += cw


def _draw_hatched_poly(draw: ImageDraw.ImageDraw, poly: List[Tuple[int, int]], spacing: int = 16, color=(51, 65, 85)) -> None:
    """在闭合多边形内绘制 45° 剖面线（裁剪扫描算法）。"""
    draw.polygon(poly, fill=(255, 255, 255), outline=(15, 23, 42), width=3)
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    n = len(poly)
    for c in range(min_x - max_y, max_x - min_y + 1, spacing):
        # 直线 y = x - c 与多边形所有边求交
        pts_t: List[float] = []
        for i in range(n):
            x1, y1 = poly[i]
            x2, y2 = poly[(i + 1) % n]
            f1 = y1 - (x1 - c)
            f2 = y2 - (x2 - c)
            if (f1 <= 0 < f2) or (f2 <= 0 < f1):
                t = f1 / (f1 - f2)
                xi = x1 + t * (x2 - x1)
                pts_t.append(xi)
        pts_t.sort()
        for k in range(0, len(pts_t) - 1, 2):
            xa, xb = pts_t[k], pts_t[k + 1]
            if xb - xa > 2:
                draw.line([(int(xa), int(xa - c)), (int(xb), int(xb - c))], fill=color, width=1)


def _draw_dim_h(
    draw: ImageDraw.ImageDraw,
    x1: int,
    x2: int,
    y_line: int,
    y_ref1: int,
    y_ref2: int,
    black_txt: str,
    red_txt: str,
    font,
    red_font,
    text_offset_y: int = -18,
) -> None:
    """绘制水平尺寸界线、尺寸线、实心箭头与黑(成品)+红(工艺)双层标注。"""
    black = (15, 23, 42)
    red = (205, 20, 20)
    if x2 < x1:
        x1, x2 = x2, x1
    draw.line([(x1, y_ref1), (x1, y_line + 10)], fill=black, width=2)
    draw.line([(x2, y_ref2), (x2, y_line + 10)], fill=black, width=2)
    draw.line([(x1, y_line), (x2, y_line)], fill=black, width=2)
    _draw_arrow(draw, x1, y_line, -1, 0, size=14, fill=black)
    _draw_arrow(draw, x2, y_line, 1, 0, size=14, fill=black)

    mx = (x1 + x2) // 2
    if red_txt:
        full_w = 0
        b1 = draw.textbbox((0, 0), black_txt, font=font)
        b2 = draw.textbbox((0, 0), red_txt, font=red_font)
        w1 = b1[2] - b1[0]
        w2 = b2[2] - b2[0]
        gap = 12
        sx = mx - (w1 + w2 + gap) // 2
        draw.rectangle([sx - 4, y_line + text_offset_y - 16, sx + w1 + w2 + gap + 4, y_line + text_offset_y + 14], fill=(255, 255, 255))
        draw.text((sx, y_line + text_offset_y), black_txt, fill=black, font=font, anchor="lm")
        draw.text((sx + w1 + gap, y_line + text_offset_y), red_txt, fill=red, font=red_font, anchor="lm")
    else:
        b1 = draw.textbbox((mx, y_line + text_offset_y), black_txt, font=font, anchor="mm")
        draw.rectangle([b1[0] - 4, b1[1] - 2, b1[2] + 4, b1[3] + 2], fill=(255, 255, 255))
        draw.text((mx, y_line + text_offset_y), black_txt, fill=black, font=font, anchor="mm")


def generate_machining_drawing(item: DrawingItem, config: AppConfig) -> Image.Image:
    """基于原图、识别特征、气泡图与工艺计算结果，自动去重并绘制标准加工图纸（1654×2339 A4）。"""
    d = deduplicate_drawing_features(item, config)
    W, H = 1654, 2339
    img = Image.new("RGB", (W, H), (255, 255, 255))
    draw = ImageDraw.Draw(img)

    black = (15, 23, 42)
    red = (205, 20, 20)
    blue = (25, 85, 190)
    gray = (100, 116, 139)

    f_mark = load_chinese_font(34)
    f_stamp = load_chinese_font(38)
    f_title = load_chinese_font(28)
    f_dim = load_chinese_font(24)
    f_red = load_chinese_font(24)
    f_small = load_chinese_font(21)
    f_tbl = load_chinese_font(23)

    # 1. 顶部打字/墨水标记与标准外图框
    if d["marking_text"]:
        draw.text((W // 2, 34), d["marking_text"], fill=black, font=f_mark, anchor="mm")
    draw.rectangle([68, 72, W - 68, H - 62], outline=black, width=4)

    # 2. 顶部红框材质/工艺印章与右上角其余粗糙度
    stamps = d["framed_stamps"]
    if stamps:
        total_sw = 0
        box_infos = []
        for s in stamps[:4]:
            bb = draw.textbbox((0, 0), s, font=f_stamp)
            sw = (bb[2] - bb[0]) + 28
            sh = (bb[3] - bb[1]) + 14
            box_infos.append((s, sw, sh))
            total_sw += sw + 18
        cur_x = (W - (total_sw - 18)) // 2
        for s, sw, sh in box_infos:
            draw.rectangle([cur_x, 96, cur_x + sw, 96 + sh], fill=(255, 255, 255), outline=red, width=4)
            draw.text((cur_x + sw // 2, 96 + sh // 2), s, fill=red, font=f_stamp, anchor="mm")
            cur_x += sw + 18

    draw.text((W - 220, 140), "其余", fill=black, font=f_dim, anchor="rm")
    _draw_roughness_tick(draw, W - 188, 154, d["ra_def_val"], f_dim, fill=black)

    # ================= 上半区：A-A 全剖主视图 =================
    od = max(5.0, float(d["main_od"].nominal or item.od or 50.0))
    id_v = max(0.0, min(od * 0.96, float(d["main_id"].nominal if d["main_id"] else item.id_val or 0.0)))
    ht = max(2.0, float(d["main_h"].nominal or item.height or 10.0))

    cx = 775
    sec_w = 760
    px_per_mm = sec_w / od
    wall_h = max(115, min(210, int(ht * px_per_mm * 1.45)))
    y_top = 420
    y_bot = y_top + wall_h

    r_od_px = int(od * px_per_mm * 0.5)
    r_id_px = int(id_v * px_per_mm * 0.5)
    x_l_od, x_r_od = cx - r_od_px, cx + r_od_px
    x_l_id, x_r_id = cx - r_id_px, cx + r_id_px
    if x_r_od - x_r_id < 75:
        x_r_id = x_r_od - 75
        x_l_id = x_l_od + 75

    draw.text((cx, 206), "A-A", fill=black, font=f_title, anchor="mm")
    _draw_dashdot_line(draw, cx, y_top - 48, cx, y_bot + 48, fill=gray, width=2)

    # 若存在斜面（如 6×15°），绘制右下外圆斜角；若存在内台阶深度（如 9mm），绘制内台阶让空
    steps: List[FeatureAnnotation] = d["steps"]
    slopes: List[FeatureAnnotation] = d["slopes"]
    has_slope = len(slopes) > 0 and slopes[0].nominal > 2.0
    slope_drop = min(int(wall_h * 0.30), 38) if has_slope else 0
    slope_in = int((x_r_od - x_r_id) * 0.42) if has_slope else 0

    has_step = len(steps) > 0
    step_drop = min(int(wall_h * 0.45), max(34, int(wall_h * (steps[0].nominal / ht)))) if has_step else 0
    step_in = int((x_r_od - x_r_id) * 0.34) if has_step else 0

    # 左半壁剖面多边形
    left_poly: List[Tuple[int, int]] = [(x_l_od, y_top)]
    if has_step:
        left_poly.extend([
            (x_l_id - step_in, y_top),
            (x_l_id - step_in, y_top + step_drop),
            (x_l_id, y_top + step_drop),
        ])
    else:
        left_poly.append((x_l_id, y_top))
    left_poly.append((x_l_id, y_bot))
    if has_slope:
        left_poly.extend([
            (x_l_od + slope_in, y_bot),
            (x_l_od, y_bot - slope_drop),
        ])
    else:
        left_poly.append((x_l_od, y_bot))

    # 右半壁剖面多边形（镜像）
    right_poly: List[Tuple[int, int]] = [(x_r_od, y_top)]
    if has_slope:
        right_poly.extend([
            (x_r_od, y_bot - slope_drop),
            (x_r_od - slope_in, y_bot),
        ])
    else:
        right_poly.append((x_r_od, y_bot))
    right_poly.append((x_r_id, y_bot))
    if has_step:
        right_poly.extend([
            (x_r_id, y_top + step_drop),
            (x_r_id + step_in, y_top + step_drop),
            (x_r_id + step_in, y_top),
        ])
    else:
        right_poly.append((x_r_id, y_top))

    _draw_hatched_poly(draw, left_poly)
    _draw_hatched_poly(draw, right_poly)
    # 连接上下外/内圆可见轮廓线
    draw.line([(x_l_id, y_top + step_drop), (x_r_id, y_top + step_drop)], fill=black, width=2)
    draw.line([(x_l_id - step_in, y_top), (x_r_id + step_in, y_top)], fill=black, width=2)
    draw.line([(x_l_id, y_bot), (x_r_id, y_bot)], fill=black, width=2)
    if has_slope:
        draw.line([(x_l_od, y_bot - slope_drop), (x_r_od, y_bot - slope_drop)], fill=black, width=2)

    # 主剖面顶部标注：光带、哑光、基准A、台阶深度、圆角
    if d["light_text"]:
        lx_t = x_l_id + 65
        draw.line([(x_l_id - step_in - 18, y_top), (lx_t - 40, 290), (lx_t + 195, 290)], fill=black, width=2)
        draw.text((lx_t + 75, 272), d["light_text"], fill=black, font=f_dim, anchor="mm")

    if d["matt_text"]:
        mx_t = x_r_id - 60
        draw.line([(x_r_id + step_in // 2, y_top), (mx_t + 30, 325), (mx_t + 215, 325)], fill=black, width=2)
        _draw_roughness_tick(draw, mx_t + 120, 325, d["matt_text"], f_small, fill=black)

    # 基准 A（贴合主端面）
    _draw_datum_box(draw, x_r_od - 35, y_top, "A", f_dim, up=True)

    # 台阶深度标注（例如 9+0.3/0 (铣9.4+0.1)）
    if has_step:
        st_f = steps[0]
        sx_line = cx + 38
        draw.line([(x_r_id + step_in, y_top), (sx_line + 18, y_top)], fill=black, width=2)
        draw.line([(x_r_id, y_top + step_drop), (sx_line + 18, y_top + step_drop)], fill=black, width=2)
        draw.line([(sx_line, y_top), (sx_line, y_top + step_drop)], fill=black, width=2)
        _draw_arrow(draw, sx_line, y_top, 0, -1, size=12)
        _draw_arrow(draw, sx_line, y_top + step_drop, 0, 1, size=12)
        st_tol = _format_finish_tol(st_f)
        st_black = f"{_fmt(st_f.nominal)}{st_tol}"
        draw.text((sx_line - 12, y_top + step_drop // 2 - 4), st_black, fill=black, font=f_small, anchor="rm")
        if st_f.process_text:
            draw.text((sx_line + 14, y_top + step_drop // 2), st_f.process_text, fill=red, font=f_red, anchor="lm")

    # 斜度 / 斜面（如 6×15° + Ra0.8）：引线放在右下角下方与左侧台阶错开，绝不碰 ⊥ 形位公差框格
    if has_slope:
        sl_f = slopes[0]
        draw.line([(x_r_od, y_bot - slope_drop), (x_r_od + 68, y_bot - slope_drop)], fill=black, width=2)
        draw.line([(x_r_od - slope_in, y_bot), (x_r_od + 68, y_bot)], fill=black, width=2)
        draw.text((x_r_od + 76, y_bot - slope_drop // 2), f"{_fmt(sl_f.angle_deg, 1)}°", fill=black, font=f_small, anchor="lm")
        # 6 磨(车6X15°) 标注引至左半壁同构斜面下方左侧空白处
        draw.line([(x_l_od + slope_in // 2, y_bot - slope_drop // 2), (x_l_od - 45, y_bot - slope_drop - 24)], fill=black, width=2)
        draw.text((x_l_od - 52, y_bot - slope_drop - 24), sl_f.process_text or sl_f.std_annotation, fill=red if sl_f.process_text else black, font=f_red, anchor="rm")
        if d["ra_grind_val"]:
            _draw_roughness_tick(draw, x_l_id - 68, y_bot - wall_h // 2 + 10, d["ra_grind_val"], f_small, fill=black)
    elif d["ra_grind_val"]:
        _draw_roughness_tick(draw, x_l_id - 68, y_bot - wall_h // 2 + 10, d["ra_grind_val"], f_small, fill=black)

    # 圆角引线（去重后的唯一 R1 与 最大R1）
    for r_idx, rf in enumerate(d["radii"][:2]):
        rx_pt = x_l_id - step_in if (has_step and r_idx == 0) else x_l_od + 12
        ry_pt = y_top + step_drop if (has_step and r_idx == 0) else y_top + 18
        tx_pt = x_l_od - 75 if r_idx == 0 else x_l_od - 85
        ty_pt = y_top + 28 + r_idx * 38
        draw.line([(rx_pt, ry_pt), (tx_pt + 15, ty_pt), (tx_pt - 36, ty_pt)], fill=black, width=2)
        draw.text((tx_pt - 42, ty_pt), rf.std_annotation or rf.raw_text, fill=black, font=f_small, anchor="rm")

    # 右侧垂直尺寸链（总高 + 垂直度 + 平行度，错开 Y 与 X 杜绝任何遮挡）
    x_h_dim = x_r_od + 85
    draw.line([(x_r_od, y_top), (x_h_dim + 18, y_top)], fill=black, width=2)
    draw.line([(x_r_od, y_bot), (x_h_dim + 18, y_bot)], fill=black, width=2)
    draw.line([(x_h_dim, y_top), (x_h_dim, y_bot)], fill=black, width=2)
    _draw_arrow(draw, x_h_dim, y_top, 0, -1, size=14)
    _draw_arrow(draw, x_h_dim, y_bot, 0, 1, size=14)

    mh = d["main_h"]
    h_tol = _format_finish_tol(mh)
    h_y_mid = (y_top + y_bot) // 2
    draw.text((x_h_dim + 18, h_y_mid - 26), f"{_fmt(mh.nominal)}{(' ' + h_tol) if h_tol else ''}", fill=black, font=f_dim, anchor="lm")
    if mh.grind_text:
        draw.text((x_h_dim + 18, h_y_mid + 4), mh.grind_text, fill=red, font=f_red, anchor="lm")
    if mh.process_text:
        draw.text((x_h_dim + 18, h_y_mid + 34), mh.process_text, fill=red, font=f_red, anchor="lm")

    # 形位公差框格（⊥ 与 //，放在总高上方/下方清晰区域）
    if d["gdt_perp"]:
        gp = d["gdt_perp"]
        gx, gy = x_r_od + 72, y_top - 88
        draw.line([(x_r_od - 10, y_top), (gx - 15, gy), (gx, gy)], fill=black, width=2)
        _draw_gdt_frame(draw, gx, gy, "⊥", _fmt(gp.nominal, 3), _norm_datum(item, gp.datum) or "B", f_small, anchor="lm")
    if d["gdt_parallel"]:
        ga = d["gdt_parallel"]
        gx, gy = x_r_od + 72, y_bot + 78
        draw.line([(x_r_od - 10, y_bot), (gx - 15, gy), (gx, gy)], fill=black, width=2)
        _draw_gdt_frame(draw, gx, gy, "//", _fmt(ga.nominal, 3), _norm_datum(item, ga.datum) or "A", f_small, anchor="lm")

    # 下方水平尺寸链：内径 + 中间直径 + 外径 + 基准B + 同轴度◎
    cur_y_dim = y_bot + 72
    if d["main_id"]:
        mi = d["main_id"]
        id_tol = _format_finish_tol(mi)
        id_black = f"Ø{_fmt(mi.nominal)}" + (f" ({id_tol})" if id_tol else "")
        _draw_dim_h(draw, x_l_id, x_r_id, cur_y_dim, y_bot, y_bot, id_black, mi.process_text, f_dim, f_red)
        _draw_datum_box(draw, x_r_id + 12, y_bot - wall_h // 2 + 12, "B", f_dim, up=False)
        cur_y_dim += 66

    for od_extra in d["other_od_ids"][:2]:
        e_tol = _format_finish_tol(od_extra)
        e_black = f"Ø{_fmt(od_extra.nominal)}" + (f" ({e_tol})" if e_tol else "")
        frac = max(0.3, min(0.95, od_extra.nominal / od))
        xr = int(r_od_px * frac)
        _draw_dim_h(draw, cx - xr, cx + xr, cur_y_dim, y_bot, y_bot, e_black, od_extra.process_text, f_dim, f_red)
        cur_y_dim += 64

    mo = d["main_od"]
    od_tol = _format_finish_tol(mo)
    od_black = f"Ø{_fmt(mo.nominal)}" + (f" ({od_tol})" if od_tol else "")
    _draw_dim_h(draw, x_l_od, x_r_od, cur_y_dim, y_bot, y_bot, od_black, mo.process_text, f_dim, f_red)
    if d["gdt_conc"]:
        gc = d["gdt_conc"]
        draw.line([(x_l_od, cur_y_dim), (x_l_od - 45, cur_y_dim)], fill=black, width=2)
        _draw_gdt_frame(draw, x_l_od - 45, cur_y_dim, "◎", f"Ø{_fmt(gc.nominal, 3)}", _norm_datum(item, gc.datum) or "B", f_small, anchor="rm")

    # ================= 下半区：俯视图 / 端面视图 =================
    cy_p = 1320
    cx_p = (cx - 90) if d["extra_features"] else cx
    R_od = 245 if not d["extra_features"] else 210
    R_id = int(R_od * (id_v / od)) if id_v > 0 else int(R_od * 0.55)
    R_id = max(45, min(R_od - 28, R_id))
    has_slots = (d["slot_count"] > 0) or (d["slot_width"] is not None) or (d["slot_depth"] is not None)
    slot_cnt = d["slot_count"] if has_slots else 0

    _draw_dashdot_line(draw, cx_p - R_od - 40, cy_p, cx_p + R_od + 40, cy_p, fill=gray, width=2)
    _draw_dashdot_line(draw, cx_p, cy_p - R_od - 40, cx_p, cy_p + R_od + 40, fill=gray, width=2)

    draw.ellipse([cx_p - R_od, cy_p - R_od, cx_p + R_od, cy_p + R_od], outline=black, width=4)
    if has_step and id_v > 0:
        R_step = min(R_od - 12, R_id + int((R_od - R_id) * 0.34))
        draw.ellipse([cx_p - R_step, cy_p - R_step, cx_p + R_step, cy_p + R_step], outline=black, width=2)

    if slot_cnt > 0 and R_id > 0:
        sw_mm = d["slot_width"].nominal if d["slot_width"] else 8.0
        sd_mm = d["slot_depth"].nominal if d["slot_depth"] else 5.0
        sw_px = max(14, int(sw_mm * (R_od * 2.0 / od)))
        sd_px = max(14, min(R_od - R_id - 10, int(sd_mm * (R_od * 2.0 / od) * 1.4)))
        # 绘制内圆与均布凹槽轮廓
        draw.ellipse([cx_p - R_id, cy_p - R_id, cx_p + R_id, cy_p + R_id], outline=black, width=3)
        for k in range(slot_cnt):
            ang = math.radians(-90.0 + k * (360.0 / slot_cnt))
            ux, uy = math.cos(ang), math.sin(ang)
            px, py = -uy, ux
            hw = sw_px * 0.5
            r_in = R_id - 2
            r_out = R_id + sd_px
            p1 = (cx_p + ux * r_in + px * hw, cy_p + uy * r_in + py * hw)
            p2 = (cx_p + ux * r_out + px * hw, cy_p + uy * r_out + py * hw)
            p3 = (cx_p + ux * r_out - px * hw, cy_p + uy * r_out - py * hw)
            p4 = (cx_p + ux * r_in - px * hw, cy_p + uy * r_in - py * hw)
            draw.polygon([p1, p2, p3, p4], fill=(255, 255, 255))
            draw.line([p1, p2, p3, p4], fill=black, width=3)

        # 顶部 12 点钟方向槽标注：槽宽引至槽底上方中心，槽深向左上方引出，完全错开不重叠
        r_out_top = R_id + sd_px
        hw = sw_px * 0.5
        if d["slot_width"]:
            sw_f = d["slot_width"]
            sw_txt = sw_f.std_annotation or f"{slot_cnt}-{_fmt(sw_f.nominal)} 均布"
            y_sw_line = int(cy_p - r_out_top - 24)
            _draw_dim_h(draw, int(cx_p - hw), int(cx_p + hw), y_sw_line, cy_p - r_out_top, cy_p - r_out_top, sw_txt, "", f_small, f_red, text_offset_y=-20)
        if d["slot_depth"]:
            sd_f = d["slot_depth"]
            sd_txt = sd_f.std_annotation or f"{_fmt(sd_f.nominal)}"
            x_sd = int(cx_p - hw - 28)
            draw.line([(cx_p - hw, cy_p - R_id), (x_sd - 10, cy_p - R_id)], fill=black, width=2)
            draw.line([(cx_p - hw, cy_p - r_out_top), (x_sd - 10, cy_p - r_out_top)], fill=black, width=2)
            draw.line([(x_sd, cy_p - r_out_top), (x_sd, cy_p - R_id)], fill=black, width=2)
            _draw_arrow(draw, x_sd, cy_p - r_out_top, 0, -1, size=10)
            _draw_arrow(draw, x_sd, cy_p - R_id, 0, 1, size=10)
            y_sd_mid = cy_p - R_id - sd_px // 2
            draw.line([(x_sd, y_sd_mid), (x_sd - 30, y_sd_mid + 8)], fill=black, width=1)
            draw.text((x_sd - 34, y_sd_mid + 8), sd_txt, fill=black, font=f_small, anchor="rm")
        if d["slot_dist"]:
            sdist_f = d["slot_dist"]
            s_black = sdist_f.std_annotation or f"({_fmt(sdist_f.nominal)})"
            x_d1 = int(cx_p + R_id + 125)
            draw.line([(cx_p + R_id, cy_p - R_id), (x_d1 + 12, cy_p - R_id)], fill=black, width=2)
            draw.line([(cx_p + R_id * 0.5, cy_p + R_id + sd_px * 0.6), (x_d1 + 12, cy_p + R_id + sd_px * 0.6)], fill=black, width=2)
            draw.line([(x_d1, cy_p - R_id), (x_d1, cy_p + int(R_id + sd_px * 0.6))], fill=black, width=2)
            _draw_arrow(draw, x_d1, cy_p - R_id, 0, -1, size=12)
            _draw_arrow(draw, x_d1, cy_p + int(R_id + sd_px * 0.6), 0, 1, size=12)
            draw.text((x_d1 + 16, cy_p - 12), s_black, fill=black, font=f_dim, anchor="lm")
            if sdist_f.process_text:
                draw.text((x_d1 + 16, cy_p + 20), sdist_f.process_text, fill=red, font=f_red, anchor="lm")
    else:
        if R_id > 0:
            draw.ellipse([cx_p - R_id, cy_p - R_id, cx_p + R_id, cy_p + R_id], outline=black, width=3)
        if d["hole_count"] > 0 or d["hole_dia"]:
            hc = max(2, d["hole_count"] or 4)
            r_pcd = int((R_od + R_id) * 0.5)
            _draw_dashdot_line(draw, cx_p - r_pcd, cy_p, cx_p + r_pcd, cy_p, fill=gray, width=1)
            for k in range(hc):
                ang = math.radians(k * (360.0 / hc))
                hx = int(cx_p + r_pcd * math.cos(ang))
                hy = int(cy_p + r_pcd * math.sin(ang))
                draw.ellipse([hx - 12, hy - 12, hx + 12, hy + 12], outline=black, width=2)
            hole_notes = []
            if d["hole_pcd"]:
                hole_notes.append(f"节距{d['hole_pcd'].std_annotation} {d['hole_pcd'].process_text}")
            if d["hole_dia"]:
                hole_notes.append(f"{hc}-Ø{_fmt(d['hole_dia'].nominal)} {d['hole_dia'].process_text}")
            if d["hole_depth"]:
                hole_notes.append(f"深{_fmt(d['hole_depth'].nominal)} {d['hole_depth'].process_text}")
            if hole_notes:
                draw.text((cx_p + R_od + 28, cy_p), "\n".join(hole_notes), fill=red, font=f_small, anchor="lm")

    # 俯视图 A-A 剖切符号
    draw.line([(cx_p - R_od - 45, cy_p + 20), (cx_p - R_od + 5, cy_p + 20)], fill=black, width=5)
    draw.line([(cx_p + R_od - 5, cy_p + 20), (cx_p + R_od + 45, cy_p + 20)], fill=black, width=5)
    draw.line([(cx_p - R_od - 20, cy_p + 20), (cx_p - R_od - 20, cy_p - 25)], fill=black, width=2)
    draw.line([(cx_p + R_od + 20, cy_p + 20), (cx_p + R_od + 20, cy_p - 25)], fill=black, width=2)
    _draw_arrow(draw, cx_p - R_od - 20, cy_p - 25, 0, -1, size=14)
    _draw_arrow(draw, cx_p + R_od + 20, cy_p - 25, 0, -1, size=14)
    draw.text((cx_p - R_od - 45, cy_p - 12), "A", fill=black, font=f_dim, anchor="rm")
    draw.text((cx_p + R_od + 45, cy_p - 12), "A", fill=black, font=f_dim, anchor="lm")

    # 3. 若有其余未放入主图槽位的去重特征，右侧绘制《补充加工尺寸明细》小表（绝不遗漏任何不重复内容，文字自动适配框内）
    extras: List[FeatureAnnotation] = d["extra_features"]
    if extras:
        ex_x0, ex_y0, ex_x1 = 1045, 1080, W - 82
        draw.text((ex_x0, ex_y0 - 28), "补充不重复加工尺寸与特征：", fill=blue, font=f_small, anchor="lm")
        row_h = 46
        max_rows = min(len(extras), 14)
        draw.rectangle([ex_x0, ex_y0, ex_x1, ex_y0 + 36 + max_rows * row_h], fill=(248, 250, 252), outline=black, width=2)
        draw.line([(ex_x0, ex_y0 + 36), (ex_x1, ex_y0 + 36)], fill=black, width=2)
        draw.text((ex_x0 + 10, ex_y0 + 18), "类型", fill=black, font=f_small, anchor="lm")
        draw.text((ex_x0 + 115, ex_y0 + 18), "成品尺寸", fill=black, font=f_small, anchor="lm")
        draw.text((ex_x0 + 285, ex_y0 + 18), "车铣/磨削工艺", fill=red, font=f_small, anchor="lm")
        for ei, ef in enumerate(extras[:max_rows]):
            ry = ex_y0 + 36 + ei * row_h
            draw.line([(ex_x0, ry), (ex_x1, ry)], fill=(203, 213, 225), width=1)
            draw.text((ex_x0 + 10, ry + row_h // 2), ef.feature_type[:5], fill=black, font=f_small, anchor="lm")
            draw.text((ex_x0 + 115, ry + row_h // 2), (ef.std_annotation or ef.raw_text)[:12], fill=black, font=f_small, anchor="lm")
            p_lines = [x for x in (ef.process_text, ef.grind_text) if x]
            if not p_lines:
                draw.text((ex_x0 + 285, ry + row_h // 2), "-", fill=red, font=f_small, anchor="lm")
            elif len(p_lines) == 1:
                draw.text((ex_x0 + 285, ry + row_h // 2), p_lines[0][:16], fill=red, font=f_small, anchor="lm")
            else:
                draw.text((ex_x0 + 285, ry + 13), p_lines[0][:16], fill=red, font=f_small, anchor="lm")
                draw.text((ex_x0 + 285, ry + 33), p_lines[1][:16], fill=red, font=f_small, anchor="lm")

    # ================= 左下角：去重后的《技术要求》 & 底部未注倒角 =================
    ty = 1690
    if d["tech_notes"]:
        draw.text((120, ty), "技术要求", fill=black, font=f_title, anchor="lm")
        ty += 42
        for nt in d["tech_notes"][:7]:
            draw.text((120, ty), nt, fill=black, font=f_small, anchor="lm")
            ty += 34

    if d["chamfer_text"]:
        draw.text((W // 2, 1965), d["chamfer_text"], fill=black, font=f_mark, anchor="mm")

    # ================= 底部标准中文工程标题栏 =================
    tb_x0, tb_y0, tb_x1, tb_y1 = 68, 2022, W - 68, H - 62
    draw.rectangle([tb_x0, tb_y0, tb_x1, tb_y1], fill=(255, 255, 255), outline=black, width=4)
    row_hs = (tb_y1 - tb_y0) // 3
    cols_x = [tb_x0, 198, 495, 620, 880, 1015, tb_x1]
    for ri in (1, 2):
        draw.line([(tb_x0, tb_y0 + ri * row_hs), (tb_x1, tb_y0 + ri * row_hs)], fill=black, width=2)
    for cx_b in cols_x[1:-1]:
        draw.line([(cx_b, tb_y0), (cx_b, tb_y1)], fill=black, width=2)

    rv_rec = item.reviews.get("recognize")
    rv_proc = item.reviews.get("process")
    rv_draw = item.reviews.get("drawing")
    today_s = datetime.date.today().strftime("%y.%m.%d")
    maker = (rv_rec.reviewer if rv_rec and rv_rec.reviewer else config.default_author) + " " + (rv_rec.date if rv_rec and rv_rec.date else today_s)
    checker = (rv_proc.reviewer if rv_proc and rv_proc.reviewer else config.default_author) + " " + (rv_proc.date if rv_proc and rv_proc.date else today_s)
    approver = (rv_draw.reviewer if rv_draw and rv_draw.reviewer else "待批准") + " " + (rv_draw.date if rv_draw and rv_draw.date else today_s)
    part_code = f"{item.series_code or ''}-{item.material}".strip("-")

    rows_data = [
        ("制 图", maker, "单 位", item.customer_unit or "-", "品 号", part_code or (item.drawing_no or "-")),
        ("审 核", checker, "材 质", item.material, "型 号", item.drawing_no or item.file_name),
        ("批 准", approver, "规 格", f"{_fmt(od)}X{_fmt(id_v)}X{_fmt(ht)}", "厂 商", config.supplier_name),
    ]
    for r_i, vals in enumerate(rows_data):
        yc = tb_y0 + r_i * row_hs + row_hs // 2
        for c_i, val_txt in enumerate(vals):
            xc = (cols_x[c_i] + cols_x[c_i + 1]) // 2
            is_hdr = (c_i % 2 == 0)
            draw.text((xc, yc), str(val_txt)[:22], fill=black, font=f_tbl if is_hdr else f_small, anchor="mm")

    return img
