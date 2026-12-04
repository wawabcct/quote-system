"""图纸载入与预处理：JPG/PNG/PDF → PIL Image → 切片。"""
from __future__ import annotations

import io
from pathlib import Path
from typing import Iterator, List, Tuple

import numpy as np
from PIL import Image, ImageOps

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}
PDF_EXT = {".pdf"}

MAX_SIDE = 12000  # 超大图先缩放，避免内存爆掉


def load_image(path: str | Path, dpi: int = 300, page: int = 0) -> Image.Image:
    """载入图片或 PDF 指定页，统一为 RGB。"""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(p)

    if p.suffix.lower() in PDF_EXT:
        import pymupdf

        doc = pymupdf.open(str(p))
        if page >= doc.page_count:
            page = 0
        pg = doc[page]
        pix = pg.get_pixmap(dpi=dpi)
        img = Image.open(io.BytesIO(pix.tobytes("png")))
    else:
        img = Image.open(p)

    img = ImageOps.exif_transpose(img)
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")

    w, h = img.size
    if max(w, h) > MAX_SIDE:
        scale = MAX_SIDE / max(w, h)
        img = img.resize((int(w * scale), int(h * scale)), Image.LANCZOS)
    return img


def list_drawings(folder: str | Path) -> List[Path]:
    """列出目录内可识别的图纸文件（不递归）。"""
    folder = Path(folder)
    files = [
        p for p in sorted(folder.iterdir())
        if p.is_file() and p.suffix.lower() in (IMAGE_EXT | PDF_EXT)
    ]
    return files


def iter_tiles(
    img: Image.Image,
    tile_w: int = 2600,
    tile_h: int = 1600,
    overlap: int = 400,
) -> Iterator[Tuple[Image.Image, int, int]]:
    """带重叠的矩形切片，返回 (切片, x偏移, y偏移)。

    宽度方向尽量少切，避免长编号/长尺寸被切断。
    """
    w, h = img.size
    step_x = max(1, tile_w - overlap)
    step_y = max(1, tile_h - overlap)
    xs = list(range(0, max(1, w - overlap), step_x))
    ys = list(range(0, max(1, h - overlap), step_y))
    if not xs:
        xs = [0]
    if not ys:
        ys = [0]
    for y in ys:
        for x in xs:
            box = (x, y, min(x + tile_w, w), min(y + tile_h, h))
            if box[2] - box[0] < 32 or box[3] - box[1] < 32:
                continue
            yield img.crop(box), x, y


def to_np(img: Image.Image) -> np.ndarray:
    """PIL → BGR ndarray（RapidOCR 接受 RGB/BGR 均可）。"""
    if img.mode != "RGB":
        img = img.convert("RGB")
    return np.array(img)[:, :, ::-1].copy()
