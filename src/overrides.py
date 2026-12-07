"""人工修正结果的本地持久化（按文件名保存）。

界面里改过的 外径/内径/高/材质/体积覆盖/系数 会写进 data/overrides.json，
下次重新识别自动套用，避免每次重复录入。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

from .config import DATA_DIR

OVERRIDE_FILE = DATA_DIR / "overrides.json"

_FIELDS = ("od", "id", "height", "material_key", "material_source", "volume_override", "coeff")


def load_all() -> Dict[str, Dict[str, Any]]:
    try:
        return json.loads(OVERRIDE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def get(name: str) -> Optional[Dict[str, Any]]:
    return load_all().get(name)


def update(name: str, values: Dict[str, Any]) -> Dict[str, Any]:
    data = load_all()
    current = data.get(name, {})
    for k in _FIELDS:
        if k not in values:
            continue
        v = values[k]
        if v in (None, "", 0):
            current.pop(k, None)
        else:
            current[k] = float(v) if k in ("od", "id", "height", "volume_override", "coeff") else v
    if current:
        data[name] = current
    else:
        data.pop(name, None)
    OVERRIDE_FILE.parent.mkdir(parents=True, exist_ok=True)
    OVERRIDE_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return data


def apply(result, ov: Optional[Dict[str, Any]]):
    """把人工修正套到识别结果上。"""
    if not ov:
        return result
    if ov.get("od"):
        result.od = float(ov["od"])
    if ov.get("id"):
        result.id = float(ov["id"])
    if ov.get("height"):
        result.height = float(ov["height"])
    if ov.get("material_key"):
        result.material_key = ov["material_key"]
    if ov.get("volume_override"):
        result.volume_override = float(ov["volume_override"])
    if ov.get("coeff"):
        result.coeff = float(ov["coeff"])
    if any(k in ov for k in ("od", "id", "height")):
        result.spec_estimated = False
        result.spec_raw = f"{result.od:g}*{result.id:g}*{result.height:g}" if (result.od and result.id and result.height) else result.spec_raw
        result.warnings = [w for w in result.warnings if "估算" not in w and "未识别到规格" not in w]
    return result
