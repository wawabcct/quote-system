"""单张图纸处理流水线：载入 → OCR → 字段 → 尺寸 → 报价。"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from .config import CACHE_DIR, ensure_dirs
from .ingest import load_image
from .material import (
    build_aliases,
    material_warning,
    resolve_material_with_fallback,
    strip_material_warnings,
)
from .models import DrawingResult, TextLine
from .ocr import ocr_image
from .parser import parse_dimensions
from .pricing import apply_pricing
from .spec_estimate import estimate_ring
from .titleblock import extract_fields
from .bubbles import drop_red_lines
from . import overrides


def _cache_key(path: Path) -> str:
    st = path.stat()
    raw = f"{path.resolve()}|{st.st_size}|{int(st.st_mtime)}"
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:16]


def _cache_paths(key: str):
    return CACHE_DIR / f"{key}.json", CACHE_DIR / f"{key}.lines.json"


def _material_aliases(cfg: Dict[str, Any]) -> Dict[str, List[str]]:
    return build_aliases(
        cfg.get("materials", {}),
        cfg.get("drawing", {}).get("fields", {}).get("material_aliases", {}),
    )


def _resolve_material_with_override(
    path: Path,
    cfg: Dict[str, Any],
    text_material: str,
    override: Optional[Dict[str, Any]],
) -> tuple[str, str]:
    """图纸文字 → 文件名 → 文件夹 → 人工 override。

    旧版 overrides.json 没有 material_source 标记，且会把默认材质写进去；
    当它与识别提示冲突时以识别提示为准，避免旧数据覆盖文件名里的 SSIC。
    新版人工选择会写入 ``material_source: manual``，之后始终优先。
    """
    material_key, material_source = resolve_material_with_fallback(
        text_material or "", path.name, path.parent.name, _material_aliases(cfg)
    )
    override = override or {}
    override_key = override.get("material_key")
    if override_key:
        if override.get("material_source") == "manual":
            return override_key, "manual"
        # 旧版覆盖：无识别提示或与提示一致时沿用，冲突时采用识别结果
        if not material_key or override_key == material_key:
            return override_key, "manual"
    return material_key, material_source


def process_drawing(
    path: str | Path,
    cfg: Dict[str, Any],
    use_cache: bool = True,
    on_stage: Optional[Callable[[str, float], None]] = None,
) -> DrawingResult:
    path = Path(path)
    ensure_dirs()
    key = _cache_key(path)
    result_file, lines_file = _cache_paths(key)

    if use_cache and result_file.exists():
        try:
            data = json.loads(result_file.read_text(encoding="utf-8"))
            cached = DrawingResult.from_dict(data)
            ov = overrides.get(path.name) or {}
            if ov:
                cached = overrides.apply(cached, ov)

            # 旧缓存可能把默认材质写进了 material_key；这里始终按
            # 图纸文字 → 文件名 → 文件夹 → 人工 override 重新确定材质。
            material_key, material_source = _resolve_material_with_override(
                path, cfg, cached.material, ov
            )
            cached.material_key = material_key
            cached.material_source = material_source
            cached.warnings = strip_material_warnings(cached.warnings)
            warning = material_warning(material_source, material_key)
            if warning:
                cached.warnings.append(warning)

            # 即使命中识别缓存，也始终用当前参数重新计价，
            # 这样在「参数设置」里改密度/单价/系数后能立即生效。
            cached = reprice(
                cached, cfg,
                material_key=material_key,
                volume_override=cached.volume_override,
                coeff_override=ov.get("coeff"),
            )
            return cached
        except Exception:
            pass

    if on_stage:
        on_stage("识别中", 0.1)
    drawing_cfg = cfg.get("drawing", {})
    ocr_cfg = drawing_cfg.get("ocr", {})

    img = load_image(path)
    lines: List[TextLine] = ocr_image(
        img,
        tile_w=int(ocr_cfg.get("tile_w", 2600)),
        tile_h=int(ocr_cfg.get("tile_h", 1600)),
        overlap=int(ocr_cfg.get("overlap", 400)),
        angles=tuple(ocr_cfg.get("angles", [0, 90, 270])),
        min_score=float(ocr_cfg.get("min_score", 0.35)),
        use_gpu=bool(ocr_cfg.get("use_gpu", True)),
    )
    # 去掉红色气泡编号/批注
    lines = drop_red_lines(lines, img)

    if on_stage:
        on_stage("解析中", 0.7)

    fields = extract_fields(lines, drawing_cfg, str(path), cfg.get("materials", {}))
    items = parse_dimensions(lines, drawing_cfg.get("process_keywords", ["车", "磨", "铣"]))

    result = DrawingResult(
        file=str(path),
        drawing_no=fields["drawing_no"],
        part_no=fields["part_no"],
        model=fields["model"],
        material=fields["material"],
        material_key=fields["material_key"],
        material_source=fields["material_source"],
        spec_raw=fields["spec_raw"],
        od=fields["od"],
        id=fields["id"],
        height=fields["height"],
        unit=fields["unit"],
        items=items,
        warnings=list(fields["warnings"]),
    )

    # 标题栏没有规格时，用尺寸推算一个初值（界面可改，建议人工确认）
    if not (result.od and result.id and result.height):
        est = estimate_ring(items)
        if est:
            result.od, result.id, result.height = est
            result.spec_estimated = True
            result.spec_raw = f"{est[0]:g}*{est[1]:g}*{est[2]:g}" if est[2] else ""
            result.warnings.append("未识别到标题栏规格，外径/内径/高为自动估算，请核对")
        else:
            result.warnings.append("未识别到规格(外径*内径*高)")

    ov = overrides.get(path.name)
    if ov:
        result = overrides.apply(result, ov)

    material_key, material_source = _resolve_material_with_override(
        path, cfg, result.material, ov
    )
    result.material_key = material_key
    result.material_source = material_source
    result.warnings = strip_material_warnings(result.warnings)
    warning = material_warning(material_source, material_key)
    if warning:
        result.warnings.append(warning)

    result = apply_pricing(result, items, cfg.get("materials", {}), cfg.get("pricing", {}))
    if ov and ov.get("coeff") and result.material_cost is not None:
        result.coeff = float(ov["coeff"])
        result.unit_price = round(
            result.material_cost * result.coeff
            + float(cfg.get("pricing", {}).get("fixed_fee_per_piece", 0.0) or 0.0),
            2,
        )

    if on_stage:
        on_stage("完成", 1.0)

    try:
        lines_file.write_text(
            json.dumps([l.to_dict() for l in lines], ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        result_file.write_text(
            json.dumps(result.to_dict(), ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
    except Exception:
        pass

    return result


def reprice(
    result: DrawingResult,
    cfg: Dict[str, Any],
    material_key: Optional[str] = None,
    volume_override: Optional[float] = None,
    coeff_override: Optional[float] = None,
) -> DrawingResult:
    """不重新识别，仅按新参数重算（界面改材质/体积/系数时用）。"""
    if material_key is not None:
        result.material_key = material_key
    if volume_override is not None:
        result.volume_override = volume_override or None
    result = apply_pricing(result, result.items, cfg.get("materials", {}), cfg.get("pricing", {}))
    if coeff_override:
        result.coeff = coeff_override
        if result.material_cost is not None:
            price = result.material_cost * coeff_override
            price += float(cfg.get("pricing", {}).get("fixed_fee_per_piece", 0.0) or 0.0)
            result.unit_price = round(price, 2)
    return result


def repricing_from_cache(
    results: Sequence[DrawingResult], cfg: Dict[str, Any]
) -> List[DrawingResult]:
    """参数变更后用缓存重新计价，不重新 OCR。"""
    out: List[DrawingResult] = []
    for r in results:
        try:
            out.append(process_drawing(r.file, cfg, use_cache=True))
        except Exception:
            out.append(r)
    return out


def process_folder(
    folder: str | Path,
    cfg: Dict[str, Any],
    use_cache: bool = True,
    on_progress: Optional[Callable[[int, int, str], None]] = None,
) -> List[DrawingResult]:
    from .ingest import list_drawings

    files = list_drawings(folder)
    results: List[DrawingResult] = []
    for i, f in enumerate(files, 1):
        if on_progress:
            on_progress(i, len(files), f.name)
        t0 = time.time()
        try:
            results.append(process_drawing(f, cfg, use_cache=use_cache))
        except Exception as e:  # 单张失败不影响整批
            results.append(
                DrawingResult(file=str(f), status="识别失败", warnings=[f"{type(e).__name__}: {e}"])
            )
    return results
