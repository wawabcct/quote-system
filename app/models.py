"""核心数据结构与 JSON 序列化模型。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


FEATURE_TYPE_OPTIONS = [
    "外径",
    "内径",
    "总高",
    "台阶厚度",
    "台阶深度",
    "外环槽直径",
    "外环槽宽度",
    "外环槽深",
    "内环槽直径",
    "内环槽宽度",
    "内环槽深",
    "端面孔中心距",
    "端面孔径",
    "端面孔深",
    "内槽距",
    "内槽宽",
    "内槽深",
    "外槽距",
    "外槽宽",
    "外槽深",
    "外圆孔距",
    "外圆孔径",
    "外圆孔深",
    "倒角",
    "圆角",
    "斜度",
    "粗糙度",
    "光带",
    "形位公差",
    "基准",
    "其他尺寸",
]

PRESS_MODE_OPTIONS = ["自动", "双向压", "双向压(高密度1.97-1.99)", "等静压", "机加工成形"]

SURFACE_POLISH_OPTIONS = ["无抛光/一般面", "单面抛光(2条光带)", "单面抛光(3条光带)", "双面抛光(IS-107)"]

PART_CATEGORY_OPTIONS = ["配合环(MATING RING)", "动静环(SEAL RING)", "滑动轴承", "通用密封件"]

STANDARD_STAMPS = [
    "等静压",
    "双向压",
    "DX101A",
    "RBSiC",
    "双面磨",
    "单面磨",
    "磨床铣",
    "加石墨棒烧结",
    "烧成不平校形后磨",
    "压制密度1.97-1.99",
]

SHAPE_FACTOR_OPTIONS = [
    ("标准圆环/套筒 (1.00)", 1.00),
    ("实心圆柱/盲板 (1.00)", 1.00),
    ("单面带台阶/环槽 (0.92)", 0.92),
    ("双面复杂台阶异形环 (0.85)", 0.85),
    ("多槽多孔薄壁件 (0.78)", 0.78),
]


@dataclass
class MaterialSpec:
    """材料及收缩比、密度、单价配置。"""

    name: str
    category: str = "陶瓷"  # 陶瓷 / 金属 / 硬质合金
    finished_density: float = 3.11  # g/cm3
    pressed_density: float = 1.93   # g/cm3 (生坯/毛坯密度)
    price_per_kg: float = 280.0     # 元/kg
    difficulty_factor: float = 1.0  # 材料加工难度系数
    loss_rate: float = 0.08         # 烧结/加工废品损耗率
    shrink_od: float = 1.20         # 双向压/常规外径收缩比
    shrink_id: float = 1.195        # 双向压/常规内径收缩比
    shrink_h: float = 1.22          # 双向压/常规高度收缩比
    iso_shrink_od: float = 1.188    # 等静压外径收缩比
    iso_shrink_id: float = 1.181    # 等静压内径收缩比
    iso_shrink_h: float = 1.20      # 等静压高度收缩比
    slot_width_shrink: float = 1.20 # 槽宽/孔径收缩比
    slot_dist_shrink: float = 1.0   # 槽距/孔距独立收缩比（如DX101A=0.9993，0表示沿用外/内径收缩比）
    extra_od_id_allowance: float = 0.0  # 额外内外圆余量（如SSIC+G加0.5mm）
    force_isostatic: bool = False   # 是否强制等静压（如SSIC+G）
    notes: str = ""

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "MaterialSpec":
        valid = {f: data[f] for f in cls.__dataclass_fields__ if f in data}
        return cls(**valid)


@dataclass
class RbsicAllowanceRow:
    """Q/DX04-39-2025 反应烧结碳化硅(RBSiC/DX101A)留磨余量表。"""

    d_min: float
    d_max: float  # 99999 表示无穷大
    od_id_allowance: float
    h_le30_allowance: float
    h_gt30_allowance: float
    tol_note: str = "+0.1"

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "RbsicAllowanceRow":
        valid = {f: data[f] for f in cls.__dataclass_fields__ if f in data}
        return cls(**valid)


@dataclass
class SsicOdIdAllowanceRow:
    """Q/DX04-40-2025 无压烧结碳化硅(SSiC)内外径余量表。"""

    d_min: float
    d_max: float
    od_id_allowance: float
    tol_note: str = "±0.1"

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SsicOdIdAllowanceRow":
        valid = {f: data[f] for f in cls.__dataclass_fields__ if f in data}
        return cls(**valid)


@dataclass
class SsicFaceAllowanceRow:
    """Q/DX04-40-2025 无压烧结碳化硅(SSiC)端面余量表。"""

    d_min: float
    d_max: float
    h_min: float
    h_max: float
    single_face: float
    double_thin_wall: float   # 单边壁厚 <= 8
    double_thick_wall: float  # 单边壁厚 > 8 且 高 > 10

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SsicFaceAllowanceRow":
        valid = {f: data[f] for f in cls.__dataclass_fields__ if f in data}
        return cls(**valid)


@dataclass
class SsicSlotAllowanceRow:
    """Q/DX04-43-2025 SSiC 产品槽铣后磨留余量表。"""

    d_min: float
    d_max: float
    slot_width: float
    slot_dist_single: float
    slot_depth: float

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SsicSlotAllowanceRow":
        valid = {f: data[f] for f in cls.__dataclass_fields__ if f in data}
        return cls(**valid)


@dataclass
class TierRule:
    """阶梯系数规则（用于尺寸公差、形位公差、粗糙度、批量折扣）。"""

    label: str
    threshold: float  # 上限或下限，具体由使用场景约定
    factor: float
    extra_fee: float = 0.0

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TierRule":
        valid = {f: data[f] for f in cls.__dataclass_fields__ if f in data}
        return cls(**valid)


@dataclass
class PricingConfig:
    """全维度机加工报价单价与系数设置。"""

    currency: str = "CNY"
    tax_rate: float = 0.13             # 增值税率 13%
    profit_rate: float = 0.15          # 期望利润率 15%
    mgmt_rate: float = 0.08            # 管理/运营费率 8%
    material_util_factor: float = 1.08 # 下料/料损加成（块状/套料系数）

    # 基础工序费用设置
    forming_base_fee: float = 8.0      # 成型基础费（元/件）
    forming_per_kg_fee: float = 18.0   # 成型按重计费（元/kg）
    isostatic_coeff: float = 1.35      # 等静压相对双向压成型系数
    high_density_coeff: float = 1.18   # 高密度(1.97-1.99)成型烧结加成
    sintering_per_kg_fee: float = 35.0 # 烧结费（元/kg）

    turning_base_fee: float = 10.0     # 生坯车削基础费（元/件）
    turning_per_cm3_fee: float = 0.12  # 按去除体积/零件体积车削费（元/cm3）
    step_fee: float = 6.0              # 每处台阶附加车削费（元）
    ring_groove_fee: float = 12.0      # 每处内外环槽车削费（元）
    hole_fee: float = 4.5              # 每个端面孔/外圆孔钻铣费（元）
    slot_fee: float = 5.5              # 每个内外槽铣削费（元）
    fine_mill_slot_fee: float = 18.0   # 磨床精细铣小槽/小孔(<3mm)附加费（元）

    grinding_base_fee: float = 15.0    # 磨削开机/装夹基础费（元/件）
    grinding_per_cm2_fee: float = 0.18 # 磨削按外表面积计费（元/cm2）
    full_grind_coeff: float = 1.30     # 全磨单位/全磨工艺磨削系数
    double_face_grind_fee: float = 12.0  # 双面磨附加费（元/件）

    polish_single_fee: float = 18.0    # 单面抛光/2条光带研磨费（元/件）
    polish_double_fee: float = 34.0    # 双面抛光/IS-107研磨费（元/件）

    # 检验、打字、包装等图纸标准附加费
    laser_mark_fee: float = 2.0        # 打字/批号标记费（元/件）
    blister_pack_fee: float = 2.5      # 吸塑/防震包装费（元/件）
    full_inspect_fee: float = 4.0      # 全尺寸检验报告分摊费（元/件）
    min_unit_price: float = 25.0       # 最低单价保护（元/件）

    # 精度/形位/粗糙度阶梯系数（按严格度从严到松排列，threshold 为上限 <=）
    dim_tol_tiers: List[TierRule] = field(default_factory=list)
    geom_tol_tiers: List[TierRule] = field(default_factory=list)
    ra_tiers: List[TierRule] = field(default_factory=list)
    # 批量阶梯折扣（threshold 为最小起订量 >=）
    qty_tiers: List[TierRule] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PricingConfig":
        obj = cls()
        for f in cls.__dataclass_fields__:
            if f not in data:
                continue
            if f in ("dim_tol_tiers", "geom_tol_tiers", "ra_tiers", "qty_tiers"):
                setattr(obj, f, [TierRule.from_dict(x) for x in data[f]])
            else:
                setattr(obj, f, data[f])
        return obj


@dataclass
class RecognitionConfig:
    """本地离线图纸识别配置（支持 RapidOCR 与本机 Ollama 视觉模型）。"""

    mode: str = "offline_ocr"  # offline_ocr / ollama_vision / hybrid / manual
    ocr_max_side: int = 2400
    pdf_dpi: int = 220
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5vl:7b"
    ollama_timeout: int = 120
    ollama_prompt: str = (
        "你是资深机械工艺与密封环图纸审核工程师。请识别这张机加工图纸中的关键参数并返回严格JSON，"
        "字段包括: drawing_no, part_name, customer_unit, material, od, id_val, height, "
        "step_count, ring_groove_count, hole_count, slot_count, tightest_dim_tol, "
        "tightest_geom_tol, surface_ra, polish_level, is_double_grind, has_marking, "
        "has_special_pack, notes, dimensions(数组,每项含 raw_text, feature_type, nominal, tol_upper, tol_lower, need_grind)。"
    )
    skip_reference_images: bool = True

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "RecognitionConfig":
        valid = {f: data[f] for f in cls.__dataclass_fields__ if f in data}
        return cls(**valid)


@dataclass
class ProcessRuleConfig:
    """生产图纸与克兰(John Crane)缩公差/抛光/倒角工艺规则配置。"""

    enable_crane_shrink_tol: bool = True
    crane_sym_tol_ratio: float = 0.5
    crane_fit_id_tol: float = 0.02
    crane_polish_grind_extra: float = 0.02
    crane_chamfer_reduce: float = 0.2
    is107_mating_ring_spec: str = "0.076 / 3条光带"
    is107_seal_ring_spec: str = "0.076 / 2条光带"
    auto_redact_crane_logo: bool = False

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ProcessRuleConfig":
        valid = {f: data[f] for f in cls.__dataclass_fields__ if f in data}
        return cls(**valid)


@dataclass
class AppConfig:
    """系统全局可自定义配置。"""

    quote_prefix: str = "DX-QT-"
    supplier_name: str = "浙江东新新材料科技有限公司"
    default_customer_name: str = "客户待填"
    default_author: str = "工艺报价员"
    materials: List[MaterialSpec] = field(default_factory=list)
    rbsic_allowances: List[RbsicAllowanceRow] = field(default_factory=list)
    ssic_od_id_allowances: List[SsicOdIdAllowanceRow] = field(default_factory=list)
    ssic_face_allowances: List[SsicFaceAllowanceRow] = field(default_factory=list)
    ssic_slot_allowances: List[SsicSlotAllowanceRow] = field(default_factory=list)
    full_grind_units: List[str] = field(default_factory=list)
    pricing: PricingConfig = field(default_factory=PricingConfig)
    recognition: RecognitionConfig = field(default_factory=RecognitionConfig)
    process_rules: ProcessRuleConfig = field(default_factory=ProcessRuleConfig)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AppConfig":
        obj = cls()
        for f in ("quote_prefix", "supplier_name", "default_customer_name", "default_author"):
            if f in data:
                setattr(obj, f, data[f])
        if "materials" in data:
            obj.materials = [MaterialSpec.from_dict(x) for x in data["materials"]]
        if "rbsic_allowances" in data:
            obj.rbsic_allowances = [RbsicAllowanceRow.from_dict(x) for x in data["rbsic_allowances"]]
        if "ssic_od_id_allowances" in data:
            obj.ssic_od_id_allowances = [SsicOdIdAllowanceRow.from_dict(x) for x in data["ssic_od_id_allowances"]]
        if "ssic_face_allowances" in data:
            obj.ssic_face_allowances = [SsicFaceAllowanceRow.from_dict(x) for x in data["ssic_face_allowances"]]
        if "ssic_slot_allowances" in data:
            obj.ssic_slot_allowances = [SsicSlotAllowanceRow.from_dict(x) for x in data["ssic_slot_allowances"]]
        if "full_grind_units" in data:
            obj.full_grind_units = list(data["full_grind_units"])
        if "pricing" in data:
            obj.pricing = PricingConfig.from_dict(data["pricing"])
        if "recognition" in data:
            obj.recognition = RecognitionConfig.from_dict(data["recognition"])
        if "process_rules" in data:
            obj.process_rules = ProcessRuleConfig.from_dict(data["process_rules"])
        return obj


@dataclass
class FeatureAnnotation:
    """图纸上的单个标注特征（同时驱动气泡图、检验报告与车铣工艺红字）。"""

    id: str
    bubble_no: int = 1
    raw_text: str = ""
    feature_type: str = "其他尺寸"
    nominal: float = 0.0
    tol_upper: float = 0.0
    tol_lower: float = 0.0
    need_grind: bool = True
    both_ends_grind: bool = True  # 用于台阶厚度（两端磨 vs 单端磨）
    angle_deg: float = 0.0        # 用于斜度标注判定
    process_text: str = ""        # 自动计算出的工艺标注，如 (车φ76.4+0.1)
    shrunk_tol_text: str = ""     # 克兰/内控缩公差，如 +0.13/0、±0.02
    grind_text: str = ""          # 磨削标注，如 磨17.58+0.02
    std_annotation: str = ""      # 转换后的标准中文/成品标注，如 φ141.5 (0/-0.1)、// 0.025 A、3条光带内 ≤0.076
    transform_note: str = ""      # 原图→加工图转换过程说明
    rule_basis: str = ""          # 命中的计算规则来源与公式说明
    datum: str = ""               # 关联基准字母，如 A / B
    remark: str = ""              # 人工审核备注
    # 归一化坐标 [0.0, 1.0]，相对于旋转后的图纸图像宽高
    anchor_x: float = 0.5         # 特征文本在图上的锚点X
    anchor_y: float = 0.5         # 特征文本在图上的锚点Y
    bubble_x: float = 0.55        # 红圈气泡中心X
    bubble_y: float = 0.45        # 红圈气泡中心Y
    process_x: float = 0.55       # 工艺红字中心X
    process_y: float = 0.52       # 工艺红字中心Y
    show_bubble: bool = True
    show_process: bool = True
    source: str = "ocr"           # ocr / ollama / manual

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "FeatureAnnotation":
        valid = {f: data[f] for f in cls.__dataclass_fields__ if f in data}
        return cls(**valid)


@dataclass
class StampAnnotation:
    """图纸上的工艺红章/全局工艺要求文字。"""

    text: str
    x: float = 0.5
    y: float = 0.1
    framed: bool = True  # True: 红框印章（如双向压/等静压），False: 红色文本
    auto: bool = True    # True: 自动规则生成；False: 用户手工加盖/拖动保留

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "StampAnnotation":
        valid = {f: data[f] for f in cls.__dataclass_fields__ if f in data}
        return cls(**valid)


@dataclass
class DrawingNoteRequirement:
    """从图纸技术要求/标题栏提取并标注的附带工艺要求。"""

    id: str
    category: str = "工艺规范"       # 抛光光带 / 打字标记 / 未注倒角 / 表面粗糙度 / 槽孔要求 / 包装交付 / 工艺规范
    source_text: str = ""            # 图上识别到的原文
    annotation_text: str = ""        # 图上标注的中文规范内容
    enabled: bool = True
    x: float = 0.5
    y: float = 0.12
    framed: bool = False

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "DrawingNoteRequirement":
        valid = {f: data[f] for f in cls.__dataclass_fields__ if f in data}
        return cls(**valid)


@dataclass
class StageReview:
    """各流程环节人工审核签核信息。"""

    reviewer: str = ""
    date: str = ""
    remark: str = ""
    status: str = "待审核"  # 待审核 / 已通过 / 退回修改
    updated_at: str = ""

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "StageReview":
        valid = {f: data[f] for f in cls.__dataclass_fields__ if f in data}
        return cls(**valid)


@dataclass
class CanvasNote:
    """各审核界面的图上人工附加注释。"""

    id: str
    stage: str = "recognize"  # recognize / bubble / process / drawing
    text: str = ""
    x: float = 0.2
    y: float = 0.2
    color: str = "#1D4ED8"

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CanvasNote":
        valid = {f: data[f] for f in cls.__dataclass_fields__ if f in data}
        return cls(**valid)


@dataclass
class RedactionMask:
    """生产图纸脱敏白色遮罩（遮盖客户 Logo 与版权声明）。"""

    id: str
    x: float = 0.65
    y: float = 0.88
    w: float = 0.15
    h: float = 0.08

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "RedactionMask":
        valid = {f: data[f] for f in cls.__dataclass_fields__ if f in data}
        return cls(**valid)


@dataclass
class QuoteBreakdown:
    """单张图纸的完整报价计算明细（与 Excel 公式 100% 对应）。"""

    finished_density: float = 0.0
    pressed_density: float = 0.0
    material_price_kg: float = 0.0
    material_difficulty: float = 1.0
    loss_rate: float = 0.0
    shrink_od: float = 1.0
    shrink_id: float = 1.0
    shrink_h: float = 1.0
    allowance_od: float = 0.0
    allowance_id: float = 0.0
    allowance_h: float = 0.0
    blank_od: float = 0.0
    blank_id: float = 0.0
    blank_h: float = 0.0
    net_volume_cm3: float = 0.0
    net_weight_g: float = 0.0
    blank_volume_cm3: float = 0.0
    blank_weight_g: float = 0.0
    material_cost: float = 0.0
    forming_sinter_cost: float = 0.0
    turning_milling_cost: float = 0.0
    grinding_polish_cost: float = 0.0
    precision_std_coeff: float = 1.0
    mfg_unit_cost: float = 0.0
    loss_included_cost: float = 0.0
    mgmt_cost: float = 0.0
    unit_price_excl_tax: float = 0.0
    unit_price_incl_tax: float = 0.0
    subtotal_excl_tax: float = 0.0
    subtotal_incl_tax: float = 0.0
    qty_discount_coeff: float = 1.0

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "QuoteBreakdown":
        valid = {f: data[f] for f in cls.__dataclass_fields__ if f in data}
        return cls(**valid)


@dataclass
class DrawingItem:
    """单张图纸的完整业务对象。"""

    uid: str
    file_path: str
    rel_path: str
    file_name: str
    selected: bool = True
    recognized: bool = False
    status_text: str = "待识别"
    rotation_deg: int = 0  # 0 / 90 / 180 / 270
    image_width: int = 0
    image_height: int = 0

    # 基本与工艺信息
    drawing_no: str = ""
    part_name: str = "机械密封环"
    customer_unit: str = ""
    material: str = "SSiC(双向压常规)"
    press_mode: str = "自动"
    use_graphite_rod: bool = False  # 是否撑石墨棒烧结

    # 核心几何尺寸（成品 mm）
    od: float = 50.0
    id_val: float = 30.0
    height: float = 10.0
    shape_factor: float = 1.0
    quantity: int = 100

    # 机加工特征统计
    step_count: int = 1
    ring_groove_count: int = 0
    hole_count: int = 0
    slot_count: int = 0
    fine_mill_slot_count: int = 0

    # 精度与加工标准
    tightest_dim_tol: float = 0.05
    tightest_geom_tol: float = 0.02
    surface_ra: float = 1.6
    polish_level: str = "单面抛光(2条光带)"
    is_full_grind: bool = False
    is_double_grind: bool = False
    has_marking: bool = True
    has_special_pack: bool = True
    has_full_inspect: bool = True
    extra_std_coeff: float = 1.0   # 图纸特殊加工标准附加系数
    manual_adj_coeff: float = 1.0  # 报价员人工微调系数
    override_density: float = 0.0  # >0 时单图自定义覆盖成品密度
    override_material_price: float = 0.0  # >0 时单图自定义覆盖材料单价(元/kg)
    forming_coeff: float = 1.0     # 单图成型与烧结自定义倍率
    turning_coeff: float = 1.0     # 单图精密车铣自定义倍率
    grinding_coeff: float = 1.0    # 单图磨削与精研自定义倍率
    delivery_days: int = 15        # 交期(天)
    quote_valid_days: int = 30     # 报价有效期(天)
    customer_info_removed: bool = False  # 第②步是否已完成客户信息脱敏
    standard_notes: str = ""

    # 计算出的工艺摘要与标注集合
    is_crane_customer: bool = False
    part_category: str = "配合环(MATING RING)"
    effective_press_mode: str = ""
    process_summary: str = ""
    rule_audit_log: str = ""
    series_code: str = ""                                                # 系列族表匹配的型号代码，如 0900
    series_table_bbox: List[float] = field(default_factory=list)         # [x0,y0,x1,y1,match_y0,match_y1] 归一化坐标
    transform_steps: List[Dict[str, str]] = field(default_factory=list)  # 原图→加工图逐项转换记录
    features: List[FeatureAnnotation] = field(default_factory=list)
    stamps: List[StampAnnotation] = field(default_factory=list)
    requirements: List[DrawingNoteRequirement] = field(default_factory=list)
    redactions: List[RedactionMask] = field(default_factory=list)
    canvas_notes: List[CanvasNote] = field(default_factory=list)
    reviews: Dict[str, StageReview] = field(default_factory=dict)
    quote: QuoteBreakdown = field(default_factory=QuoteBreakdown)
    raw_ocr_text: str = ""

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "DrawingItem":
        obj = cls(
            uid=data.get("uid", ""),
            file_path=data.get("file_path", ""),
            rel_path=data.get("rel_path", ""),
            file_name=data.get("file_name", ""),
        )
        for f in cls.__dataclass_fields__:
            if f not in data:
                continue
            if f == "features":
                obj.features = [FeatureAnnotation.from_dict(x) for x in data["features"]]
            elif f == "stamps":
                obj.stamps = [StampAnnotation.from_dict(x) for x in data["stamps"]]
            elif f == "requirements":
                obj.requirements = [DrawingNoteRequirement.from_dict(x) for x in data["requirements"]]
            elif f == "redactions":
                obj.redactions = [RedactionMask.from_dict(x) for x in data["redactions"]]
            elif f == "canvas_notes":
                obj.canvas_notes = [CanvasNote.from_dict(x) for x in data["canvas_notes"]]
            elif f == "reviews":
                obj.reviews = {k: StageReview.from_dict(v) for k, v in data["reviews"].items()}
            elif f == "quote":
                obj.quote = QuoteBreakdown.from_dict(data["quote"])
            elif f == "transform_steps":
                obj.transform_steps = [dict(x) for x in (data["transform_steps"] or [])]
            elif f == "series_table_bbox":
                obj.series_table_bbox = list(data["series_table_bbox"] or [])
            else:
                setattr(obj, f, data[f])
        return obj


@dataclass
class QuoteRecord:
    """持久化的历史报价记录（供第⑦步下单引用）。"""

    record_id: str
    quote_no: str
    created_at: str
    customer_name: str
    delivery_days: int = 15
    valid_days: int = 30
    currency: str = "CNY"
    tax_rate: float = 0.13
    total_qty: int = 0
    total_excl_tax: float = 0.0
    total_incl_tax: float = 0.0
    review: StageReview = field(default_factory=StageReview)
    config_snapshot: Dict[str, Any] = field(default_factory=dict)
    items: List[DrawingItem] = field(default_factory=list)
    excel_path: str = ""

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "QuoteRecord":
        obj = cls(
            record_id=data.get("record_id", ""),
            quote_no=data.get("quote_no", ""),
            created_at=data.get("created_at", ""),
            customer_name=data.get("customer_name", ""),
        )
        for f in cls.__dataclass_fields__:
            if f not in data:
                continue
            if f == "review":
                obj.review = StageReview.from_dict(data["review"])
            elif f == "items":
                obj.items = [DrawingItem.from_dict(x) for x in data["items"]]
            else:
                setattr(obj, f, data[f])
        return obj


@dataclass
class DemoOrder:
    """第⑦步生成的可导出演示生产订单。"""

    order_no: str
    quote_no: str
    created_at: str
    customer_name: str
    contact_name: str = ""
    contact_phone: str = ""
    delivery_date: str = ""
    payment_terms: str = "预付30%，发货前付清70%"
    order_remark: str = ""
    review: StageReview = field(default_factory=StageReview)
    record: Optional[QuoteRecord] = None

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "DemoOrder":
        obj = cls(
            order_no=data.get("order_no", ""),
            quote_no=data.get("quote_no", ""),
            created_at=data.get("created_at", ""),
            customer_name=data.get("customer_name", ""),
        )
        for f in cls.__dataclass_fields__:
            if f not in data:
                continue
            if f == "review":
                obj.review = StageReview.from_dict(data["review"])
            elif f == "record" and data["record"]:
                obj.record = QuoteRecord.from_dict(data["record"])
            else:
                setattr(obj, f, data[f])
        return obj
