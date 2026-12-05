"""配置加载 + 运行目录解析。

目录解析规则（优先级从高到低）：
1. 环境变量 QUOTE_DATA_DIR / QUOTE_CONFIG_DIR
2. 存在 portable.flag（绿色版）→ exe 同目录的 data/、config/
3. 打包运行（PyInstaller 冻结）→ %LOCALAPPDATA%\\QuoteSystem\\data、config
4. 开发运行 → 仓库内 data/、config/

首次在冻结环境运行时，会把内置默认 config/*.yaml 与 data/overrides.json
复制到用户目录，之后用户可直接改价、保留人工修正，无需管理员权限。
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Any, Dict

import yaml


def _is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


# 打包后资源根目录（PyInstaller 的 _MEIPASS）；开发时就是仓库根目录
if _is_frozen():
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    EXE_DIR = Path(sys.executable).parent
else:
    BUNDLE_DIR = Path(__file__).resolve().parent.parent
    EXE_DIR = BUNDLE_DIR

BUNDLE_CONFIG_DIR = BUNDLE_DIR / "config"
BUNDLE_DATA_DIR = BUNDLE_DIR / "data"
APP_DIR = BUNDLE_DIR


def _appdata_base() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    return (Path(base) if base else EXE_DIR) / "QuoteSystem"


def _portable() -> bool:
    return (EXE_DIR / "portable.flag").exists()


def _resolve_data_dir() -> Path:
    env = os.environ.get("QUOTE_DATA_DIR")
    if env:
        return Path(env)
    if _portable():
        return EXE_DIR / "data"
    if _is_frozen():
        return _appdata_base() / "data"
    return BUNDLE_DIR / "data"


def _resolve_config_dir() -> Path:
    env = os.environ.get("QUOTE_CONFIG_DIR")
    if env:
        return Path(env)
    if _portable():
        return EXE_DIR / "config"
    if _is_frozen():
        return _appdata_base() / "config"
    return BUNDLE_CONFIG_DIR


DATA_DIR = _resolve_data_dir()
CACHE_DIR = DATA_DIR / "cache"
OUTPUT_DIR = DATA_DIR / "output"
LOG_DIR = DATA_DIR / "logs"
CONFIG_DIR = _resolve_config_dir()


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


def _seed_defaults() -> None:
    """冻结/绿色环境下，把内置默认配置与修正记录复制到可写目录。"""
    try:
        if CONFIG_DIR != BUNDLE_CONFIG_DIR:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            for f in BUNDLE_CONFIG_DIR.glob("*.yaml"):
                dst = CONFIG_DIR / f.name
                if not dst.exists():
                    shutil.copy2(f, dst)
        if DATA_DIR != BUNDLE_DATA_DIR:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            src = BUNDLE_DATA_DIR / "overrides.json"
            dst = DATA_DIR / "overrides.json"
            if src.exists() and not dst.exists():
                shutil.copy2(src, dst)
    except Exception:
        # 复制失败不应阻断启动；后续按空配置继续
        pass


def ensure_dirs() -> None:
    for d in (CACHE_DIR, OUTPUT_DIR, LOG_DIR):
        d.mkdir(parents=True, exist_ok=True)
    _seed_defaults()
