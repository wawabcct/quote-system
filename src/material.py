"""材质解析：图纸文字 → 文件名 → 所在文件夹，并区分未识别。

材质代码统一由 ``materials.yaml`` 的 materials 定义；未识别时返回空字符串，
由计价层按 0 元处理，界面/Excel 显示「未识别」。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

UNRECOGNIZED = "未识别"
UNKNOWN_STATUS = "未识别材质"

# 这些提示在重新计价或人工选择材质后需要被清除，避免重复/过期
_MATERIAL_WARNING_PREFIXES = (
    "未识别到材质",
    "图纸未标注材质",
    "材质未在图纸中标注",
)


def build_aliases(
    materials_cfg: Optional[Dict[str, Any]],
    drawing_aliases: Optional[Dict[str, Iterable[str]]] = None,
) -> Dict[str, List[str]]:
    """合并 materials.yaml 与图纸识别配置里的别名，按材质代码分组。"""
    materials_cfg = materials_cfg or {}
    materials = materials_cfg.get("materials", {}) or {}
    aliases: Dict[str, List[str]] = {}

    for key, mat in materials.items():
        names: List[str] = []
        for name in (mat or {}).get("aliases", []) or []:
            text = str(name).strip()
            if text and text not in names:
                names.append(text)
        if key not in names:
            names.insert(0, key)
        aliases[key] = names

    for key, names in (drawing_aliases or {}).items():
        if materials and key not in materials:
            continue
        bucket = aliases.setdefault(key, [key])
        for name in names or []:
            text = str(name).strip()
            if text and text not in bucket:
                bucket.append(text)
    return aliases


def resolve_material(text: str, aliases: Dict[str, List[str]]) -> str:
    """在文本中匹配材质别名；优先最长别名，避免 SSIC+G 被当成 SSIC。"""
    up = (text or "").upper()
    if not up:
        return ""
    best_key = ""
    best_len = 0
    for key, names in aliases.items():
        for name in names:
            if not name:
                continue
            if len(name) > best_len and name.upper() in up:
                best_key = key
                best_len = len(name)
    return best_key


def resolve_material_with_fallback(
    text: str,
    filename: str = "",
    folder: str = "",
    aliases: Optional[Dict[str, List[str]]] = None,
) -> tuple[str, str]:
    """返回 (材质代码, 来源)。

    来源：drawing（图纸文字）/ filename（文件名）/ folder（文件夹）/ none。
    """
    aliases = aliases or {}
    key = resolve_material(text or "", aliases)
    if key:
        return key, "drawing"

    path = Path(filename) if filename else None
    stem = path.stem if path else ""
    key = resolve_material(stem, aliases)
    if key:
        return key, "filename"

    if not folder and path:
        parent = path.parent
        folder = "" if str(parent) in ("", ".") else parent.name
    key = resolve_material(folder or "", aliases)
    if key:
        return key, "folder"

    return "", "none"


def material_warning(source: str, key: str = "") -> str:
    """材质来源对应的人工复核提示。"""
    if source == "filename":
        return f"图纸未标注材质，已按文件名推断为 {key}，请核对"
    if source == "folder":
        return f"图纸未标注材质，已按所在文件夹推断为 {key}，请核对"
    if source == "none":
        return "未识别到材质，请人工选择材质后报价（当前单价按 0 计）"
    return ""


def is_material_warning(text: str) -> bool:
    return any((text or "").startswith(prefix) for prefix in _MATERIAL_WARNING_PREFIXES)


def strip_material_warnings(warnings: Optional[Sequence[str]]) -> List[str]:
    return [w for w in (warnings or []) if not is_material_warning(w)]


def strip_unrecognized_warning(warnings: Optional[Sequence[str]]) -> List[str]:
    """只去掉「未识别」提示，保留文件名/文件夹推断的「请核对」提示。"""
    return [
        w for w in (warnings or [])
        if not (w or "").startswith("未识别到材质")
    ]
