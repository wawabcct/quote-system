"""纯本地离线图纸识别模块（RapidOCR + PyMuPDF + 工程图纸解析 + 可选本机 Ollama）。"""

from __future__ import annotations

import base64
import io
import json
import math
import os
import re
import threading
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pymupdf
from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = None

from app.models import (
    AppConfig,
    CanvasNote,
    DrawingItem,
    DrawingNoteRequirement,
    FeatureAnnotation,
    RedactionMask,
)
from app.paths import get_bundle_root, is_frozen
from app.pricing_engine import calculate_quote
from app.process_engine import compute_drawing_process


SUPPORTED_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".pdf"}
IGNORED_DIR_NAMES = {"quotesystem", "dist", "build", "__pycache__", ".git", "output", "node_modules"}
REFERENCE_IMAGE_KEYWORDS = ("余量标准", "收缩比标准", "反应斜度", "槽、孔余量", "槽孔余量")

_OCR_ENGINE = None
_OCR_LOCK = threading.Lock()


def get_ocr_engine():
    """懒加载全局 RapidOCR 离线实例（线程安全，兼容 PyInstaller 冻结路径）。"""
    global _OCR_ENGINE
    with _OCR_LOCK:
        if _OCR_ENGINE is None:
            from rapidocr_onnxruntime import RapidOCR

            kwargs: Dict[str, Any] = {
                "intra_op_num_threads": 4,
                "inter_op_num_threads": 1,
            }
            if is_frozen():
                bundle_rapid = get_bundle_root() / "rapidocr_onnxruntime"
                cfg_p = bundle_rapid / "config.yaml"
                models_d = bundle_rapid / "models"
                if cfg_p.exists():
                    kwargs["config_path"] = str(cfg_p)
                det_m = models_d / "ch_PP-OCRv4_det_infer.onnx"
                cls_m = models_d / "ch_ppocr_mobile_v2.0_cls_infer.onnx"
                rec_m = models_d / "ch_PP-OCRv4_rec_infer.onnx"
                if det_m.exists():
                    kwargs["det_model_path"] = str(det_m)
                if cls_m.exists():
                    kwargs["cls_model_path"] = str(cls_m)
                if rec_m.exists():
                    kwargs["rec_model_path"] = str(rec_m)
            try:
                _OCR_ENGINE = RapidOCR(**kwargs)
            except Exception:
                _OCR_ENGINE = RapidOCR()
        return _OCR_ENGINE


def infer_meta_from_path(file_path: Path, root_dir: Path) -> Dict[str, str]:
    """根据文件路径与文件名智能预判图号、材质与客户单位。"""
    stem = file_path.stem
    full_up = str(file_path).upper()

    material = "SSiC(双向压常规)"
    if "DX101A" in full_up:
        material = "DX101A"
    elif "RBSIC" in full_up or "反应" in str(file_path):
        material = "RBSiC"
    elif "SSIC+G+P" in full_up:
        material = "SSiC+G+P"
    elif "SSIC+G" in full_up or "DX202" in full_up:
        material = "SSiC+G(DX202 10%G)"
    elif "SSIC+P" in full_up:
        material = "SSiC+P"
    elif "高密度" in str(file_path) or "1.97" in full_up:
        material = "SSiC(双向压高密度1.97-1.99)"
    elif "SSIC" in full_up:
        material = "SSiC(双向压常规)"

    # 提取图号（优先取空格前或标准图号格式）
    clean_stem = re.sub(r"(公制|高密度|DX101A|RBSIC|SSIC|（气泡图）|\(气泡图\)|\d{6})", "", stem, flags=re.IGNORECASE).strip(" -_")
    drawing_no = clean_stem or stem

    # 识别客户单位关键字
    customer_unit = ""
    unit_match = re.search(r"\b(A01|B02|B05|G01|G04|G22|G34|K08|K147|K160|Y25|DX083(?:-\d+)?|DX001-[A-Z0-9-]+|F83|F23|C33|C34|K49)\b", full_up)
    if unit_match:
        customer_unit = unit_match.group(1)

    return {
        "drawing_no": drawing_no,
        "material": material,
        "customer_unit": customer_unit,
    }


def create_drawing_items_from_files(file_paths: List[str | Path], config: AppConfig) -> List[DrawingItem]:
    """第①步：根据用户单选/多选的图纸文件列表构建待识别 DrawingItem 清单。"""
    items: List[DrawingItem] = []
    for raw_p in file_paths:
        fpath = Path(raw_p)
        if not fpath.exists() or fpath.suffix.lower() not in SUPPORTED_EXTS:
            continue
        meta = infer_meta_from_path(fpath, fpath.parent)
        item = DrawingItem(
            uid=uuid.uuid4().hex[:12],
            file_path=str(fpath),
            rel_path=fpath.name,
            file_name=fpath.name,
            drawing_no=meta["drawing_no"],
            material=meta["material"],
            customer_unit=meta["customer_unit"],
            status_text="待识别",
        )
        compute_drawing_process(item, config)
        calculate_quote(item, config)
        items.append(item)
    return items


def scan_drawing_folder(folder: str | Path, config: AppConfig) -> List[DrawingItem]:
    """递归扫描指定文件夹中的全部图纸文件，生成待识别清单。"""
    root = Path(folder)
    if not root.exists():
        return []

    items: List[DrawingItem] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d.lower() not in IGNORED_DIR_NAMES)
        for fname in sorted(filenames):
            fpath = Path(dirpath) / fname
            if fpath.suffix.lower() not in SUPPORTED_EXTS:
                continue
            if config.recognition.skip_reference_images:
                if any(k in fname for k in REFERENCE_IMAGE_KEYWORDS):
                    continue
            rel = str(fpath.relative_to(root))
            meta = infer_meta_from_path(fpath, root)
            item = DrawingItem(
                uid=uuid.uuid4().hex[:12],
                file_path=str(fpath),
                rel_path=rel,
                file_name=fname,
                drawing_no=meta["drawing_no"],
                material=meta["material"],
                customer_unit=meta["customer_unit"],
                status_text="待识别",
            )
            compute_drawing_process(item, config)
            calculate_quote(item, config)
            items.append(item)
    return items


def load_drawing_image(file_path: str | Path, pdf_dpi: int = 220, rotation_deg: int = 0) -> Tuple[Image.Image, List[Dict[str, Any]]]:
    """读取图片或 PDF 为标准 RGB Image，并提取 PDF 矢量文本块（如有）。"""
    path = Path(file_path)
    pdf_blocks: List[Dict[str, Any]] = []

    if path.suffix.lower() == ".pdf":
        doc = pymupdf.open(str(path))
        page = doc[0]
        zoom = pdf_dpi / 72.0
        mat = pymupdf.Matrix(zoom, zoom)
        pix = page.get_pixmap(matrix=mat, alpha=False)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)

        pw, ph = float(page.rect.width) or 1.0, float(page.rect.height) or 1.0
        for blk in page.get_text("words"):
            x0, y0, x1, y1, word = blk[:5]
            word = (word or "").strip()
            if word:
                pdf_blocks.append({
                    "text": word,
                    "cx": (x0 + x1) / (2.0 * pw),
                    "cy": (y0 + y1) / (2.0 * ph),
                    "score": 0.99,
                })
        doc.close()
    else:
        with Image.open(str(path)) as im:
            im = ImageOps.exif_transpose(im)
            img = im.convert("RGB")

    rot = rotation_deg % 360
    if rot:
        # PIL rotate 正值逆时针，顺时针旋转 90 -> rotate(-90)
        img = img.rotate(-rot, expand=True)
    return img, pdf_blocks


def _run_rapidocr_on_image(img: Image.Image, max_side: int = 2400, include_rot90: bool = True) -> List[Dict[str, Any]]:
    """对 PIL 图像执行离线 RapidOCR（含主区域90度补充扫描以识别竖向直径尺寸）。"""
    w, h = img.size
    scale = min(1.0, float(max_side) / max(w, h, 1))
    if scale < 1.0:
        proc_img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
    else:
        proc_img = img
    pw, ph = proc_img.size

    arr = np.array(proc_img)[:, :, ::-1]  # RGB -> BGR
    engine = get_ocr_engine()
    result, _ = engine(arr)
    if (not result or len(result) < 3) and max(w, h) > 1600 and max_side > 1600:
        fallback_scale = 1600.0 / max(w, h, 1)
        proc_img = img.resize((max(1, int(w * fallback_scale)), max(1, int(h * fallback_scale))), Image.Resampling.LANCZOS)
        pw, ph = proc_img.size
        result, _ = engine(np.array(proc_img)[:, :, ::-1])
    blocks: List[Dict[str, Any]] = []
    if result:
        for entry in result:
            box, text, score = entry[0], str(entry[1]).strip(), float(entry[2])
            if not text:
                continue
            xs = [pt[0] for pt in box]
            ys = [pt[1] for pt in box]
            cx = (min(xs) + max(xs)) / (2.0 * max(pw, 1))
            cy = (min(ys) + max(ys)) / (2.0 * max(ph, 1))
            blocks.append({"text": text, "cx": cx, "cy": cy, "score": score, "rot": 0})

    # 补充：将图像顺时针旋转90度再识别一次，捕捉工程图中垂直放置的 Ø 尺寸（如 Ø74.6±0.1）
    if include_rot90:
        rot_img = proc_img.rotate(-90, expand=True)
        rw, rh = rot_img.size
        rot_arr = np.array(rot_img)[:, :, ::-1]
        rot_res, _ = engine(rot_arr)
        if rot_res:
            existing = {b["text"].replace(" ", "") for b in blocks}
            for entry in rot_res:
                box, text, score = entry[0], str(entry[1]).strip(), float(entry[2])
                if not text or score < 0.65:
                    continue
                # 旋转90度（顺时针）后坐标反算回原图归一化坐标: orig_x = rot_y, orig_y = 1 - rot_x
                xs = [pt[0] for pt in box]
                ys = [pt[1] for pt in box]
                rcx = (min(xs) + max(xs)) / (2.0 * max(rw, 1))
                rcy = (min(ys) + max(ys)) / (2.0 * max(rh, 1))
                orig_cx = rcy
                orig_cy = 1.0 - rcx
                # 仅保留位于主视图区、且原扫描未完整识别出的含数字/直径块
                if 0.08 <= orig_cx <= 0.92 and 0.05 <= orig_cy <= 0.88:
                    norm_t = text.replace(" ", "")
                    if norm_t not in existing and re.search(r"\d", norm_t):
                        blocks.append({"text": text, "cx": orig_cx, "cy": orig_cy, "score": score, "rot": 90})
    return blocks


def _parse_tolerance_pair(text: str) -> Tuple[float, float]:
    """从尺寸文本中解析上下公差，返回 (tol_upper, tol_lower)。"""
    t = text.replace("＋", "+").replace("－", "-").replace("+/-", "±")
    m_sym = re.search(r"±\s*(\d+(?:\.\d+)?)", t)
    if m_sym:
        v = float(m_sym.group(1))
        return (v, -v)
    m_slash = re.search(r"([+-]?\d+(?:\.\d+)?)\s*/\s*([+-]?\d+(?:\.\d+)?)", t)
    if m_slash:
        return (float(m_slash.group(1)), float(m_slash.group(2)))
    m_single = re.search(r"(?<!\d)([+-]\d+(?:\.\d+)?)(?!\s*[xX*×])", t)
    if m_single:
        v = float(m_single.group(1))
        return (v, 0.0) if v >= 0 else (0.0, v)
    return (0.0, 0.0)


def _deconflict_positions(features: List[FeatureAnnotation], img: Optional[Image.Image] = None) -> None:
    """对识别特征气泡执行原图墨迹避让与防重叠排布（优先空白区或图外白边轨道，不遮挡原图）。"""
    ink_grid = None
    gw, gh = 120, 90
    if img is not None:
        try:
            gray = np.asarray(img.convert("L"))
            ih, iw = gray.shape
            cw = max(1, iw // gw)
            ch = max(1, ih // gh)
            trimmed = gray[: ch * gh, : cw * gw]
            # 单元格最小亮度 < 215 视作存在图纸线条或文字墨迹
            ink_grid = trimmed.reshape(gh, ch, gw, cw).min(axis=(1, 3)) < 215
        except Exception:
            ink_grid = None

    def _is_clear_white(bx: float, by: float) -> bool:
        # 位于图外四周扩展白边轨道时必定无墨迹
        if bx <= -0.015 or bx >= 1.015 or by <= -0.015 or by >= 1.015:
            return True
        if ink_grid is None:
            return True
        gx = min(gw - 1, max(0, int(bx * gw)))
        gy = min(gh - 1, max(0, int(by * gh)))
        x0, x1 = max(0, gx - 1), min(gw, gx + 2)
        y0, y1 = max(0, gy - 1), min(gh, gy + 2)
        return not bool(ink_grid[y0:y1, x0:x1].any())

    placed: List[Tuple[float, float]] = []
    angles = (-35, 35, -90, 90, 0, 180, -145, 145)
    for idx, feat in enumerate(features):
        ax, ay = feat.anchor_x, feat.anchor_y
        chosen: Optional[Tuple[float, float]] = None

        # 1. 优先在锚点邻近的纯白无墨迹区域落点
        if ink_grid is not None:
            for rad in (0.042, 0.068, 0.095, 0.125):
                for ang_deg in angles:
                    rad_a = math.radians(ang_deg)
                    cx_c = ax + rad * math.cos(rad_a)
                    cy_c = ay + rad * math.sin(rad_a)
                    if not (0.025 <= cx_c <= 0.975 and 0.025 <= cy_c <= 0.975):
                        continue
                    if _is_clear_white(cx_c, cy_c) and not any(math.hypot(cx_c - px, cy_c - py) < 0.046 for px, py in placed):
                        chosen = (cx_c, cy_c)
                        break
                if chosen:
                    break

            # 2. 若邻近全为密集线条，则放置在最近的图外白边缓冲轨道（零遮挡原图）
            if not chosen:
                margin_cands: List[Tuple[float, float, float]] = []
                for step in range(-8, 9):
                    off = step * 0.048
                    pts = [
                        (-0.036, min(0.98, max(0.02, ay + off))),
                        (1.036, min(0.98, max(0.02, ay + off))),
                        (min(0.98, max(0.02, ax + off)), -0.032),
                        (min(0.98, max(0.02, ax + off)), 1.032),
                    ]
                    for mx, my in pts:
                        margin_cands.append((math.hypot(mx - ax, my - ay), mx, my))
                margin_cands.sort(key=lambda t: t[0])
                for _, mx, my in margin_cands:
                    if not any(math.hypot(mx - px, my - py) < 0.046 for px, py in placed):
                        chosen = (mx, my)
                        break

        if not chosen:
            bx = min(0.94, max(0.06, ax + 0.035))
            by = min(0.93, max(0.07, ay - 0.03))
            for _ in range(18):
                if not any(math.hypot(bx - px, by - py) < 0.044 for px, py in placed):
                    break
                by += 0.046
                if by > 0.93:
                    by = max(0.07, ay - 0.06)
                    bx = min(0.94, bx + 0.05)
            chosen = (bx, by)

        placed.append(chosen)
        feat.bubble_x = round(chosen[0], 4)
        feat.bubble_y = round(chosen[1], 4)
        feat.process_x = round(min(0.90, max(0.10, ax + 0.05)), 4)
        feat.process_y = round(min(0.93, max(0.07, ay + 0.028)), 4)
        feat.bubble_no = idx + 1


def _extract_technical_requirements(
    blocks: List[Dict[str, Any]],
    item: DrawingItem,
    config: AppConfig | None = None,
) -> None:
    """通道二：从技术要求(NOTES)、标题栏与表面标志块中提取图纸附带要求并转化为中文生产标注。"""
    full_text = "\n".join(b["text"] for b in blocks)
    upper_text = full_text.upper()
    pr = config.process_rules if config else None

    # 1. 零件类别 & 克兰客户规范判定
    if "MATING" in upper_text or "SEAT" in upper_text or "配合环" in full_text:
        item.part_category = "配合环(MATING RING)"
    elif "SEAL RING" in upper_text or "INSERT" in upper_text or "PRIMARY RING" in upper_text or "动环" in full_text or "静环" in full_text:
        item.part_category = "动静环(SEAL RING)"
    elif "BEARING" in upper_text or "LAAKERI" in upper_text or "轴承" in full_text:
        item.part_category = "滑动轴承"

    is_crane = any(
        k in upper_text
        for k in (
            "JOHN CRANE", "JOHNCRANE", "OHNCRANE", "IS-107", "IS-172",
            "DX001-", "US17EN", "TS.G001", "TS G001", "TSG001", "/635/088",
        )
    ) or (item.customer_unit.upper() in ("A01", "DX001-US-1"))
    item.is_crane_customer = bool(is_crane)
    if is_crane and not item.customer_unit and any(k in upper_text for k in ("JOHNCRANE", "JOHN CRANE", "SLOUGH", "TS.G001", "TSG001", "/635/088")):
        item.customer_unit = "A01"

    reqs: List[DrawingNoteRequirement] = []
    seen_cats = set()

    def _find_pos(keywords: tuple[str, ...], default_x: float, default_y: float) -> Tuple[float, float]:
        for b in blocks:
            bt = b["text"].upper()
            if any(k in bt for k in keywords):
                return (min(0.88, max(0.12, float(b["cx"]))), min(0.90, max(0.08, float(b["cy"]))))
        return (default_x, default_y)

    # 要求1：IS-107 / TS.G001 / 抛光与光带标准
    if any(k in upper_text for k in ("IS-107", "TS.G001", "TS G001", "TSG001", "LAP TO", "LAPTO", "POLISH", "LAPPED", "光带", "抛光")):
        if "3条光带" in full_text:
            spec = "0.076 / 3条光带"
        elif "2条光带" in full_text:
            spec = "0.076 / 2条光带"
        elif "配合环" in item.part_category:
            spec = pr.is107_mating_ring_spec if pr else "0.076 / 3条光带"
        else:
            spec = pr.is107_seal_ring_spec if pr else "0.076 / 2条光带"

        if "双面" in full_text and "抛光" in full_text:
            item.polish_level = "双面抛光(IS-107)"
        elif "3条" in spec:
            item.polish_level = "单面抛光(3条光带)"
        else:
            item.polish_level = "单面抛光(2条光带)"

        rx, ry = _find_pos(("IS-107", "TS.G001", "TSG001", "LAP TO", "LAPTO", "LAPPED", "光带", "抛光"), 0.44, 0.28)
        std_code = "TS.G001" if ("TS.G001" in upper_text or "TSG001" in upper_text or "TS G001" in upper_text) else "IS-107"
        ann_light = f"3条光带内 ≤0.076（按{std_code}）" if "3条" in spec else f"抛光按{std_code}: {spec}"
        reqs.append(
            DrawingNoteRequirement(
                id=uuid.uuid4().hex[:8],
                category="抛光光带",
                source_text=f"LAP TO {std_code}" if std_code == "TS.G001" else "PER IS-107 / POLISHED LAPPED",
                annotation_text=ann_light,
                enabled=True,
                x=rx,
                y=min(0.88, ry + 0.03),
            )
        )
        seen_cats.add("抛光光带")

    # 要求1B：MATT LAP TO TS G001 哑光表面要求
    if "MATT" in upper_text or "哑光" in full_text:
        rx, ry = _find_pos(("MATT", "哑光"), 0.66, 0.27)
        reqs.append(
            DrawingNoteRequirement(
                id=uuid.uuid4().hex[:8],
                category="哑光表面",
                source_text="MATT LAP TO TS G001",
                annotation_text="0.178-0.33 哑光（非工作端面喷砂/哑光）",
                enabled=True,
                x=rx,
                y=min(0.88, ry + 0.03),
            )
        )

    # 要求2：打字 / 墨水标记 / 生产批号
    if any(k in upper_text for k in ("MARKING", "MARK COMPONENT", "USING INK", "INK", "打字", "墨水", "批号")):
        item.has_marking = True
        rx, ry = _find_pos(("MARK COMPONENT", "MARKING", "INK", "打字", "批号"), 0.50, 0.04)
        dno_hint = item.drawing_no or "图号"
        if "外圆打字" in full_text:
            ann = f"外圆打字\"{dno_hint}\" 生产批号"
        elif "内圆打字" in full_text:
            ann = f"内圆打字\"{dno_hint}\" 生产批号"
        elif "墨水" in full_text or "INK" in upper_text:
            ann = "用墨水外圆标记 9225 生产批号"
        else:
            ann = f"外圆打字\"{dno_hint}\" 生产批号"
        reqs.append(
            DrawingNoteRequirement(
                id=uuid.uuid4().hex[:8],
                category="打字标记",
                source_text="MARK COMPONENT CODE USING INK" if "INK" in upper_text else "P/N MARKING / 打字",
                annotation_text=ann,
                enabled=True,
                x=0.50,
                y=0.05 if "INK" in upper_text else (0.12 if ry > 0.25 else ry),
            )
        )
        seen_cats.add("打字标记")

    # 要求3：未注倒角 / 锐角倒钝 / 最大最小倒角 / 去毛刺 / 防崩边
    if any(k in upper_text for k in ("UNSPECIFIED CORNERS", "BROKEN EDGE", "BROKENEDGE", "BREAK", "CHIPPED", "去毛刺", "未注倒角", "倒钝")):
        src_bits = []
        if "BROKEN" in upper_text:
            src_bits.append("0.25 MAX. x 45° PERMITTED BROKEN EDGE ALL OVER")
        if "UNSPECIFIED" in upper_text or "未注倒角" in full_text:
            src_bits.append("Unspecified Corners / 未注倒角")
        if "CHIPPED" in upper_text or "崩边" in full_text:
            src_bits.append("Ensure edges not chipped")

        if "BROKEN" in upper_text and "0.25" in upper_text:
            ann_cham = "1. 锐角倒钝最大C0.25（未注倒角车C0.6）"
        else:
            ann_cham = "未注倒角C0.2（去毛刺即可，边缘无崩边）"
        reqs.append(
            DrawingNoteRequirement(
                id=uuid.uuid4().hex[:8],
                category="未注倒角",
                source_text=" | ".join(src_bits) or "未注倒角要求",
                annotation_text=ann_cham,
                enabled=True,
                x=0.22,
                y=0.78,
            )
        )

    # 要求3B：未注公差 LIMITS NOT STATED
    if "LIMITS NOT STATED" in upper_text or "LIMITSNOTSTATED" in upper_text or "STATED ±" in upper_text:
        m_lim = re.search(r"STATED\s*[±+]\s*[O0]?\.(\d+)", upper_text)
        lim_s = f"0.{m_lim.group(1)}" if m_lim else "0.15"
        reqs.append(
            DrawingNoteRequirement(
                id=uuid.uuid4().hex[:8],
                category="未注公差",
                source_text=f"LIMITS NOT STATED ±{lim_s}",
                annotation_text=f"2. 未注公差±{lim_s}",
                enabled=True,
                x=0.22,
                y=0.82,
            )
        )

    # 要求4：未注表面粗糙度 / 烧结态 / 出模状态
    if any(k in upper_text for k in ("UNLESS STATED", "AS SINTERED", "SURFACE FINISH", "MICROMETRES", "未注表面", "粗糙度", "AS MOULDED")):
        m_ra = re.search(r"(\d+(?:\.\d+)?)\s*(?:UM|ΜM)?\s*RA\s*UNLESS|UNLESS\s*STATED\D*(\d+(?:\.\d+)?)", upper_text)
        ra_s = (m_ra.group(1) or m_ra.group(2)) if m_ra else ("6.3" if "6.3" in full_text else "3.2")
        if "MICROMETRES" in upper_text:
            ann = f"其余表面粗糙度 Ra{ra_s}（表面粗糙度单位 μm）"
        else:
            ann = f"未注加工表面粗糙度Ra{ra_s}，其余非加工面烧结态"
            if "MOULDED" in upper_text or "出模" in full_text:
                ann += "（P面出模达公差可不加工）"
        reqs.append(
            DrawingNoteRequirement(
                id=uuid.uuid4().hex[:8],
                category="表面粗糙度",
                source_text=f"Surface Finish {ra_s}um Ra",
                annotation_text=ann,
                enabled=True,
                x=0.86,
                y=0.10 if "MICROMETRES" in upper_text else 0.68,
            )
        )

    # 要求5：槽/孔数量与加工注释
    if any(k in upper_text for k in ("ONE SLOT", "TWO SLOTS", "1XSLOT", "SLOTS", "EQUISPACED", "PACED")) or "槽" in full_text:
        m_sl = re.search(r"(\d+)\s*[xX×]?\s*SLOTS?|(\d+)\s*个槽", upper_text)
        cnt_s = (m_sl.group(1) or m_sl.group(2)) if m_sl else "1"
        if "EQUISPACED" in upper_text:
            ann = f"{cnt_s}处均布驱动槽（按图铣{cnt_s}-8±0.07 均布，深5±0.07）"
        elif "TWO SLOTS" in upper_text:
            ann = f"需要{cnt_s}个槽（两个槽相隔180°为可选制造方案）"
        else:
            ann = f"槽加工要求：按图铣{cnt_s}处槽"
        reqs.append(
            DrawingNoteRequirement(
                id=uuid.uuid4().hex[:8],
                category="槽孔要求",
                source_text="SLOTS EQUISPACED" if "EQUISPACED" in upper_text else "ONE SLOT REQUIRED / SLOT",
                annotation_text=ann,
                enabled=True,
                x=0.22,
                y=0.73 if "EQUISPACED" in upper_text else 0.24,
            )
        )

    # 要求6：吸塑包装 / 发货批次要求
    if any(k in full_text for k in ("吸塑", "包装")) or "CHINA" in upper_text:
        item.has_special_pack = True
        reqs.append(
            DrawingNoteRequirement(
                id=uuid.uuid4().hex[:8],
                category="包装交付",
                source_text="吸塑/包装要求",
                annotation_text="用吸塑机包装并附批次号、版本号",
                enabled=True,
                x=0.50,
                y=0.03,
            )
        )

    item.requirements = reqs

    # 流程②不再删除/遮蔽原图客户信息，完整保留原图纸内容
    item.redactions = []
    item.customer_info_removed = False


def detect_customer_redaction_boxes(blocks: List[Dict[str, Any]], item: DrawingItem) -> List[RedactionMask]:
    """根据 OCR 文本块坐标自动定位客户 Logo、公司名称、版权声明与原图号栏以便删除客户信息。"""
    masks: List[RedactionMask] = []
    full_up = "\n".join(b["text"] for b in blocks).upper()
    is_uk_crane = any(k in full_up for k in ("JOHN CRANE UK", "JOHNCRANEUK", "BUCKINGHAM", "SLOUGH"))

    if is_uk_crane:
        # 约翰克兰 UK 英国老图纸：左下角公司地址/Logo + 底部版权栏 + 顶部 ARR'GT/MODIFICATIONS 栏
        masks.append(RedactionMask(id=uuid.uuid4().hex[:8], x=0.01, y=0.895, w=0.31, h=0.085))
        masks.append(RedactionMask(id=uuid.uuid4().hex[:8], x=0.32, y=0.895, w=0.41, h=0.085))
        if any(k in full_up for k in ("ARR'GT", "S/69320", "MODIFICATIONS")):
            masks.append(RedactionMask(id=uuid.uuid4().hex[:8], x=0.01, y=0.02, w=0.92, h=0.075))
            masks.append(RedactionMask(id=uuid.uuid4().hex[:8], x=0.01, y=0.095, w=0.25, h=0.055))
        return masks

    keywords = (
        "JOHN CRANE", "JOHNCRANE", "OHNCRANE", "PROPRIETARY", "INTELLECTUAL",
        "REPRODUCTION", "SULZER", "COPYRIGHT", "ISCONFIDENTIAL", "CLIENT",
        "客户名称", "单位名称",
    )
    for b in blocks:
        bt = b["text"].upper()
        if any(k in bt for k in keywords):
            cx = float(b["cx"])
            cy = float(b["cy"])
            w = 0.24 if "CRANE" in bt or "SULZER" in bt else 0.38
            h = 0.065
            x0 = max(0.01, min(0.95 - w, cx - w * 0.5))
            y0 = max(0.01, min(0.95 - h, cy - h * 0.5))
            masks.append(RedactionMask(id=uuid.uuid4().hex[:8], x=round(x0, 4), y=round(y0, 4), w=w, h=h))
    if not masks and item.is_crane_customer:
        masks = [
            RedactionMask(id=uuid.uuid4().hex[:8], x=0.68, y=0.88, w=0.14, h=0.08),
            RedactionMask(id=uuid.uuid4().hex[:8], x=0.28, y=0.90, w=0.40, h=0.06),
        ]
    # 去重相近框
    uniq: List[RedactionMask] = []
    for m in masks:
        if not any(abs(m.x - u.x) < 0.08 and abs(m.y - u.y) < 0.04 for u in uniq):
            uniq.append(m)
    return uniq[:6]


def _cluster_ocr_rows(items: List[Dict[str, Any]], y_tol: float = 0.018) -> List[List[Dict[str, Any]]]:
    """按归一化 Y 坐标把 OCR 块聚合成从上到下的行。"""
    rows: List[List[Dict[str, Any]]] = []
    for it in sorted(items, key=lambda b: b["cy"]):
        if not rows or abs(it["cy"] - rows[-1][0]["cy"]) > y_tol:
            rows.append([it])
        else:
            rows[-1].append(it)
    for row in rows:
        row.sort(key=lambda b: b["cx"])
    return rows


def _parse_series_table(
    blocks: List[Dict[str, Any]],
    img: Optional[Image.Image],
    item: DrawingItem,
) -> Tuple[Optional[Dict[str, Any]], Optional[Tuple[float, float, float, float]]]:
    """识别系列族表图纸（如 SIZE CODE / SEAT SIZE / A / B / C）并按型号匹配外径/内径/总高。"""
    if img is None:
        return None, None

    size_blks = [b for b in blocks if b["text"].strip().upper() in ("SIZE", "CODE") and b["cx"] > 0.65 and 0.15 <= b["cy"] <= 0.45]
    abc_blks = [b for b in blocks if b["text"].strip().upper() in ("A", "B", "C") and b["cx"] > 0.78 and 0.15 <= b["cy"] <= 0.45]
    if len(size_blks) < 2 or len(abc_blks) < 2:
        return None, None

    hdr_blks = size_blks + abc_blks
    tx0 = max(0.0, min(b["cx"] for b in hdr_blks) - 0.045)
    ty0 = max(0.0, min(b["cy"] for b in hdr_blks) - 0.03)
    tx1 = min(0.992, max(b["cx"] for b in hdr_blks) + 0.032)

    # 寻找族表最末一行数字底边
    num_y = [
        b["cy"] for b in blocks
        if b["cx"] >= tx0 - 0.01 and ty0 < b["cy"] <= 0.85 and re.match(r"^\d+(?:\.\d+)?$", b["text"].strip())
    ]
    ty1 = min(0.86, (max(num_y) + 0.03) if num_y else 0.74)
    if ty1 <= ty0 + 0.08:
        return None, None

    w, h = img.size
    px0, py0, px1, py1 = int(w * tx0), int(h * ty0), int(w * tx1), int(h * ty1)
    crop = img.crop((px0, py0, px1, py1))
    cw, ch = max(1, crop.width), max(1, crop.height)
    eng = get_ocr_engine()
    res, _ = eng(np.array(crop)[:, :, ::-1])
    if not res:
        return None, None

    crop_blks: List[Dict[str, Any]] = []
    for entry in res:
        box, txt, sc = entry[0], str(entry[1]).strip(), float(entry[2])
        if not txt:
            continue
        xs = [pt[0] for pt in box]
        ys = [pt[1] for pt in box]
        crop_blks.append({
            "text": txt,
            "cx": (min(xs) + max(xs)) / (2.0 * cw),
            "cy": (min(ys) + max(ys)) / (2.0 * ch),
            "score": sc,
        })

    rows = _cluster_ocr_rows(crop_blks, y_tol=0.018)
    # 优先用全图已检出的表头 X 坐标作为基准，再用裁剪识别结果校准
    col_x: Dict[str, float] = {}
    span_x = max(0.05, tx1 - tx0)
    for hb in abc_blks:
        col_x[hb["text"].strip().upper()] = (hb["cx"] - tx0) / span_x
    for sb in size_blks:
        if sb["text"].strip().upper() == "CODE":
            col_x["CODE"] = (sb["cx"] - tx0) / span_x
    for row in rows[:3]:
        for b in row:
            tu = b["text"].upper()
            if tu in ("CODE", "SIZE") and b["cx"] < 0.25:
                col_x["CODE"] = b["cx"]
            elif tu == "SEAT":
                col_x["SEAT"] = b["cx"]
            elif tu in ("A", "B", "C") and b["cx"] > 0.42:
                col_x[tu] = b["cx"]
    if not {"A", "B", "C"}.issubset(col_x.keys()):
        return None, None
    col_x.setdefault("CODE", 0.18)
    col_x.setdefault("SEAT", 0.34)

    parsed_rows: List[Dict[str, Any]] = []
    for row in rows:
        if any(any(k in b["text"].upper() for k in ("SIZE", "SEAT", "CODE", "A", "B", "C")) for b in row):
            continue
        cols_txt: Dict[str, str] = {"CODE": "", "SEAT": "", "A": "", "B": "", "C": ""}
        for b in row:
            t_clean = re.sub(r"[^0-9.]", "", b["text"].replace("O", "0").replace("o", "0"))
            if not t_clean:
                continue
            nearest = min(col_x.keys(), key=lambda k: abs(b["cx"] - col_x[k]))
            cols_txt[nearest] = (cols_txt[nearest] + t_clean)
        try:
            a_val = float(cols_txt["A"])
            b_val = float(cols_txt["B"])
            c_val = float(cols_txt["C"])
        except ValueError:
            continue
        code_raw = cols_txt["CODE"].split(".")[0]
        seat_raw = cols_txt["SEAT"].split(".")[0]
        row_cy = sum(b["cy"] for b in row) / len(row)
        full_y = ty0 + row_cy * (ty1 - ty0)
        parsed_rows.append({
            "code": code_raw,
            "seat": seat_raw,
            "A": a_val,
            "B": b_val,
            "C": c_val,
            "y": full_y,
        })

    if not parsed_rows:
        return None, None

    # 若大多数行满足 code == f"{int(seat)*10:04d}"，自动修复 OCR 倒置（如 0060 + SEAT=90 -> 0900）
    match_ratio = sum(
        1 for r in parsed_rows
        if r["code"].isdigit() and r["seat"].isdigit() and int(r["code"]) == int(r["seat"]) * 10
    )
    if match_ratio >= max(2, len(parsed_rows) // 2):
        for r in parsed_rows:
            if r["seat"].isdigit():
                expected = f"{int(r['seat']) * 10:04d}"
                if r["code"] != expected:
                    r["code"] = expected

    # 根据图号/文件名中的 4 位 SIZE CODE 匹配对应规格行
    target_code = ""
    m_code = re.search(r"\b(\d{4})\b", f"{item.drawing_no} {item.file_name}")
    if m_code:
        target_code = m_code.group(1)

    matched = None
    for r in parsed_rows:
        if target_code and (r["code"] == target_code or r["code"].lstrip("0") == target_code.lstrip("0")):
            matched = r
            break
    if not matched and target_code:
        # 按数字接近匹配（兼容单行漏读）
        for r in parsed_rows:
            if r["seat"].isdigit() and f"{int(r['seat']) * 10:04d}" == target_code:
                matched = r
                break

    table_rect = (tx0, ty0, tx1, ty1)
    if matched:
        my0 = max(ty0, matched["y"] - 0.011)
        my1 = min(ty1, matched["y"] + 0.011)
        item.series_code = matched["code"]
        item.od = matched["A"]
        item.id_val = matched["B"]
        item.height = matched["C"]
        item.series_table_bbox = [round(tx0, 4), round(ty0, 4), round(tx1, 4), round(ty1, 4), round(my0, 4), round(my1, 4)]
        return matched, table_rect
    item.series_table_bbox = [round(tx0, 4), round(ty0, 4), round(tx1, 4), round(ty1, 4), 0.0, 0.0]
    return None, table_rect


def _rotate_crop_point_to_full(
    rx: float,
    ry: float,
    rw: int,
    rh: int,
    cw: int,
    ch: int,
    angle_deg: float,
    crop_norm_box: Tuple[float, float, float, float],
) -> Tuple[float, float]:
    """将 crop.rotate(angle_deg, expand=True) 旋转后坐标精确反算回整图归一化坐标。"""
    a = math.radians(angle_deg)
    u = rx - rw * 0.5
    v = ry - rh * 0.5
    dx = u * math.cos(a) - v * math.sin(a)
    dy = u * math.sin(a) + v * math.cos(a)
    ox = (cw * 0.5 + dx) / max(cw, 1)
    oy = (ch * 0.5 + dy) / max(ch, 1)
    x0, y0, x1, y1 = crop_norm_box
    return (x0 + ox * (x1 - x0), y0 + oy * (y1 - y0))


def _scan_angled_slot_region(
    blocks: List[Dict[str, Any]],
    img: Optional[Image.Image],
) -> Dict[str, Any]:
    """针对斜向摆放的均布槽标注区执行局部多角度（+30°/-60°）OCR 识别。"""
    if img is None:
        return {}
    paced = [b for b in blocks if any(k in b["text"].upper() for k in ("EQUISPACED", "PACED"))]
    if not paced:
        return {}

    pb = paced[0]
    box = (
        max(0.0, pb["cx"] - 0.25),
        max(0.0, pb["cy"] - 0.305),
        min(0.45, pb["cx"] + 0.112),
        min(0.885, pb["cy"] + 0.075),
    )
    w, h = img.size
    px0, py0, px1, py1 = int(w * box[0]), int(h * box[1]), int(w * box[2]), int(h * box[3])
    crop = img.crop((px0, py0, px1, py1))
    sc_sl = min(1.0, 1200.0 / max(crop.size))
    if sc_sl < 1.0:
        crop = crop.resize((max(1, int(crop.width * sc_sl)), max(1, int(crop.height * sc_sl))), Image.Resampling.LANCZOS)
    cw, ch = crop.size
    if cw < 30 or ch < 30:
        return {}

    eng = get_ocr_engine()
    found: Dict[str, Any] = {}
    for ang in (30.0, -60.0):
        rot = crop.rotate(ang, expand=True, fillcolor=(255, 255, 255))
        rw, rh = rot.size
        res, _ = eng(np.array(rot)[:, :, ::-1])
        if not res:
            continue
        for entry in res:
            pts, txt, sc = entry[0], str(entry[1]).strip(), float(entry[2])
            if sc < 0.70 or not txt:
                continue
            rx = (min(p[0] for p in pts) + max(p[0] for p in pts)) * 0.5
            ry = (min(p[1] for p in pts) + max(p[1] for p in pts)) * 0.5
            fx, fy = _rotate_crop_point_to_full(rx, ry, rw, rh, cw, ch, ang, box)
            tu = txt.upper()
            if "SLOT" in tu and re.search(r"(\d+)\s*SLOTS?", tu):
                m = re.search(r"(\d+)\s*SLOTS?", tu)
                found["slot_count"] = int(m.group(1))
                found["equispaced_xy"] = (fx, fy)
            elif ang == 30.0 and re.match(r"^\d+(?:\.\d+)?$", txt):
                v = float(txt)
                if 1.0 <= v <= 50.0 and "slot_width" not in found:
                    found["slot_width"] = v
                    found["slot_width_xy"] = (fx, fy)
                elif v < 1.0 and "slot_pos_tol" not in found:
                    found["slot_pos_tol"] = v
            elif ang == -60.0 and re.match(r"^\d+(?:\.\d+)?$", txt):
                v = float(txt)
                if 1.0 <= v <= 30.0:
                    if "slot_width" not in found and v >= 6.0 and any(k in [e[1].upper() for e in res] for k in ("SLOTS", "EQUISPACED")):
                        # -60° 上同时读出了 5 和 8：较大者且接近槽特征为 8，较小者为槽深 5
                        pass
                    if "slot_depth" not in found and abs(v - found.get("slot_width", -1.0)) > 0.1:
                        found["slot_depth"] = v
                        found["slot_depth_xy"] = (fx, fy)
                    elif "slot_width" not in found and abs(v - found.get("slot_depth", -1.0)) > 0.1:
                        found["slot_width"] = v
                        found["slot_width_xy"] = (fx, fy)
    if "slot_count" in found and "slot_width" in found:
        # 注入合成块给技术要求通道，确保要求文本使用准确槽数/槽宽/槽深
        pass
    return found


def parse_ocr_blocks_to_item(
    blocks: List[Dict[str, Any]],
    item: DrawingItem,
    config: AppConfig | None = None,
    img: Optional[Image.Image] = None,
) -> List[FeatureAnnotation]:
    """将 OCR 文本块解析为结构化尺寸特征、附带技术要求与工艺/报价字段。"""
    full_text = "\n".join(b["text"] for b in blocks)
    item.raw_ocr_text = full_text
    upper_text = full_text.upper()

    # 1. 提取材质与特殊工艺标志（图内明确材料字样优先级高于文件夹/文件名）
    file_mat = item.material
    if "SSIC+G" in upper_text:
        item.material = "SSiC+G(DX202 10%G)"
    elif "SSIC" in upper_text and "DX101A" not in upper_text:
        item.material = "SSiC(等静压)" if "等静压" in full_text else "SSiC(双向压常规)"
    elif "DX101A" in upper_text:
        item.material = "DX101A"
    elif "RBSIC" in upper_text:
        item.material = "RBSiC"

    if file_mat and file_mat != item.material:
        item.standard_notes = f"图内识别材质为 {item.material}（原文件名推断为 {file_mat}）"

    if "双面磨" in full_text:
        item.is_double_grind = True
    if "加石墨棒" in full_text or "撑石墨棒" in full_text:
        item.use_graphite_rod = True

    # 提取单位代码（如 A01, K160, DX083-03, DX001-US-1）
    m_unit = re.search(r"\b(A01|B02|B05|G01|G04|G22|G34|K08|K147|K160|Y25|DX083(?:-\d+)?|DX001-[A-Z0-9-]+|F83|F23|C33|C34)\b", upper_text)
    if m_unit and not item.customer_unit:
        item.customer_unit = m_unit.group(1)

    # 先执行系列族表与斜向槽区识别，避免族表大量数据行污染常规尺寸识别
    item.series_code = ""
    item.series_table_bbox = []
    series_info, table_rect = _parse_series_table(blocks, img, item)
    slot_info = _scan_angled_slot_region(blocks, img)
    if slot_info.get("slot_count"):
        blocks = list(blocks) + [{
            "text": f"{slot_info['slot_count']} SLOTS EQUISPACED",
            "cx": slot_info.get("equispaced_xy", (0.20, 0.78))[0],
            "cy": slot_info.get("equispaced_xy", (0.20, 0.78))[1],
            "score": 0.95,
            "rot": 30,
            "synthetic": True,
        }]

    # 先执行技术要求提取通道
    _extract_technical_requirements(blocks, item, config)

    # 2. 提取规格串（如 127*105*60 或 32.89X20.35X11.91）
    spec_dims: Optional[Tuple[float, float, float]] = None
    if series_info:
        spec_dims = (series_info["A"], series_info["B"], series_info["C"])
    else:
        m_spec = re.search(r"(\d+(?:\.\d+)?)\s*[*×xX]\s*(\d+(?:\.\d+)?)\s*[*×xX]\s*(\d+(?:\.\d+)?)", full_text)
        if m_spec:
            vals = [float(m_spec.group(1)), float(m_spec.group(2)), float(m_spec.group(3))]
            od_c, id_c, h_c = vals[0], vals[1], vals[2]
            if od_c < id_c:
                od_c, id_c = id_c, od_c
            if 1.0 <= od_c <= 2000.0 and 0.5 <= h_c <= 1000.0:
                spec_dims = (od_c, id_c, h_c)

    # 3. 逐块抽取工程标注特征
    features: List[FeatureAnnotation] = []
    diameters: List[float] = []
    # 旋转90度扫描或带大尺寸公差的候选直径（John Crane 图纸垂直直径常漏掉 Ø 符号）
    rot_tol_candidates: List[float] = []
    ref_total_heights: List[float] = []
    linear_heights: List[float] = []
    dim_tols: List[float] = []
    geom_tols: List[float] = []
    ra_vals: List[float] = []
    slot_cnt = int(slot_info.get("slot_count", 0))
    hole_cnt = 0

    def _in_table(bx: float, by: float) -> bool:
        if not table_rect:
            return False
        tx0, ty0, tx1, ty1 = table_rect
        return (tx0 - 0.015) <= bx <= (tx1 + 0.015) and (ty0 - 0.015) <= by <= (ty1 + 0.015)

    has_top_header_bar = any(k in upper_text for k in ("ARR'GT", "MODIFICATIONS", "COMPONENT CODE"))
    used_indices = set()

    # 若为系列族表图纸（如 S/69320 -> 0900），把主剖面上的 ØA / ØB / C 绑定为对应实值
    if series_info:
        a_x, a_y = 0.412, 0.460
        b_x, b_y = 0.462, 0.460
        c_x, c_y = 0.578, 0.155
        for idx_b, b in enumerate(blocks):
            bx, by, bt = float(b["cx"]), float(b["cy"]), b["text"].strip()
            if bt == "AFTERLAPPING" or "AFTER LAPPING" in bt.upper():
                c_x, c_y = min(0.62, bx - 0.04), by
            if 0.38 <= by <= 0.52 and 0.39 <= bx <= 0.48 and (bt in ("+0.", "-0", "05", "B", "女") or bt.startswith("+0") or bt.startswith("-0")):
                used_indices.add(idx_b)
            if 0.12 <= by <= 0.18 and 0.54 <= bx <= 0.67 and ("+0.1" in bt or "±0.1" in bt or "LAPPING" in bt.upper()):
                used_indices.add(idx_b)

        features.extend([
            FeatureAnnotation(
                id=uuid.uuid4().hex[:8],
                raw_text=f"ØA +0/-0.2 (表{series_info['code']} A={series_info['A']:g})",
                feature_type="外径",
                nominal=series_info["A"],
                tol_upper=0.0,
                tol_lower=-0.2,
                need_grind=True,
                datum="B",
                anchor_x=a_x,
                anchor_y=a_y,
            ),
            FeatureAnnotation(
                id=uuid.uuid4().hex[:8],
                raw_text=f"ØB +0.05/-0 (表{series_info['code']} B={series_info['B']:g})",
                feature_type="内径",
                nominal=series_info["B"],
                tol_upper=0.05,
                tol_lower=0.0,
                need_grind=True,
                datum="B",
                anchor_x=b_x,
                anchor_y=b_y,
            ),
            FeatureAnnotation(
                id=uuid.uuid4().hex[:8],
                raw_text=f"C ±0.1 AFTER LAPPING (表{series_info['code']} C={series_info['C']:g})",
                feature_type="总高",
                nominal=series_info["C"],
                tol_upper=0.1,
                tol_lower=-0.1,
                need_grind=True,
                anchor_x=c_x,
                anchor_y=c_y,
            ),
        ])
        diameters.extend([series_info["A"], series_info["B"]])
        ref_total_heights.append(series_info["C"])
        dim_tols.extend([0.2, 0.05, 0.1])

    # 预先识别合并复合特征：9(+0.3/-0) 台阶深度、6×15°斜度、GRIND 0.8 粗糙度、LAP TO TS.G001、MATT LAP
    has_full_rad = any("FULL RAD" in b["text"].upper() for b in blocks)
    has_grind = any(b["text"].strip().upper() == "GRIND" for b in blocks)

    for idx_b, blk in enumerate(blocks):
        if idx_b in used_indices or blk.get("synthetic"):
            continue
        txt = blk["text"].strip()
        if len(txt) < 1 or len(txt) > 48:
            continue
        cx, cy = float(blk["cx"]), float(blk["cy"])
        if _in_table(cx, cy):
            continue
        if has_top_header_bar and cy < 0.138 and cx < 0.90:
            continue
        if txt.startswith("(车") or txt.startswith("（车") or txt.startswith("(铣"):
            continue
        if any(w in txt.upper() for w in ("COPYRIGHT", "JOHN CRANE", "JOHNCRANE", "DRAWING", "PROJECTION", "SHT.", "REV", "MODIFICATION", "公司", "审核", "批准", "GENERAL", "TOLERANCES", "SURFACE", "UNLESS", "LIMITS", "BROKEN", "DIMENSION", "SECTION", "SLOUGH", "BUCKINGHAM", "ENGLAND", "ISCONFIDENTIAL", "BEARING", "SEAT FOR", "SCALE")):
            continue
        # 过滤底部标题栏与左下角通用公差表区（通常位于 y > 0.80）
        if cy > 0.82 and (cx < 0.35 or txt in ("100", "300", "500", "0") or cy > 0.88):
            continue
        if txt in ("100", "300", "500") and cx < 0.25 and cy > 0.72:
            continue

        # 特殊表面要求块：LAP TO TS.G001 与 MATT LAP TO TS G001
        tu = txt.upper()
        if "LAP" in tu and ("G001" in tu or "GO01" in tu or "TS" in tu):
            features.append(
                FeatureAnnotation(
                    id=uuid.uuid4().hex[:8],
                    raw_text="LAP TO TS.G001",
                    feature_type="光带",
                    nominal=0.076,
                    need_grind=False,
                    anchor_x=cx,
                    anchor_y=cy,
                )
            )
            used_indices.add(idx_b)
            continue
        if "MATT LAP" in tu:
            # 吸收下面跟随的 TO TS G001
            for j, nb in enumerate(blocks):
                if j != idx_b and "G001" in nb["text"].upper() and abs(nb["cx"] - cx) < 0.05 and abs(nb["cy"] - cy) < 0.04:
                    used_indices.add(j)
            features.append(
                FeatureAnnotation(
                    id=uuid.uuid4().hex[:8],
                    raw_text="MATT LAP TO TS G001",
                    feature_type="粗糙度",
                    nominal=0.25,
                    need_grind=False,
                    anchor_x=cx,
                    anchor_y=cy,
                )
            )
            used_indices.add(idx_b)
            continue

        # 合并 9 + (+0.3/-0) 台阶深度
        if series_info and txt == "9" and 0.30 <= cy <= 0.48:
            has_p03 = False
            for j, nb in enumerate(blocks):
                if j != idx_b and abs(nb["cx"] - cx) < 0.05 and abs(nb["cy"] - cy) < 0.04 and any(k in nb["text"] for k in ("+0.3", "-0", "O-")):
                    used_indices.add(j)
                    has_p03 = True
            tol_up = 0.3 if has_p03 else 0.0
            features.append(
                FeatureAnnotation(
                    id=uuid.uuid4().hex[:8],
                    raw_text="9 +0.3/-0" if has_p03 else "9",
                    feature_type="台阶深度",
                    nominal=9.0,
                    tol_upper=tol_up,
                    tol_lower=0.0,
                    need_grind=False,
                    anchor_x=cx,
                    anchor_y=cy,
                )
            )
            used_indices.add(idx_b)
            continue

        # 合并 6 + FULL RAD. + 15° 磨削斜面
        if series_info and txt == "6" and has_full_rad and 0.45 <= cy <= 0.56 and cx >= 0.55:
            features.append(
                FeatureAnnotation(
                    id=uuid.uuid4().hex[:8],
                    raw_text="6 × 15° (GRIND)",
                    feature_type="斜度",
                    nominal=6.0,
                    angle_deg=15.0,
                    need_grind=True,
                    anchor_x=cx,
                    anchor_y=cy,
                )
            )
            used_indices.add(idx_b)
            continue

        # 合并 R1 + MAX. 与 单独 MAX. / FULL RAD. / GO01 噪声过滤
        if tu in ("MAX.", "MAX", "FULL RAD.", "LAP", "TO", "AFTERLAPPING") or "TSG001" in tu or "GO01" in tu:
            continue
        if tu in ("R1 MAX.", "RL MAX.") or (txt == "R1" and any(nb["text"].upper() in ("MAX.", "MAX") and abs(nb["cx"] - cx) < 0.04 and abs(nb["cy"] - cy) < 0.04 for nb in blocks)):
            if not any(f.feature_type == "圆角" and abs(f.anchor_x - cx) < 0.06 and abs(f.anchor_y - cy) < 0.06 for f in features):
                features.append(
                    FeatureAnnotation(
                        id=uuid.uuid4().hex[:8],
                        raw_text="R1 MAX.",
                        feature_type="圆角",
                        nominal=1.0,
                        need_grind=False,
                        anchor_x=cx,
                        anchor_y=cy,
                    )
                )
            continue

        # 跳过族表老图左视图斜向识别碎片（已由 _scan_angled_slot_region 精准提取）
        if slot_info and cx < 0.35 and cy > 0.62 and (tu in ("PACED", "SLOTS", "EQUISPACED") or txt in ("0.2", "8", "5")):
            continue
        if series_info and txt in ("2", "5") and 0.38 <= cx <= 0.48 and 0.38 <= cy <= 0.45:
            continue
        if series_info and txt == "1009":
            continue

        tol_u, tol_l = _parse_tolerance_pair(txt)

        # 直径特征（兼容中文 OCR 将 φ 误识为 中/申）
        m_dia = re.search(r"^[φΦØø中申]?\s*[φΦØø中申]\s*\)?\s*(\d+(?:\.\d+)?)", txt)
        if not m_dia:
            m_dia = re.search(r"[φΦØø]\s*(\d+(?:\.\d+)?)", txt)
        if m_dia:
            val = float(m_dia.group(1))
            if 1.5 <= val <= 1500.0:
                diameters.append(val)
                span = max(abs(tol_u), abs(tol_l))
                if 0 < span <= 1.0:
                    dim_tols.append(span)
                features.append(
                    FeatureAnnotation(
                        id=uuid.uuid4().hex[:8],
                        raw_text=txt.replace("中", "φ", 1) if txt.startswith("中") else txt,
                        feature_type="外径",
                        nominal=val,
                        tol_upper=tol_u,
                        tol_lower=tol_l,
                        need_grind=(span <= 0.1 or span == 0),
                        anchor_x=cx,
                        anchor_y=cy,
                    )
                )
            continue

        # 参考总高括号尺寸，如 (14.27) 或 (19.8)
        m_paren = re.match(r"^\((\d+(?:\.\d+)?)\)$", txt)
        if m_paren:
            val = float(m_paren.group(1))
            if 2.0 <= val <= 400.0:
                ref_total_heights.append(val)
                features.append(
                    FeatureAnnotation(
                        id=uuid.uuid4().hex[:8],
                        raw_text=txt,
                        feature_type="总高",
                        nominal=val,
                        need_grind=True,
                        anchor_x=cx,
                        anchor_y=cy,
                    )
                )
            continue

        # 倒角特征（带公差的台阶倒角默认视为需磨台阶倒角）
        m_ch = re.search(r"(?:^|\s)[Cc](\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)(?:±\d+(?:\.\d+)?)?\s*[xX*×]\s*45°", txt)
        if m_ch:
            val = float(m_ch.group(1) or m_ch.group(2))
            has_tol = ("±" in txt) or ("+/-" in txt)
            if 0.05 <= val <= 20.0:
                features.append(
                    FeatureAnnotation(
                        id=uuid.uuid4().hex[:8],
                        raw_text=txt,
                        feature_type="倒角",
                        nominal=val,
                        tol_upper=tol_u,
                        tol_lower=tol_l,
                        need_grind=has_tol,
                        anchor_x=cx,
                        anchor_y=cy,
                    )
                )
            continue

        # 斜度角度特征，如 (30°) 或 15°±2°
        m_ang = re.search(r"^\(?(\d+(?:\.\d+)?)°(?:±\d+°)?\)?$", txt)
        if m_ang:
            deg = float(m_ang.group(1))
            if 1.0 <= deg <= 75.0:
                features.append(
                    FeatureAnnotation(
                        id=uuid.uuid4().hex[:8],
                        raw_text=txt,
                        feature_type="斜度",
                        nominal=1.5 if deg >= 15 else 2.0,
                        angle_deg=deg,
                        need_grind=False,
                        anchor_x=cx,
                        anchor_y=cy,
                    )
                )
            continue

        # 圆角 R
        m_r = re.match(r"^[Rr]\s*(\d+(?:\.\d+)?)$", txt)
        if m_r:
            val = float(m_r.group(1))
            features.append(
                FeatureAnnotation(
                    id=uuid.uuid4().hex[:8],
                    raw_text=txt,
                    feature_type="圆角",
                    nominal=val,
                    need_grind=False,
                    anchor_x=cx,
                    anchor_y=cy,
                )
            )
            continue

        # 粗糙度 Ra
        if txt in ("0.1", "0.2", "0.4", "0.8", "1.6", "3.2", "6.3", "12.5") or "RA" in tu:
            m_num = re.search(r"(\d+(?:\.\d+)?)", txt)
            if m_num:
                ra = float(m_num.group(1))
                if ra in (0.05, 0.1, 0.2, 0.4, 0.8, 1.6, 3.2, 6.3, 12.5):
                    ra_vals.append(ra)
                    is_grind_ra = has_grind and any(
                        nb["text"].upper() == "GRIND" and abs(nb["cx"] - cx) < 0.06 and abs(nb["cy"] - cy) < 0.04
                        for nb in blocks
                    )
                    features.append(
                        FeatureAnnotation(
                            id=uuid.uuid4().hex[:8],
                            raw_text=f"GRIND {txt}" if is_grind_ra else txt,
                            feature_type="粗糙度",
                            nominal=ra,
                            need_grind=is_grind_ra,
                            anchor_x=cx,
                            anchor_y=cy,
                        )
                    )
                continue

        # 形位公差（0.002~0.20 常伴随 ↗/⊥/◎/○ 与基准字母；兼容 OCR 将 ◎0.013 识为 00.013、⊥0.025 识为 0.025）
        if any(sym in txt for sym in ("↗", "⊥", "◎", "○", "//", "∥")) or re.match(r"^0?0\.0\d{1,3}\s*[A-Z]?$", txt):
            m_g = re.search(r"(?:^0(?=\.))?(0\.\d+)", txt)
            if m_g:
                gv = float(m_g.group(1))
                m_dat = re.search(r"([A-Z]{1,2})\s*$", tu)
                datum = m_dat.group(1) if m_dat else ""
                # 若同水平行右侧紧邻独立基准字母 B，自动绑定（如 ◎ 0.013 + B）
                if not datum:
                    for j, nb in enumerate(blocks):
                        if j != idx_b and nb["text"].strip() in ("A", "B", "Z") and 0 < (nb["cx"] - cx) < 0.05 and abs(nb["cy"] - cy) < 0.025:
                            datum = nb["text"].strip()
                            used_indices.add(j)
                            break
                if 0.002 <= gv <= 0.5:
                    geom_tols.append(gv)
                    clean_raw = txt
                    if txt.startswith("00."):
                        clean_raw = f"◎ Ø{gv:g}" + (f" {datum}" if datum else "")
                    elif "//" not in txt and "∥" not in txt and "↗" not in txt and "◎" not in txt and cy < 0.25:
                        clean_raw = f"⊥ {gv:g}" + (f" {datum}" if datum else " B")
                        datum = datum or "B"
                    # 避免同一位置 rot=0 和 rot=90 重复添加
                    if not any(f.feature_type == "形位公差" and abs(f.nominal - gv) < 1e-5 and abs(f.anchor_x - cx) < 0.04 and abs(f.anchor_y - cy) < 0.04 for f in features):
                        features.append(
                            FeatureAnnotation(
                                id=uuid.uuid4().hex[:8],
                                raw_text=clean_raw,
                                feature_type="形位公差",
                                nominal=gv,
                                datum=datum,
                                need_grind=False,
                                anchor_x=cx,
                                anchor_y=cy,
                            )
                        )
                continue

        # 独立基准符号，如 -A-, -B-, A, B（位于主图区且非表头）
        m_datum_box = re.match(r"^-?([A-E]|X|Y|Z)-?$", txt)
        if m_datum_box and 0.15 <= cx <= 0.78 and 0.14 <= cy <= 0.80:
            dat_ch = m_datum_box.group(1)
            if not any(f.feature_type == "基准" and f.datum == dat_ch and abs(f.anchor_x - cx) < 0.08 for f in features):
                features.append(
                    FeatureAnnotation(
                        id=uuid.uuid4().hex[:8],
                        raw_text=txt,
                        feature_type="基准",
                        nominal=0.0,
                        datum=dat_ch,
                        need_grind=False,
                        anchor_x=cx,
                        anchor_y=cy,
                    )
                )
            continue

        # 槽/孔数量统计
        if "SLOT" in tu or "槽" in txt:
            m_cnt = re.search(r"(\d+)\s*[xX×]?\s*(?:SLOT|槽)", tu)
            slot_cnt += int(m_cnt.group(1)) if m_cnt else 1
        if "孔" in txt or "HOLE" in tu:
            m_cnt = re.search(r"(\d+)\s*[xX×]?\s*(?:孔|HOLE)", tu)
            hole_cnt += int(m_cnt.group(1)) if m_cnt else 1

        # 普通线性尺寸（带公差或纯小数/整数，过滤明显图号与年份）
        m_lin = re.match(r"^(\d+(?:\.\d+)?)(?:\s*(?:±|[+-]\d).*)?$", txt)
        if m_lin:
            val = float(m_lin.group(1))
            if 0.3 <= val <= 800.0 and not (1990 <= val <= 2035 and tol_u == 0 and tol_l == 0):
                span = max(abs(tol_u), abs(tol_l))
                if 0 < span <= 1.0:
                    dim_tols.append(span)
                if val >= 20.0 and (tol_u != 0 or tol_l != 0 or blk.get("rot") == 90):
                    rot_tol_candidates.append(val)
                else:
                    linear_heights.append(val)
                features.append(
                    FeatureAnnotation(
                        id=uuid.uuid4().hex[:8],
                        raw_text=txt,
                        feature_type="总高" if (tol_u != 0 or tol_l != 0) else "其他尺寸",
                        nominal=val,
                        tol_upper=tol_u,
                        tol_lower=tol_l,
                        need_grind=(span <= 0.1 or span == 0),
                        anchor_x=cx,
                        anchor_y=cy,
                    )
                )

    # 4. 根据规格串或直径排序回填主外径/内径/总高，并对直径特征分类
    if spec_dims:
        item.od, item.id_val, item.height = spec_dims
    else:
        dia_pool = diameters if len(diameters) >= 2 else (diameters + rot_tol_candidates)
        uniq_dias = sorted({round(d, 3) for d in dia_pool}, reverse=True)
        if len(uniq_dias) >= 2:
            item.od = uniq_dias[0]
            item.id_val = uniq_dias[-1]
        elif len(uniq_dias) == 1:
            item.od = uniq_dias[0]
            item.id_val = round(uniq_dias[0] * 0.6, 2)
        if ref_total_heights:
            item.height = max(ref_total_heights)
        elif linear_heights:
            cand_h = [x for x in linear_heights if 1.5 <= x <= max(item.od * 1.2, 80.0)]
            if cand_h:
                item.height = max(cand_h)

    # 补充斜向槽特征（槽宽、槽深、衍生内槽距）
    if slot_info:
        sc = int(slot_info.get("slot_count") or 3)
        sw = float(slot_info.get("slot_width") or 0.0)
        sd = float(slot_info.get("slot_depth") or 0.0)
        if sw > 0:
            wx, wy = slot_info.get("slot_width_xy", (0.14, 0.72))
            features.append(
                FeatureAnnotation(
                    id=uuid.uuid4().hex[:8],
                    raw_text=f"{sc}-{sw:g} ({sc} SLOTS EQUISPACED)",
                    feature_type="内槽宽",
                    nominal=sw,
                    tol_upper=0.07,
                    tol_lower=-0.07,
                    need_grind=False,
                    anchor_x=wx,
                    anchor_y=wy,
                )
            )
        if sd > 0:
            dx, dy = slot_info.get("slot_depth_xy", (0.04, 0.63))
            features.append(
                FeatureAnnotation(
                    id=uuid.uuid4().hex[:8],
                    raw_text=f"{sd:g} (槽深)",
                    feature_type="内槽深",
                    nominal=sd,
                    tol_upper=0.07,
                    tol_lower=-0.07,
                    need_grind=False,
                    anchor_x=dx,
                    anchor_y=dy,
                )
            )
            if item.id_val > 0:
                slot_dist_ref = round(item.id_val + sd, 2)
                features.append(
                    FeatureAnnotation(
                        id=uuid.uuid4().hex[:8],
                        raw_text=f"({slot_dist_ref:g}) [内径{item.id_val:g}+槽深{sd:g}]",
                        feature_type="内槽距",
                        nominal=slot_dist_ref,
                        tol_upper=0.05,
                        tol_lower=-0.05,
                        need_grind=False,
                        anchor_x=0.61,
                        anchor_y=0.68,
                    )
                )

    for feat in features:
        if feat.feature_type == "外径":
            if abs(feat.nominal - item.id_val) < abs(feat.nominal - item.od) and feat.nominal < item.od * 0.96:
                feat.feature_type = "内径"
            elif feat.nominal < item.od * 0.90 and feat.nominal <= item.id_val * 1.05:
                feat.feature_type = "内径"
        elif feat.feature_type == "总高":
            if abs(feat.nominal - item.height) > 0.5 and feat.nominal < item.height:
                feat.feature_type = "台阶深度" if feat.nominal < item.height * 0.6 else "台阶厚度"

    if dim_tols:
        item.tightest_dim_tol = min(dim_tols)
    if geom_tols:
        item.tightest_geom_tol = min(geom_tols)
    if ra_vals:
        item.surface_ra = min(ra_vals)
    if slot_cnt > 0:
        item.slot_count = slot_cnt
    if hole_cnt > 0:
        item.hole_count = hole_cnt

    # 限制气泡过多时优先保留关键公差特征（保留全部最多45项）
    features = features[:45]
    _deconflict_positions(features, img=img)

    # 流程②完整保留原图客户信息，不删改或遮盖原图内容
    item.redactions = []
    item.customer_info_removed = False
    return features


def list_ollama_models(base_url: str) -> List[str]:
    """查询本机/局域网 Ollama 服务已安装的模型列表。"""
    url = base_url.rstrip("/") + "/api/tags"
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=5) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    models = [m.get("name", "") for m in data.get("models", []) if m.get("name")]
    return models


def _call_ollama_vision(img: Image.Image, config: AppConfig, ocr_hints: str = "") -> Dict[str, Any]:
    """调用本地 Ollama 多模态视觉模型解析图纸，返回 JSON 字典。"""
    w, h = img.size
    scale = min(1.0, 1600.0 / max(w, h, 1))
    send_img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS) if scale < 1.0 else img
    buf = io.BytesIO()
    send_img.save(buf, format="JPEG", quality=88)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    prompt = config.recognition.ollama_prompt
    if ocr_hints:
        prompt += f"\n\n辅助离线OCR识别到的原始文本如下（供交叉核对）：\n{ocr_hints[:2000]}"

    payload = {
        "model": config.recognition.ollama_model,
        "stream": False,
        "format": "json",
        "messages": [
            {
                "role": "user",
                "content": prompt,
                "images": [b64],
            }
        ],
    }
    url = config.recognition.ollama_url.rstrip("/") + "/api/chat"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=max(15, int(config.recognition.ollama_timeout))) as resp:
        raw = json.loads(resp.read().decode("utf-8"))
    content = raw.get("message", {}).get("content", "{}")
    # 提取 JSON 块
    m_json = re.search(r"\{[\s\S]*\}", content)
    return json.loads(m_json.group(0) if m_json else content)


def _merge_ollama_result(parsed: Dict[str, Any], item: DrawingItem, ocr_features: List[FeatureAnnotation]) -> None:
    """将 Ollama 语义解析结果合并至 DrawingItem，并保留 OCR 坐标定位。"""
    if parsed.get("drawing_no"):
        item.drawing_no = str(parsed["drawing_no"]).strip()
    if parsed.get("part_name"):
        item.part_name = str(parsed["part_name"]).strip()
    if parsed.get("customer_unit"):
        item.customer_unit = str(parsed["customer_unit"]).strip()
    if parsed.get("material"):
        item.material = str(parsed["material"]).strip()

    for key, attr in [("od", "od"), ("id_val", "id_val"), ("height", "height"),
                      ("tightest_dim_tol", "tightest_dim_tol"), ("tightest_geom_tol", "tightest_geom_tol"),
                      ("surface_ra", "surface_ra")]:
        val = parsed.get(attr if key != "id_val" else "id_val")
        if val is not None:
            try:
                fval = float(val)
                if fval > 0:
                    setattr(item, attr, fval)
            except (TypeError, ValueError):
                pass

    for int_key in ("step_count", "ring_groove_count", "hole_count", "slot_count"):
        if parsed.get(int_key) is not None:
            try:
                setattr(item, int_key, max(0, int(parsed[int_key])))
            except (TypeError, ValueError):
                pass

    dims = parsed.get("dimensions")
    if isinstance(dims, list) and dims:
        merged: List[FeatureAnnotation] = []
        for idx, d in enumerate(dims):
            if not isinstance(d, dict):
                continue
            nom = float(d.get("nominal") or 0.0)
            # 尝试从 OCR 特征中匹配相近数值的坐标
            ax, ay = 0.20 + (idx % 4) * 0.18, 0.22 + (idx // 4) * 0.14
            for of in ocr_features:
                if nom > 0 and abs(of.nominal - nom) <= 0.05:
                    ax, ay = of.anchor_x, of.anchor_y
                    break
            merged.append(
                FeatureAnnotation(
                    id=uuid.uuid4().hex[:8],
                    raw_text=str(d.get("raw_text") or str(nom)),
                    feature_type=str(d.get("feature_type") or "其他尺寸"),
                    nominal=nom,
                    tol_upper=float(d.get("tol_upper") or 0.0),
                    tol_lower=float(d.get("tol_lower") or 0.0),
                    need_grind=bool(d.get("need_grind", True)),
                    anchor_x=ax,
                    anchor_y=ay,
                    source="ollama",
                )
            )
        if merged:
            _deconflict_positions(merged)
            item.features = merged


def recognize_drawing_item(item: DrawingItem, config: AppConfig) -> DrawingItem:
    """对单张图纸执行离线 OCR / 本地 Ollama 识别并自动计算工艺与报价。"""
    img, pdf_blocks = load_drawing_image(
        item.file_path,
        pdf_dpi=config.recognition.pdf_dpi,
        rotation_deg=item.rotation_deg,
    )
    item.image_width, item.image_height = img.size

    mode = config.recognition.mode
    if mode == "manual":
        item.recognized = True
        item.status_text = "手工录入模式"
        compute_drawing_process(item, config)
        calculate_quote(item, config)
        return item

    ocr_blocks = _run_rapidocr_on_image(img, max_side=config.recognition.ocr_max_side)
    # 合并 PDF 矢量文本块（如存在）
    all_blocks = pdf_blocks + ocr_blocks if pdf_blocks else ocr_blocks
    ocr_features = parse_ocr_blocks_to_item(all_blocks, item, config, img=img)
    item.features = ocr_features

    status_parts = [f"离线OCR({len(ocr_features)}项)"]
    if mode in ("ollama_vision", "hybrid"):
        try:
            ollama_res = _call_ollama_vision(img, config, ocr_hints=item.raw_ocr_text)
            _merge_ollama_result(ollama_res, item, ocr_features)
            status_parts.append("本地Ollama已融合")
        except Exception as exc:
            status_parts.append(f"Ollama回退OCR({type(exc).__name__})")

    compute_drawing_process(item, config)
    calculate_quote(item, config)
    item.recognized = True
    item.status_text = " | ".join(status_parts)
    return item
