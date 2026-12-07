"""材质兜底识别与未识别计价。"""
from src.material import (
    UNKNOWN_STATUS,
    build_aliases,
    material_warning,
    resolve_material,
    resolve_material_with_fallback,
    strip_material_warnings,
    strip_unrecognized_warning,
)
from src.models import DrawingResult
from src.pricing import apply_pricing, get_material

MATS = {
    "materials": {
        "RBSIC": {
            "label": "反应烧结",
            "aliases": ["RBSIC", "RBSiC", "RBSC", "反应烧结"],
            "density_g_cm3": 3.05,
            "price_per_kg": 30.0,
        },
        "SSIC": {
            "label": "无压烧结",
            "aliases": ["SSIC", "SSiC", "无压烧结"],
            "density_g_cm3": 3.15,
            "price_per_kg": 40.0,
        },
        "SSIC_G": {
            "label": "含碳",
            "aliases": ["SSIC+G", "SSiC+G", "SSICG"],
            "density_g_cm3": 3.12,
            "price_per_kg": 45.0,
        },
    },
    "default_material": "RBSIC",
}

PRICING = {
    "precision_coeff": [{"grade": 11, "coeff": 1.0}],
    "default_grade": 11,
    "fixed_fee_per_piece": 0.5,
    "min_unit_price": 0.0,
    "round_digits": 2,
}


def _aliases():
    return build_aliases(MATS, {"RBSIC": ["RBSIC"], "SSIC": ["SSIC"], "SSIC_G": ["SSIC+G"]})


def test_longest_alias_wins():
    aliases = _aliases()
    assert resolve_material("材质 SSIC+G", aliases) == "SSIC_G"
    assert resolve_material("材质 SSIC", aliases) == "SSIC"


def test_drawing_text_has_priority():
    key, source = resolve_material_with_fallback(
        "材质 RBSIC", "part SSIC.jpg", "SSIC", _aliases()
    )
    assert (key, source) == ("RBSIC", "drawing")


def test_filename_fallback():
    key, source = resolve_material_with_fallback(
        "", "D-1877-551-D半成品 高密度 SSIC", "other", _aliases()
    )
    assert (key, source) == ("SSIC", "filename")
    assert "文件名" in material_warning(source, key)


def test_folder_fallback():
    key, source = resolve_material_with_fallback(
        "", "drawing-01", "SSIC-图纸", _aliases()
    )
    assert (key, source) == ("SSIC", "folder")
    assert "文件夹" in material_warning(source, key)


def test_no_material_anywhere():
    key, source = resolve_material_with_fallback(
        "", "drawing-01", "图纸", _aliases()
    )
    assert (key, source) == ("", "none")


def test_get_material_does_not_fall_back_to_default():
    assert get_material(MATS, "")["key"] == ""
    assert "density_g_cm3" not in get_material(MATS, "")
    assert get_material(MATS, "UNKNOWN")["key"] == ""


def test_unrecognized_material_prices_zero():
    result = DrawingResult(
        file="x.jpg", od=100.0, id=50.0, height=20.0,
        material_key="", warnings=[],
    )
    apply_pricing(result, [], MATS, PRICING)
    assert result.material_key == ""
    assert result.density is None
    assert result.price_per_kg is None
    assert result.weight_g is None
    assert result.material_cost is None
    assert result.unit_price == 0.0
    assert result.status == UNKNOWN_STATUS


def test_manual_material_is_priced():
    result = DrawingResult(
        file="x.jpg", od=100.0, id=50.0, height=20.0,
        material_key="SSIC", warnings=[],
    )
    apply_pricing(result, [], MATS, PRICING)
    assert result.density == 3.15
    assert result.price_per_kg == 40.0
    assert result.material_cost is not None
    assert result.unit_price > 0


def test_strip_material_warnings():
    warnings = [
        "未识别到材质，请人工选择材质后报价（当前单价按 0 计）",
        "图纸未标注材质，已按文件名推断为 SSIC，请核对",
        "外径不大于内径，请复核规格",
    ]
    assert strip_material_warnings(warnings) == ["外径不大于内径，请复核规格"]


def test_strip_unrecognized_warning_keeps_inferred_note():
    warnings = [
        "未识别到材质，请人工选择材质后报价（当前单价按 0 计）",
        "图纸未标注材质，已按文件名推断为 SSIC，请核对",
        "外径不大于内径，请复核规格",
    ]
    assert strip_unrecognized_warning(warnings) == [
        "图纸未标注材质，已按文件名推断为 SSIC，请核对",
        "外径不大于内径，请复核规格",
    ]
