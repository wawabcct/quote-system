"""数据模型：识别文本行、尺寸项、单张图纸结果、报价结果。"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Optional, List, Dict, Any


@dataclass
class TextLine:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    score: float = 0.0
    angle: int = 0

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2

    @property
    def h(self) -> float:
        return max(1.0, self.y1 - self.y0)

    @property
    def w(self) -> float:
        return max(1.0, self.x1 - self.x0)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class DimensionItem:
    seq: int
    raw: str                       # 图纸原文
    feature_type: str              # 线性尺寸/直径/圆角半径/倒角/角度/形位公差/基准符号/工艺尺寸/螺纹/粗糙度
    nominal: Optional[float] = None
    tol_upper: Optional[float] = None
    tol_lower: Optional[float] = None
    tolerance: Optional[float] = None   # 公差带宽度 mm
    it_grade: Optional[int] = None
    unit: str = "mm"
    is_process: bool = False       # 车/磨/铣工艺尺寸
    is_gdt: bool = False
    gdt_symbol: str = ""
    datum: str = ""
    confidence: float = 0.0
    bbox: tuple = (0, 0, 0, 0)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class DrawingResult:
    file: str
    drawing_no: str = ""
    part_no: str = ""
    model: str = ""
    material: str = ""
    material_key: str = ""
    material_source: str = ""
    spec_raw: str = ""
    spec_estimated: bool = False
    od: Optional[float] = None
    id: Optional[float] = None
    height: Optional[float] = None
    unit: str = ""
    items: List[DimensionItem] = field(default_factory=list)
    # 计算
    volume_cm3: Optional[float] = None
    volume_override: Optional[float] = None
    weight_g: Optional[float] = None
    density: Optional[float] = None
    price_per_kg: Optional[float] = None
    material_cost: Optional[float] = None
    tightest_tol: Optional[float] = None
    it_grade: Optional[int] = None
    coeff: Optional[float] = None
    unit_price: Optional[float] = None
    status: str = "ok"
    warnings: List[str] = field(default_factory=list)

    @property
    def effective_volume(self) -> Optional[float]:
        return self.volume_override if self.volume_override else self.volume_cm3

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["effective_volume"] = self.effective_volume
        return d

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "DrawingResult":
        items = [DimensionItem(**i) for i in d.get("items", [])]
        d = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        d["items"] = items
        return cls(**d)
