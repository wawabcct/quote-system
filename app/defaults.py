"""出厂默认企业标准数据库（严格对照参考文档与 Q/DX04 标准表）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import List

from app.models import (
    AppConfig,
    MaterialSpec,
    PricingConfig,
    ProcessRuleConfig,
    RbsicAllowanceRow,
    RecognitionConfig,
    SsicFaceAllowanceRow,
    SsicOdIdAllowanceRow,
    SsicSlotAllowanceRow,
    TierRule,
)
from app.paths import get_default_config_path, get_user_config_path


DEFAULT_FULL_GRIND_UNITS: List[str] = [
    "A01", "B02", "B05", "G01", "G04", "G22", "G34", "K08", "K147", "Y25",
    "DX083", "DX001-备货", "F83", "F23", "DX886-04", "C33", "C34", "C47",
    "C43", "C20-BT", "C20-HX", "C67", "C69", "C01", "C65", "Y44", "Y180",
    "Y157", "Y142", "Y220", "Y221", "Y223", "L04", "L69", "E45", "F74",
    "F87", "Y93", "E106", "E103", "E111", "E10", "M19", "K14",
]


def build_default_materials() -> List[MaterialSpec]:
    """根据 Q/DX04-38-2025 收缩比标准及机加工常用材料构建材料库。"""
    return [
        MaterialSpec(
            name="RBSiC",
            category="陶瓷",
            finished_density=3.05,
            pressed_density=2.60,
            price_per_kg=195.0,
            difficulty_factor=1.00,
            loss_rate=0.06,
            shrink_od=1.002,
            shrink_id=1.002,
            shrink_h=1.004,
            iso_shrink_od=1.002,
            iso_shrink_id=1.002,
            iso_shrink_h=1.004,
            slot_width_shrink=1.002,
            slot_dist_shrink=1.002,
            notes="反应烧结碳化硅（Q/DX04-38-2025）",
        ),
        MaterialSpec(
            name="DX101A",
            category="陶瓷",
            finished_density=3.05,
            pressed_density=2.60,
            price_per_kg=225.0,
            difficulty_factor=1.05,
            loss_rate=0.07,
            shrink_od=1.000,
            shrink_id=1.000,
            shrink_h=1.000,
            iso_shrink_od=1.000,
            iso_shrink_id=1.000,
            iso_shrink_h=1.000,
            slot_width_shrink=1.000,
            slot_dist_shrink=0.9993,
            notes="退火胀大万分之七，内外径不乘收缩比，槽距/孔距*0.9993",
        ),
        MaterialSpec(
            name="SSiC(双向压常规)",
            category="陶瓷",
            finished_density=3.11,
            pressed_density=1.93,
            price_per_kg=290.0,
            difficulty_factor=1.22,
            loss_rate=0.10,
            shrink_od=1.200,
            shrink_id=1.195,
            shrink_h=1.220,
            iso_shrink_od=1.188,
            iso_shrink_id=1.181,
            iso_shrink_h=1.200,
            slot_width_shrink=1.200,
            slot_dist_shrink=0.0,
            notes="无压烧结碳化硅（常规压制密度 1.92-1.94 g/cm³）",
        ),
        MaterialSpec(
            name="SSiC(双向压高密度1.97-1.99)",
            category="陶瓷",
            finished_density=3.11,
            pressed_density=1.98,
            price_per_kg=315.0,
            difficulty_factor=1.28,
            loss_rate=0.10,
            shrink_od=1.190,
            shrink_id=1.186,
            shrink_h=1.200,
            iso_shrink_od=1.188,
            iso_shrink_id=1.181,
            iso_shrink_h=1.200,
            slot_width_shrink=1.200,
            slot_dist_shrink=0.0,
            notes="无压烧结高密度（压制密度 1.97-1.99 g/cm³）",
        ),
        MaterialSpec(
            name="SSiC(等静压)",
            category="陶瓷",
            finished_density=3.11,
            pressed_density=1.95,
            price_per_kg=310.0,
            difficulty_factor=1.25,
            loss_rate=0.10,
            shrink_od=1.188,
            shrink_id=1.181,
            shrink_h=1.200,
            iso_shrink_od=1.188,
            iso_shrink_id=1.181,
            iso_shrink_h=1.200,
            slot_width_shrink=1.200,
            slot_dist_shrink=0.0,
            force_isostatic=True,
            notes="无压烧结等静压（OD>=120 或 H>=30 默认采用）",
        ),
        MaterialSpec(
            name="SSiC+P",
            category="陶瓷",
            finished_density=3.10,
            pressed_density=1.95,
            price_per_kg=340.0,
            difficulty_factor=1.30,
            loss_rate=0.11,
            shrink_od=1.187,
            shrink_id=1.187,
            shrink_h=1.210,
            iso_shrink_od=1.185,
            iso_shrink_id=1.180,
            iso_shrink_h=1.200,
            slot_width_shrink=1.200,
            slot_dist_shrink=0.0,
            notes="SSIC+P（含孔隙/润滑改进）",
        ),
        MaterialSpec(
            name="SSiC+G+P",
            category="陶瓷",
            finished_density=2.95,
            pressed_density=1.96,
            price_per_kg=380.0,
            difficulty_factor=1.35,
            loss_rate=0.12,
            shrink_od=1.170,
            shrink_id=1.145,
            shrink_h=1.156,
            iso_shrink_od=1.170,
            iso_shrink_id=1.145,
            iso_shrink_h=1.156,
            slot_width_shrink=1.200,
            slot_dist_shrink=0.0,
            extra_od_id_allowance=0.5,
            force_isostatic=True,
            notes="SSIC+G+P 等静压，内外圆余量额外 +0.5mm",
        ),
        MaterialSpec(
            name="SSiC+G(DX202 10%G)",
            category="陶瓷",
            finished_density=2.92,
            pressed_density=1.96,
            price_per_kg=360.0,
            difficulty_factor=1.32,
            loss_rate=0.12,
            shrink_od=1.166,
            shrink_id=1.166,
            shrink_h=1.191,
            iso_shrink_od=1.166,
            iso_shrink_id=1.166,
            iso_shrink_h=1.191,
            slot_width_shrink=1.200,
            slot_dist_shrink=0.0,
            extra_od_id_allowance=0.5,
            force_isostatic=True,
            notes="DX202 (0#粉, 10%G) 等静压，内外圆余量+0.5mm",
        ),
        MaterialSpec(
            name="SSiC+G(DX202A 5%G)",
            category="陶瓷",
            finished_density=2.98,
            pressed_density=1.96,
            price_per_kg=350.0,
            difficulty_factor=1.30,
            loss_rate=0.11,
            shrink_od=1.175,
            shrink_id=1.170,
            shrink_h=1.191,
            iso_shrink_od=1.175,
            iso_shrink_id=1.170,
            iso_shrink_h=1.191,
            slot_width_shrink=1.200,
            slot_dist_shrink=0.0,
            extra_od_id_allowance=0.5,
            force_isostatic=True,
            notes="DX202A (5%G) 等静压，内外圆余量+0.5mm",
        ),
        MaterialSpec(
            name="SSiC+G(DX202B 10%G)",
            category="陶瓷",
            finished_density=2.92,
            pressed_density=1.96,
            price_per_kg=360.0,
            difficulty_factor=1.32,
            loss_rate=0.12,
            shrink_od=1.165,
            shrink_id=1.165,
            shrink_h=1.191,
            iso_shrink_od=1.165,
            iso_shrink_id=1.165,
            iso_shrink_h=1.191,
            slot_width_shrink=1.200,
            slot_dist_shrink=0.0,
            extra_od_id_allowance=0.5,
            force_isostatic=True,
            notes="DX202B (10%G) 等静压，内外圆余量+0.5mm",
        ),
        MaterialSpec(
            name="SSiC+G(DX202C 15%G)",
            category="陶瓷",
            finished_density=2.86,
            pressed_density=1.95,
            price_per_kg=375.0,
            difficulty_factor=1.34,
            loss_rate=0.12,
            shrink_od=1.155,
            shrink_id=1.150,
            shrink_h=1.191,
            iso_shrink_od=1.155,
            iso_shrink_id=1.150,
            iso_shrink_h=1.191,
            slot_width_shrink=1.200,
            slot_dist_shrink=0.0,
            extra_od_id_allowance=0.5,
            force_isostatic=True,
            notes="DX202C (15%G) 等静压，内外圆余量+0.5mm",
        ),
        MaterialSpec(
            name="SSiC+G(DX202D 20%G)",
            category="陶瓷",
            finished_density=2.80,
            pressed_density=1.94,
            price_per_kg=390.0,
            difficulty_factor=1.36,
            loss_rate=0.13,
            shrink_od=1.153,
            shrink_id=1.145,
            shrink_h=1.191,
            iso_shrink_od=1.153,
            iso_shrink_id=1.145,
            iso_shrink_h=1.191,
            slot_width_shrink=1.200,
            slot_dist_shrink=0.0,
            extra_od_id_allowance=0.5,
            force_isostatic=True,
            notes="DX202D (20%G) 等静压，内外圆余量+0.5mm",
        ),
        MaterialSpec(
            name="硬质合金YG6",
            category="硬质合金",
            finished_density=14.9,
            pressed_density=9.2,
            price_per_kg=520.0,
            difficulty_factor=1.45,
            loss_rate=0.05,
            shrink_od=1.22,
            shrink_id=1.22,
            shrink_h=1.22,
            iso_shrink_od=1.22,
            iso_shrink_id=1.22,
            iso_shrink_h=1.22,
            slot_width_shrink=1.22,
            slot_dist_shrink=1.22,
            notes="可扩展硬质合金对比报价",
        ),
        MaterialSpec(
            name="304不锈钢",
            category="金属",
            finished_density=7.93,
            pressed_density=7.93,
            price_per_kg=32.0,
            difficulty_factor=0.75,
            loss_rate=0.03,
            shrink_od=1.0,
            shrink_id=1.0,
            shrink_h=1.0,
            iso_shrink_od=1.0,
            iso_shrink_id=1.0,
            iso_shrink_h=1.0,
            slot_width_shrink=1.0,
            slot_dist_shrink=1.0,
            notes="通用金属机加工件",
        ),
        MaterialSpec(
            name="316L不锈钢",
            category="金属",
            finished_density=7.98,
            pressed_density=7.98,
            price_per_kg=46.0,
            difficulty_factor=0.82,
            loss_rate=0.03,
            shrink_od=1.0,
            shrink_id=1.0,
            shrink_h=1.0,
            iso_shrink_od=1.0,
            iso_shrink_id=1.0,
            iso_shrink_h=1.0,
            slot_width_shrink=1.0,
            slot_dist_shrink=1.0,
            notes="耐腐蚀不锈钢件",
        ),
    ]


def build_default_rbsic_allowances() -> List[RbsicAllowanceRow]:
    """Q/DX04-39-2025 反应烧结碳化硅(RBSiC/DX101A)留磨加工余量标准（13档）。"""
    rows = [
        (0, 50, 0.4, 0.5, 0.6),
        (50, 100, 0.5, 0.5, 0.6),
        (100, 150, 0.6, 0.6, 0.7),
        (150, 200, 0.7, 0.6, 0.7),
        (200, 250, 0.8, 0.8, 0.9),
        (250, 300, 0.9, 0.8, 0.9),
        (300, 350, 1.0, 1.0, 1.1),
        (350, 400, 1.1, 1.0, 1.1),
        (400, 450, 1.2, 1.2, 1.3),
        (450, 500, 1.4, 1.2, 1.3),
        (500, 550, 1.6, 1.4, 1.5),
        (550, 600, 1.8, 1.4, 1.5),
        (600, 99999, 2.0, 1.6, 1.7),
    ]
    return [RbsicAllowanceRow(d_min=a, d_max=b, od_id_allowance=c, h_le30_allowance=d, h_gt30_allowance=e) for a, b, c, d, e in rows]


def build_default_ssic_od_id_allowances() -> List[SsicOdIdAllowanceRow]:
    """Q/DX04-40-2025 无压烧结碳化硅(SSiC)内外径留磨余量标准（13档）。"""
    rows = [
        (0, 30, 0.6, "+0.1"),
        (30, 50, 1.0, "±0.2"),
        (50, 80, 1.2, "±0.2"),
        (80, 120, 1.5, "±0.3"),
        (120, 180, 2.0, "±0.4"),
        (180, 250, 2.5, "±0.5"),
        (250, 300, 3.0, "±0.8"),
        (300, 350, 3.5, "±1"),
        (350, 400, 4.0, "±2"),
        (400, 450, 4.5, "±2"),
        (450, 500, 5.0, "±2"),
        (500, 550, 5.5, "±2.5"),
        (550, 99999, 6.0, "±2.5"),
    ]
    return [SsicOdIdAllowanceRow(d_min=a, d_max=b, od_id_allowance=c, tol_note=t) for a, b, c, t in rows]


def build_default_ssic_face_allowances() -> List[SsicFaceAllowanceRow]:
    """Q/DX04-40-2025 无压烧结碳化硅(SSiC)端面留磨余量标准。"""
    rows = [
        (0, 120, 0, 30, 0.5, 1.0, 0.8),
        (0, 120, 30, 90, 1.0, 2.0, 1.6),
        (0, 120, 90, 150, 1.25, 2.5, 2.0),
        (120, 180, 0, 30, 0.75, 1.5, 1.2),
        (120, 180, 30, 100, 1.0, 2.0, 1.6),
        (180, 250, 0, 99999, 1.0, 2.0, 1.6),
        (250, 300, 0, 99999, 1.0, 2.0, 1.6),
        (300, 350, 0, 99999, 1.25, 2.5, 2.5),
        (350, 400, 0, 99999, 1.5, 3.0, 3.0),
        (400, 450, 0, 99999, 1.5, 3.0, 3.0),
        (450, 500, 0, 99999, 2.0, 4.0, 4.0),
        (500, 550, 0, 99999, 2.5, 5.0, 5.0),
        (550, 99999, 0, 99999, 3.0, 5.0, 5.0),
    ]
    return [
        SsicFaceAllowanceRow(
            d_min=a, d_max=b, h_min=c, h_max=d,
            single_face=e, double_thin_wall=f, double_thick_wall=g,
        )
        for a, b, c, d, e, f, g in rows
    ]


def build_default_ssic_slot_allowances() -> List[SsicSlotAllowanceRow]:
    """Q/DX04-43-2025 SSiC 产品槽铣后磨留余量标准。"""
    rows = [
        (0, 100, 0.6, 0.3, 0.3),
        (100, 200, 0.8, 0.5, 0.3),
        (200, 300, 1.0, 0.5, 0.3),
        (300, 400, 1.5, 0.8, 0.4),
        (400, 99999, 2.0, 1.0, 0.5),
    ]
    return [SsicSlotAllowanceRow(d_min=a, d_max=b, slot_width=c, slot_dist_single=d, slot_depth=e) for a, b, c, d, e in rows]


def build_default_pricing() -> PricingConfig:
    """构建默认报价系数体系。"""
    return PricingConfig(
        dim_tol_tiers=[
            TierRule(label="超高精级 (<=0.01mm)", threshold=0.01, factor=1.35, extra_fee=8.0),
            TierRule(label="精密级 (<=0.03mm)", threshold=0.03, factor=1.20, extra_fee=3.0),
            TierRule(label="高精度级 (<=0.05mm)", threshold=0.05, factor=1.10, extra_fee=0.0),
            TierRule(label="常规级 (<=0.10mm)", threshold=0.10, factor=1.00, extra_fee=0.0),
            TierRule(label="宽松级 (>0.10mm)", threshold=99999.0, factor=0.95, extra_fee=0.0),
        ],
        geom_tol_tiers=[
            TierRule(label="极严跳动/同轴 (<=0.01mm)", threshold=0.01, factor=1.25, extra_fee=6.0),
            TierRule(label="严控形位 (<=0.03mm)", threshold=0.03, factor=1.12, extra_fee=2.0),
            TierRule(label="常规形位 (<=0.05mm)", threshold=0.05, factor=1.05, extra_fee=0.0),
            TierRule(label="一般/未注 (>0.05mm)", threshold=99999.0, factor=1.00, extra_fee=0.0),
        ],
        ra_tiers=[
            TierRule(label="镜面抛光 Ra<=0.1", threshold=0.1, factor=1.25, extra_fee=5.0),
            TierRule(label="超精磨 Ra<=0.4", threshold=0.4, factor=1.15, extra_fee=2.0),
            TierRule(label="精磨 Ra<=0.8", threshold=0.8, factor=1.08, extra_fee=0.0),
            TierRule(label="常规磨 Ra<=1.6", threshold=1.6, factor=1.00, extra_fee=0.0),
            TierRule(label="粗加工 Ra>1.6", threshold=99999.0, factor=0.95, extra_fee=0.0),
        ],
        qty_tiers=[
            TierRule(label="打样/极小批 (<10件)", threshold=1, factor=1.40, extra_fee=0.0),
            TierRule(label="小批量 (10-49件)", threshold=10, factor=1.15, extra_fee=0.0),
            TierRule(label="标准批 (50-199件)", threshold=50, factor=1.00, extra_fee=0.0),
            TierRule(label="中大批量 (200-999件)", threshold=200, factor=0.90, extra_fee=0.0),
            TierRule(label="大宗长协 (>=1000件)", threshold=1000, factor=0.82, extra_fee=0.0),
        ],
    )


def create_default_config() -> AppConfig:
    """生成完整的出厂默认系统配置。"""
    return AppConfig(
        materials=build_default_materials(),
        rbsic_allowances=build_default_rbsic_allowances(),
        ssic_od_id_allowances=build_default_ssic_od_id_allowances(),
        ssic_face_allowances=build_default_ssic_face_allowances(),
        ssic_slot_allowances=build_default_ssic_slot_allowances(),
        full_grind_units=list(DEFAULT_FULL_GRIND_UNITS),
        pricing=build_default_pricing(),
        recognition=RecognitionConfig(),
        process_rules=ProcessRuleConfig(),
    )


def ensure_default_config_backup() -> AppConfig:
    """确保 default_config.json 存在并返回出厂默认配置。"""
    default_cfg = create_default_config()
    default_path = get_default_config_path()
    if not default_path.exists():
        default_path.write_text(json.dumps(default_cfg.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    return default_cfg


def load_app_config(path: Path | None = None) -> AppConfig:
    """加载用户自定义配置；不存在时回退至出厂默认配置。"""
    ensure_default_config_backup()
    target = path or get_user_config_path()
    if target.exists():
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            return AppConfig.from_dict(data)
        except Exception:
            pass
    return create_default_config()


def save_app_config(cfg: AppConfig, path: Path | None = None) -> Path:
    """保存用户自定义配置到磁盘。"""
    target = path or get_user_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(cfg.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    return target
