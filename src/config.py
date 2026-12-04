"""配置加载。"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
CACHE_DIR = DATA_DIR / "cache"
OUTPUT_DIR = DATA_DIR / "output"


def _load(name: str) -> Dict[str, Any]:
    p = CONFIG_DIR / name
    if not p.exists():
        return {}
    with p.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_all() -> Dict[str, Any]:
    return {
        "materials": _load("materials.yaml"),
        "pricing": _load("pricing.yaml"),
        "drawing": _load("dx101a.yaml"),
    }


def ensure_dirs() -> None:
    for d in (CACHE_DIR, OUTPUT_DIR):
        d.mkdir(parents=True, exist_ok=True)
