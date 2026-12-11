"""高清车铣标注图纸、气泡图（JPG/PDF）及《全尺寸检验报告》Excel 导出。"""

from __future__ import annotations

from pathlib import Path
from typing import Tuple

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from PIL import Image, ImageDraw

from app.models import AppConfig, DrawingItem
from app.ocr_recognizer import load_drawing_image
from app.paths import load_chinese_font


def _draw_process_overlay(img: Image.Image, item: DrawingItem) -> Image.Image:
    """在图纸图像上叠加脱敏遮罩、红色车铣/磨削工艺尺寸、附带技术要求与红框工艺印章。"""
    canvas = img.copy()
    draw = ImageDraw.Draw(canvas)
    w, h = canvas.size
    base = max(w, h)
    font_size = max(18, int(base * 0.015))
    stamp_font_size = max(24, int(base * 0.022))
    font = load_chinese_font(font_size)
    stamp_font = load_chinese_font(stamp_font_size)
    red = (210, 20, 20)
    blue = (25, 85, 190)
    line_w = max(2, int(base * 0.0014))

    # 1. 先绘制脱敏白色遮罩（遮盖客户 Logo 与版权声明）
    for mask in item.redactions:
        x0 = int(mask.x * w)
        y0 = int(mask.y * h)
        x1 = int((mask.x + mask.w) * w)
        y1 = int((mask.y + mask.h) * h)
        draw.rectangle([x0, y0, x1, y1], fill=(255, 255, 255))

    # 2. 绘制特征车铣红字 + 克兰磨削/缩公差辅助标注
    for feat in item.features:
        if not feat.show_process:
            continue
        lines = []
        if feat.process_text:
            lines.append(feat.process_text)
        if feat.grind_text:
            lines.append(feat.grind_text)
        if feat.shrunk_tol_text:
            lines.append(f"[内控:{feat.shrunk_tol_text}]")
        if not lines:
            continue
        label = "\n".join(lines)

        ax = int(feat.anchor_x * w)
        ay = int(feat.anchor_y * h)
        px = int(feat.process_x * w)
        py = int(feat.process_y * h)

        draw.line([(ax, ay), (px, py)], fill=(220, 60, 60), width=max(1, line_w - 1))
        bbox = draw.multiline_textbbox((px, py), label, font=font, anchor="mm", align="center")
        pad = max(3, int(font_size * 0.18))
        draw.rectangle([bbox[0] - pad, bbox[1] - pad, bbox[2] + pad, bbox[3] + pad], fill=(255, 250, 250))
        draw.multiline_text((px, py), label, fill=red, font=font, anchor="mm", align="center")

    # 3. 绘制图纸附带技术要求（抛光光带、打字、未注倒角、粗糙度、槽要求等）
    for req in item.requirements:
        if not req.enabled or not req.annotation_text:
            continue
        rx = int(req.x * w)
        ry = int(req.y * h)
        bbox = draw.textbbox((rx, ry), req.annotation_text, font=font, anchor="mm")
        pad_x = max(5, int(font_size * 0.25))
        pad_y = max(3, int(font_size * 0.16))
        if req.framed:
            draw.rectangle([bbox[0] - pad_x, bbox[1] - pad_y, bbox[2] + pad_x, bbox[3] + pad_y],
                           fill=(255, 255, 255), outline=blue, width=max(2, line_w))
        else:
            draw.rectangle([bbox[0] - pad_x, bbox[1] - pad_y, bbox[2] + pad_x, bbox[3] + pad_y],
                           fill=(255, 252, 245))
        draw.text((rx, ry), req.annotation_text, fill=red if req.category in ("打字标记", "未注倒角", "抛光光带") else blue, font=font, anchor="mm")

    # 4. 绘制红框工艺印章与文字要求
    for st in item.stamps:
        sx = int(st.x * w)
        sy = int(st.y * h)
        f = stamp_font if st.framed else font
        bbox = draw.textbbox((sx, sy), st.text, font=f, anchor="mm")
        pad_x = max(8, int(stamp_font_size * 0.35))
        pad_y = max(4, int(stamp_font_size * 0.2))
        if st.framed:
            draw.rectangle(
                [bbox[0] - pad_x, bbox[1] - pad_y, bbox[2] + pad_x, bbox[3] + pad_y],
                fill=(255, 255, 255),
                outline=red,
                width=max(3, line_w + 1),
            )
        else:
            draw.rectangle([bbox[0] - 4, bbox[1] - 2, bbox[2] + 4, bbox[3] + 2], fill=(255, 255, 255))
        draw.text((sx, sy), st.text, fill=red, font=f, anchor="mm")

    # 5. 绘制工艺计算及加工图纸环节的人工附加注释
    for note in item.canvas_notes:
        if note.stage not in ("process", "drawing") or not note.text.strip():
            continue
        nx = int(note.x * w)
        ny = int(note.y * h)
        bbox = draw.textbbox((nx, ny), note.text, font=font, anchor="mm")
        draw.rectangle([bbox[0] - 6, bbox[1] - 3, bbox[2] + 6, bbox[3] + 3], fill=(255, 255, 240), outline=blue, width=max(1, line_w))
        draw.text((nx, ny), note.text, fill=blue, font=font, anchor="mm")

    return canvas


def _draw_recognized_overlay(img: Image.Image, item: DrawingItem) -> Image.Image:
    """绘制第②步识别图纸（100%保留原图无删改 + 外扩空白边栏引出识别转换标注 + 族表匹配空心框）。"""
    w, h = img.size
    margin_l = max(420, int(w * 0.25))
    margin_r = max(420, int(w * 0.25))
    margin_b = max(240, int(h * 0.14))
    canvas = Image.new("RGB", (w + margin_l + margin_r, h + margin_b), (255, 255, 255))
    canvas.paste(img, (margin_l, 0))
    draw = ImageDraw.Draw(canvas)
    base = max(w, h)
    font = load_chinese_font(max(16, int(base * 0.013)))
    small_font = load_chinese_font(max(14, int(base * 0.0105)))
    blue = (30, 64, 175)
    green = (21, 128, 61)
    red = (185, 28, 28)
    line_w = max(2, int(base * 0.0012))

    # 原图外边框细分隔线
    draw.rectangle([margin_l, 0, margin_l + w, h], outline=(203, 213, 225), width=max(1, line_w - 1))

    if len(item.series_table_bbox) >= 4:
        tx0, ty0, tx1, ty1 = [int(v * s) for v, s in zip(item.series_table_bbox[:4], (w, h, w, h))]
        draw.rectangle([margin_l + tx0, ty0, margin_l + tx1, ty1], outline=green, width=max(2, line_w))
        if len(item.series_table_bbox) >= 6 and item.series_table_bbox[5] > item.series_table_bbox[4]:
            my0, my1 = int(item.series_table_bbox[4] * h), int(item.series_table_bbox[5] * h)
            draw.rectangle([margin_l + tx0, my0, margin_l + tx1, my1], outline=green, width=max(3, line_w + 1))
            draw.text((margin_l + w + 18, max(8, my0)), f"族表匹配 {item.series_code} → {item.od:g}×{item.id_val:g}×{item.height:g}", fill=green, font=font)

    left_feats = []
    right_feats = []
    for idx, feat in enumerate(item.features, start=1):
        ax, ay = margin_l + int(feat.anchor_x * w), int(feat.anchor_y * h)
        bw, bh = max(16, int(w * 0.008)), max(10, int(h * 0.006))
        draw.rectangle([ax - bw, ay - bh, ax + bw, ay + bh], outline=blue, width=max(1, line_w - 1))
        if feat.anchor_x < 0.50:
            left_feats.append((idx, feat, ax, ay, bw))
        else:
            right_feats.append((idx, feat, ax, ay, bw))

    min_gap = max(28, int(base * 0.018))
    for is_left, grp in ((True, left_feats), (False, right_feats)):
        grp.sort(key=lambda t: t[3])
        cur_y = 20
        for idx, feat, ax, ay, bw in grp:
            ty = max(cur_y, ay)
            ty = min(ty, h - 20)
            cur_y = ty + min_gap
            parts = [f"#{idx}"]
            if feat.std_annotation and feat.std_annotation != feat.raw_text:
                parts.append(feat.std_annotation)
            if feat.grind_text:
                parts.append(feat.grind_text)
            if feat.process_text:
                parts.append(feat.process_text)
            if len(parts) == 1:
                parts.append(feat.raw_text[:22])
            lbl = " ".join(parts)
            if is_left:
                edge_x = margin_l - 16
                anchor_x_edge = ax - bw
                bb = draw.textbbox((edge_x, ty), lbl, font=small_font, anchor="rm")
                draw.line([(anchor_x_edge, ay), (edge_x, ty)], fill=(59, 130, 246), width=max(1, line_w - 1))
                draw.rectangle([bb[0] - 4, bb[1] - 2, bb[2] + 4, bb[3] + 2], fill=(239, 246, 255), outline=(59, 130, 246), width=1)
                draw.text((edge_x, ty), lbl, fill=blue, font=small_font, anchor="rm")
            else:
                edge_x = margin_l + w + 16
                anchor_x_edge = ax + bw
                bb = draw.textbbox((edge_x, ty), lbl, font=small_font, anchor="lm")
                draw.line([(anchor_x_edge, ay), (edge_x, ty)], fill=(59, 130, 246), width=max(1, line_w - 1))
                draw.rectangle([bb[0] - 4, bb[1] - 2, bb[2] + 4, bb[3] + 2], fill=(239, 246, 255), outline=(59, 130, 246), width=1)
                draw.text((edge_x, ty), lbl, fill=blue, font=small_font, anchor="lm")

    # 底部图外空白栏展示技术要求
    enabled_reqs = [rq for rq in item.requirements if rq.enabled and rq.annotation_text]
    if enabled_reqs:
        row_h = max(28, int(base * 0.017))
        col_w = int(w * 0.49)
        draw.text((margin_l + 8, h + 14), "识别到的图纸附带技术要求与标准转译（位于图外不遮挡原图）：", fill=blue, font=font)
        for r_i, req in enumerate(enabled_reqs):
            col = r_i % 2
            row = r_i // 2
            rx = margin_l + 12 + col * col_w
            ry = h + 18 + (row + 1) * row_h
            if ry > h + margin_b - 18:
                break
            col_c = red if req.category in ("打字标记", "未注倒角", "抛光光带") else blue
            draw.text((rx, ry), f"· [{req.category}] {req.annotation_text}", fill=col_c, font=small_font)

    for note in item.canvas_notes:
        if note.stage != "recognize" or not note.text.strip():
            continue
        nx, ny = margin_l + int(note.x * w), int(note.y * h)
        bb = draw.textbbox((nx, ny), note.text, font=small_font, anchor="mm")
        draw.rectangle([bb[0] - 5, bb[1] - 3, bb[2] + 5, bb[3] + 3], fill=(254, 249, 195), outline=blue, width=1)
        draw.text((nx, ny), note.text, fill=blue, font=small_font, anchor="mm")

    return canvas


def _draw_bubble_overlay(img: Image.Image, item: DrawingItem) -> Image.Image:
    """绘制第③步气泡图（四周留白缓冲带 + 零遮挡气泡引线 + 右侧对照表，绝不遮盖原图任何内容）。"""
    w, h = img.size
    pad_x = max(80, int(w * 0.065))
    pad_y = max(70, int(h * 0.055))
    panel_w = max(560, int(w * 0.34))
    canvas_h = h + pad_y * 2
    canvas = Image.new("RGB", (w + pad_x * 2 + panel_w, canvas_h), (255, 255, 255))
    canvas.paste(img, (pad_x, pad_y))
    draw = ImageDraw.Draw(canvas)
    base = max(w, h)
    r = max(16, int(base * 0.012))
    font = load_chinese_font(max(14, int(r * 1.05)))
    note_font = load_chinese_font(max(15, int(base * 0.013)))
    panel_hdr_font = load_chinese_font(max(20, int(base * 0.014)))
    panel_font = load_chinese_font(max(15, int(base * 0.010)))
    red = (215, 24, 24)
    blue = (25, 85, 190)
    dark = (15, 23, 42)
    line_w = max(2, int(base * 0.0014))

    for idx, feat in enumerate(item.features, start=1):
        if not feat.show_bubble:
            continue
        ax = pad_x + int(feat.anchor_x * w)
        ay = pad_y + int(feat.anchor_y * h)
        bx = pad_x + int(feat.bubble_x * w)
        by = pad_y + int(feat.bubble_y * h)
        num = feat.bubble_no or idx

        draw.line([(ax, ay), (bx, by)], fill=red, width=line_w)
        draw.ellipse([bx - r, by - r, bx + r, by + r], fill=(255, 255, 255), outline=red, width=line_w)
        draw.text((bx, by), str(num), fill=red, font=font, anchor="mm")

    for note in item.canvas_notes:
        if note.stage != "bubble" or not note.text.strip():
            continue
        nx = pad_x + int(note.x * w)
        ny = pad_y + int(note.y * h)
        bbox = draw.textbbox((nx, ny), note.text, font=note_font, anchor="mm")
        draw.rectangle([bbox[0] - 6, bbox[1] - 3, bbox[2] + 6, bbox[3] + 3], fill=(255, 255, 240), outline=blue, width=max(1, line_w))
        draw.text((nx, ny), note.text, fill=blue, font=note_font, anchor="mm")

    # 右侧独立拼接《气泡编号与原图→加工图处理对照表》
    panel_x0 = w + pad_x * 2
    draw.line([(panel_x0 + 4, 0), (panel_x0 + 4, canvas_h)], fill=(203, 213, 225), width=max(2, line_w))
    px = panel_x0 + 18
    py = 24
    step_y = max(24, int(canvas_h * 0.022))
    draw.text((px, py), f"气泡对照与原图→加工图处理流程 ({item.drawing_no or item.file_name})", fill=blue, font=panel_hdr_font)
    py += int(step_y * 1.35)
    meta_s = f"材质:{item.material} | 单位:{item.customer_unit or '-'} | 规格:{item.od:g}*{item.id_val:g}*{item.height:g}"
    if item.series_code:
        meta_s += f" | 族表:{item.series_code}"
    draw.text((px, py), meta_s, fill=dark, font=panel_font)
    py += int(step_y * 1.15)
    draw.line([(px, py), (panel_x0 + panel_w - 16, py)], fill=(148, 163, 184), width=1)
    py += 8

    for idx, feat in enumerate(item.features, start=1):
        if py > canvas_h - step_y * 6:
            break
        num = feat.bubble_no or idx
        proc_s = " / ".join(x for x in (feat.std_annotation, feat.grind_text, feat.process_text) if x and x != feat.raw_text)
        line_txt = f"#{num} [{feat.feature_type}] {feat.raw_text}"
        if proc_s:
            line_txt += f"  →  {proc_s}"
        draw.text((px, py), line_txt[:54], fill=dark, font=panel_font)
        py += step_y

    enabled_reqs = [rq for rq in item.requirements if rq.enabled and rq.annotation_text]
    if enabled_reqs and py < canvas_h - step_y * 2:
        py += 6
        draw.line([(px, py), (panel_x0 + panel_w - 16, py)], fill=(148, 163, 184), width=1)
        py += 10
        draw.text((px, py), "技术要求与工艺规范转译：", fill=red, font=panel_font)
        py += step_y
        for rq in enabled_reqs:
            if py > canvas_h - step_y:
                break
            draw.text((px, py), f"· [{rq.category}] {rq.annotation_text}"[:54], fill=blue, font=panel_font)
            py += step_y

    return canvas


def _save_image_as(img: Image.Image, out_path: Path, fmt: str) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fmt_low = fmt.lower().lstrip(".")
    if fmt_low == "pdf":
        img.save(str(out_path), "PDF", resolution=200.0)
    else:
        img.save(str(out_path), "JPEG", quality=95)
    return out_path


def export_recognized_drawing(item: DrawingItem, config: AppConfig, out_path: str | Path, fmt: str = "jpg") -> Path:
    """导出第②步识别标注图（含脱敏、族表匹配高亮与原图→加工图转换标注）。"""
    img, _ = load_drawing_image(item.file_path, pdf_dpi=config.recognition.pdf_dpi, rotation_deg=item.rotation_deg)
    annotated = _draw_recognized_overlay(img, item)
    return _save_image_as(annotated, Path(out_path), fmt)


def export_process_drawing(
    item: DrawingItem,
    config: AppConfig,
    out_path: str | Path,
    fmt: str = "jpg",
    mode: str = "synthesized",
) -> Path:
    """导出标准加工图纸（默认 mode='synthesized' 自动重绘无重复加工图；可选 mode='overlay' 原图叠加）。"""
    if mode == "synthesized":
        from app.machining_drawing_generator import generate_machining_drawing

        rendered = generate_machining_drawing(item, config)
        return _save_image_as(rendered, Path(out_path), fmt)
    img, _ = load_drawing_image(item.file_path, pdf_dpi=config.recognition.pdf_dpi, rotation_deg=item.rotation_deg)
    annotated = _draw_process_overlay(img, item)
    return _save_image_as(annotated, Path(out_path), fmt)


def export_bubble_drawing(item: DrawingItem, config: AppConfig, out_path: str | Path, fmt: str = "pdf") -> Path:
    """导出红圈气泡图（PDF 或 JPG）。"""
    img, _ = load_drawing_image(item.file_path, pdf_dpi=config.recognition.pdf_dpi, rotation_deg=item.rotation_deg)
    bubbled = _draw_bubble_overlay(img, item)
    return _save_image_as(bubbled, Path(out_path), fmt)


def export_inspection_report(item: DrawingItem, config: AppConfig, out_path: str | Path) -> Path:
    """按东新标准《全尺寸检验报告》格式导出 Excel 文件。"""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "全尺寸检验报告"

    thin = Side(style="thin", color="334155")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    title_font = Font(name="微软雅黑", size=14, bold=True, color="0F172A")
    sec_font = Font(name="微软雅黑", size=10, bold=True, color="1E293B")
    hdr_font = Font(name="微软雅黑", size=10, bold=True, color="FFFFFF")
    body_font = Font(name="微软雅黑", size=10, color="0F172A")
    sec_fill = PatternFill("solid", fgColor="E2E8F0")
    hdr_fill = PatternFill("solid", fgColor="1E3A8A")
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    left = Alignment(horizontal="left", vertical="center", wrap_text=True)

    ws.merge_cells("A1:E1")
    ws["A1"] = f"{config.supplier_name}\n全尺寸检验报告"
    ws["A1"].font = title_font
    ws["A1"].alignment = center
    ws.row_dimensions[1].height = 42

    ws.merge_cells("A2:E2")
    ws["A2"] = "一、基本信息"
    ws["A2"].font = sec_font
    ws["A2"].fill = sec_fill
    ws["A2"].alignment = left

    info_rows = [
        ("单位名称", item.customer_unit or config.default_customer_name, "材    质", item.material),
        ("图    号", item.drawing_no, "规    格", f"{item.od}*{item.id_val}*{item.height}"),
        ("检验数量", item.quantity, "合格数量", ""),
    ]
    for offset, (k1, v1, k2, v2) in enumerate(info_rows, start=3):
        ws.cell(offset, 1, k1).font = sec_font
        ws.cell(offset, 2, v1).font = body_font
        ws.cell(offset, 3, k2).font = sec_font
        ws.merge_cells(start_row=offset, start_column=4, end_row=offset, end_column=5)
        ws.cell(offset, 4, v2).font = body_font
        ws.row_dimensions[offset].height = 22
        for c in range(1, 6):
            cell = ws.cell(offset, c)
            cell.border = border
            cell.alignment = center

    ws.merge_cells("A6:E6")
    ws["A6"] = "二、检验项目"
    ws["A6"].font = sec_font
    ws["A6"].fill = sec_fill
    ws["A6"].alignment = left

    headers = ["气泡序号", "图纸尺寸", "特征类型", "实测值", "车铣参考工艺尺寸"]
    for c, h_text in enumerate(headers, start=1):
        cell = ws.cell(7, c, h_text)
        cell.font = hdr_font
        cell.fill = hdr_fill
        cell.alignment = center
        cell.border = border
    ws.row_dimensions[7].height = 24

    row_idx = 8
    for idx, feat in enumerate(item.features, start=1):
        ws.cell(row_idx, 1, feat.bubble_no or idx).alignment = center
        ws.cell(row_idx, 2, feat.raw_text).alignment = center
        ws.cell(row_idx, 3, feat.feature_type).alignment = center
        ws.cell(row_idx, 4, feat.shrunk_tol_text or "").alignment = center
        proc_str = " / ".join(x for x in (feat.process_text, feat.grind_text) if x)
        ws.cell(row_idx, 5, proc_str).alignment = center
        ws.row_dimensions[row_idx].height = 20
        for c in range(1, 6):
            cell = ws.cell(row_idx, c)
            cell.font = body_font
            cell.border = border
        row_idx += 1

    # 三、图纸附带技术要求核对项
    enabled_reqs = [r for r in item.requirements if r.enabled]
    if enabled_reqs:
        ws.merge_cells(start_row=row_idx, start_column=1, end_row=row_idx, end_column=5)
        ws.cell(row_idx, 1, "三、图纸附带技术要求核对").font = sec_font
        ws.cell(row_idx, 1).fill = sec_fill
        ws.cell(row_idx, 1).alignment = left
        row_idx += 1
        for r_idx, req in enumerate(enabled_reqs, start=1):
            ws.cell(row_idx, 1, f"R{r_idx}").alignment = center
            ws.cell(row_idx, 2, req.category).alignment = center
            ws.merge_cells(start_row=row_idx, start_column=3, end_row=row_idx, end_column=5)
            ws.cell(row_idx, 3, req.annotation_text).alignment = left
            ws.row_dimensions[row_idx].height = 20
            for c in range(1, 6):
                ws.cell(row_idx, c).font = body_font
                ws.cell(row_idx, c).border = border
            row_idx += 1

    # 留足 3 个空白备用行
    for _ in range(3):
        ws.row_dimensions[row_idx].height = 20
        for c in range(1, 6):
            ws.cell(row_idx, c, "").border = border
        row_idx += 1

    ws.merge_cells(start_row=row_idx, start_column=1, end_row=row_idx, end_column=2)
    ws.cell(row_idx, 1, "检验结论：").font = sec_font
    ws.merge_cells(start_row=row_idx, start_column=3, end_row=row_idx, end_column=5)
    ws.cell(row_idx, 3, "检验员/日期：").font = sec_font
    ws.row_dimensions[row_idx].height = 26
    for c in range(1, 6):
        ws.cell(row_idx, c).border = border
        ws.cell(row_idx, c).alignment = left

    widths = [12, 24, 16, 18, 24]
    for c, w in enumerate(widths, start=1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(c)].width = w

    wb.save(str(out))
    return out


def export_recognition_table(item: DrawingItem, config: AppConfig, out_path: str | Path) -> Path:
    """导出第②步结构化识别结果表（参考气泡图标注对比清单与全尺寸检验报告，含动态特征与审核签核）。"""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "结构化识别结果"

    thin = Side(style="thin", color="334155")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    title_font = Font(name="微软雅黑", size=14, bold=True, color="0F172A")
    sec_font = Font(name="微软雅黑", size=10, bold=True, color="1E293B")
    hdr_font = Font(name="微软雅黑", size=10, bold=True, color="FFFFFF")
    body_font = Font(name="微软雅黑", size=10, color="0F172A")
    sec_fill = PatternFill("solid", fgColor="E2E8F0")
    hdr_fill = PatternFill("solid", fgColor="1E3A8A")
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    left = Alignment(horizontal="left", vertical="center", wrap_text=True)

    ws.merge_cells("A1:K1")
    ws["A1"] = f"图纸结构化识别结果表（图号：{item.drawing_no or item.file_name} · 共识别 {len(item.features)} 项）"
    ws["A1"].font = title_font
    ws["A1"].alignment = center
    ws.row_dimensions[1].height = 32

    rv = item.reviews.get("recognize")
    meta_rows = [
        ("图号", item.drawing_no, "材质", item.material, "规格(OD*ID*H)", f"{item.od:g}*{item.id_val:g}*{item.height:g}"),
        ("原图保留", "完整保留原图（无客户删改/无遮挡）", "识别状态", item.status_text, "审核人/日期", f"{rv.reviewer if rv else '-'} / {rv.date if rv else '-'}"),
    ]
    for off, (k1, v1, k2, v2, k3, v3) in enumerate(meta_rows, start=2):
        ws.cell(off, 1, k1).font = sec_font
        ws.merge_cells(start_row=off, start_column=2, end_row=off, end_column=3)
        ws.cell(off, 2, v1).font = body_font
        ws.cell(off, 4, k2).font = sec_font
        ws.merge_cells(start_row=off, start_column=5, end_row=off, end_column=7)
        ws.cell(off, 5, v2).font = body_font
        ws.cell(off, 8, k3).font = sec_font
        ws.merge_cells(start_row=off, start_column=9, end_row=off, end_column=11)
        ws.cell(off, 9, v3).font = body_font
        ws.row_dimensions[off].height = 22
        for c in range(1, 12):
            ws.cell(off, c).border = border
            ws.cell(off, c).alignment = center

    ws.merge_cells("A4:K4")
    ws["A4"] = f"一、结构化尺寸与几何特征明细（本图共 {len(item.features)} 项，含原图→加工图转换说明）"
    ws["A4"].font = sec_font
    ws["A4"].fill = sec_fill
    ws["A4"].alignment = left

    headers = ["序号", "图纸原始尺寸", "特征类型", "名义值", "上公差", "下公差", "关联基准", "转换后成品标注", "车铣/磨削工艺", "原图→加工图处理说明", "来源/备注"]
    for c, h in enumerate(headers, start=1):
        cell = ws.cell(5, c, h)
        cell.font = hdr_font
        cell.fill = hdr_fill
        cell.border = border
        cell.alignment = center
    ws.row_dimensions[5].height = 24

    r = 6
    for idx, feat in enumerate(item.features, start=1):
        proc_s = " / ".join(x for x in (feat.process_text, feat.grind_text) if x)
        vals = [
            idx, feat.raw_text, feat.feature_type, feat.nominal,
            feat.tol_upper, feat.tol_lower, feat.datum or "-",
            feat.std_annotation or "-", proc_s or "-",
            feat.transform_note or feat.rule_basis or "-",
            f"{feat.source}" + (f": {feat.remark}" if feat.remark else ""),
        ]
        for c, v in enumerate(vals, start=1):
            cell = ws.cell(r, c, v)
            cell.font = body_font
            cell.border = border
            cell.alignment = left if c in (10, 11) else center
        ws.row_dimensions[r].height = 20
        r += 1

    # 二、图纸附带技术要求
    r += 1
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=11)
    ws.cell(r, 1, "二、识别到的图纸附带技术要求").font = sec_font
    ws.cell(r, 1).fill = sec_fill
    ws.cell(r, 1).alignment = left
    r += 1
    for q_idx, req in enumerate(item.requirements, start=1):
        ws.cell(r, 1, f"R{q_idx}").alignment = center
        ws.cell(r, 2, req.category).alignment = center
        ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=7)
        ws.cell(r, 3, req.annotation_text).alignment = left
        ws.merge_cells(start_row=r, start_column=8, end_row=r, end_column=11)
        ws.cell(r, 8, req.source_text).alignment = left
        for c in range(1, 12):
            ws.cell(r, c).font = body_font
            ws.cell(r, c).border = border
        r += 1

    if rv and rv.remark:
        ws.merge_cells(start_row=r + 1, start_column=1, end_row=r + 1, end_column=11)
        ws.cell(r + 1, 1, f"审核意见（{rv.status}）：{rv.remark}").font = sec_font

    widths = [7, 22, 13, 10, 9, 9, 9, 20, 22, 34, 18]
    for c, w in enumerate(widths, start=1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(c)].width = w

    # 第二页：原图→加工图处理流程清单
    ws2 = wb.create_sheet("原图到加工图处理流程")
    ws2.merge_cells("A1:D1")
    ws2["A1"] = f"原图到加工图分步处理流程（{item.drawing_no or item.file_name}）"
    ws2["A1"].font = title_font
    ws2["A1"].alignment = center
    ws2.row_dimensions[1].height = 30
    for c, h in enumerate(["步骤/特征", "原图依据", "应用工艺/转换规则", "转换结果"], start=1):
        cell = ws2.cell(2, c, h)
        cell.font = hdr_font
        cell.fill = hdr_fill
        cell.border = border
        cell.alignment = center
    ws2.row_dimensions[2].height = 24
    for sr, st in enumerate(item.transform_steps, start=3):
        for c, k in enumerate(("step", "source", "rule", "result"), start=1):
            cell = ws2.cell(sr, c, st.get(k, ""))
            cell.font = body_font
            cell.border = border
            cell.alignment = left
        ws2.row_dimensions[sr].height = 22
    for c, w in enumerate([20, 30, 42, 34], start=1):
        ws2.column_dimensions[openpyxl.utils.get_column_letter(c)].width = w

    wb.save(str(out))
    return out
