"""统一路径管理与 Windows 中文字体定位。"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Optional

from PIL import ImageFont


def is_frozen() -> bool:
    """判断当前是否运行在 PyInstaller 打包环境中。"""
    return bool(getattr(sys, "frozen", False))


def get_bundle_root() -> Path:
    """获取只读资源根目录（PyInstaller 解包目录或源码根目录）。"""
    if is_frozen() and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent.parent


def get_app_base_dir() -> Path:
    """获取程序可写数据根目录（打包后为 exe 所在目录，源码运行为 QuoteSystem）。"""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_config_dir() -> Path:
    """获取配置目录并确保存在。"""
    cfg_dir = get_app_base_dir() / "config"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    return cfg_dir


def get_user_config_path() -> Path:
    """获取用户自定义配置文件路径。"""
    return get_config_dir() / "user_config.json"


def get_default_config_path() -> Path:
    """获取默认配置备份路径。"""
    return get_config_dir() / "default_config.json"


def get_default_output_dir() -> Path:
    """获取默认导出输出目录。"""
    out_dir = get_app_base_dir() / "output"
    out_dir.mkdir(parents=True, exist_ok=True)
    return out_dir


def get_quote_records_path() -> Path:
    """获取历史报价记录持久化路径。"""
    return get_config_dir() / "quote_records.json"


def get_orders_dir() -> Path:
    """获取默认演示订单输出目录。"""
    d = get_default_output_dir() / "orders"
    d.mkdir(parents=True, exist_ok=True)
    return d


def find_chinese_font_path() -> Optional[str]:
    """查找 Windows 系统中文字体路径（微软雅黑 / 黑体 / 宋体）。"""
    win_dir = Path(os.environ.get("WINDIR", r"C:\Windows"))
    font_dir = win_dir / "Fonts"
    candidates = [
        font_dir / "msyh.ttc",
        font_dir / "msyhbd.ttc",
        font_dir / "simhei.ttf",
        font_dir / "simsun.ttc",
        font_dir / "Deng.ttf",
        get_bundle_root() / "assets" / "simhei.ttf",
    ]
    for p in candidates:
        if p.exists():
            return str(p)
    return None


def load_chinese_font(size: int = 24) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """加载指定字号的 Pillow 中文字体，找不到时回退到默认字体。"""
    font_path = find_chinese_font_path()
    if font_path:
        try:
            return ImageFont.truetype(font_path, size=size)
        except Exception:
            pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()
