"""缓存命中时也必须按当前参数重新计价。"""
import json

from src.models import DrawingResult
from src import pipeline


def _cfg(price=30.0, fee=0.0):
    return {
        "materials": {
            "materials": {
                "RBSIC": {"density_g_cm3": 3.05, "price_per_kg": price},
                "SSIC": {"density_g_cm3": 3.15, "price_per_kg": 40.0},
            },
            "default_material": "RBSIC",
        },
        "pricing": {
            "precision_coeff": [{"grade": 11, "coeff": 1.0}],
            "default_grade": 11,
            "fixed_fee_per_piece": fee,
            "min_unit_price": 0.0,
            "round_digits": 2,
        },
        "drawing": {},
    }


def test_cache_hit_reprices_with_current_params(tmp_path, monkeypatch):
    img = tmp_path / "part.jpg"
    img.write_bytes(b"fake-image")

    monkeypatch.setattr(pipeline, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(pipeline.overrides, "get", lambda name: {})

    result_file, lines_file = pipeline._cache_paths(pipeline._cache_key(img))
    lines_file.write_text("[]", encoding="utf-8")
    cached = DrawingResult(
        file=str(img),
        material="RBSIC",
        material_key="RBSIC",
        od=100.0,
        id=50.0,
        height=20.0,
        volume_cm3=117.81,
        weight_g=359.32,
        density=3.05,
        price_per_kg=30.0,
        material_cost=10.78,
        coeff=1.0,
        unit_price=10.78,
        it_grade=11,
        status="ok",
    )
    result_file.write_text(json.dumps(cached.to_dict(), ensure_ascii=False), encoding="utf-8")

    out = pipeline.process_drawing(img, _cfg(price=99.0, fee=5.0), use_cache=True)

    # 体积/密度不变，单价改成 99、附加费 5 后必须立即生效
    assert out.price_per_kg == 99.0
    assert out.material_cost == round(out.weight_g / 1000 * 99.0, 2)
    assert out.unit_price == round(out.material_cost + 5.0, 2)


def test_cache_hit_recovers_material_from_filename(tmp_path, monkeypatch):
    img = tmp_path / "D-1877-551-D半成品 高密度 SSIC.jpg"
    img.write_bytes(b"fake-image")

    monkeypatch.setattr(pipeline, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(pipeline.overrides, "get", lambda name: {})

    result_file, lines_file = pipeline._cache_paths(pipeline._cache_key(img))
    lines_file.write_text("[]", encoding="utf-8")
    # 旧缓存：图纸文字没有材质，material_key 被旧逻辑写成了默认 RBSIC
    cached = DrawingResult(
        file=str(img), material="", material_key="RBSIC",
        od=100.0, id=50.0, height=20.0,
    )
    result_file.write_text(json.dumps(cached.to_dict(), ensure_ascii=False), encoding="utf-8")

    out = pipeline.process_drawing(img, _cfg(), use_cache=True)

    assert out.material_key == "SSIC"
    assert out.material_source == "filename"
    assert out.price_per_kg == 40.0
    assert any("文件名" in w for w in out.warnings)


def test_cache_hit_unknown_material_prices_zero(tmp_path, monkeypatch):
    img = tmp_path / "drawing-01.jpg"
    img.write_bytes(b"fake-image")

    monkeypatch.setattr(pipeline, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(pipeline.overrides, "get", lambda name: {})

    result_file, lines_file = pipeline._cache_paths(pipeline._cache_key(img))
    lines_file.write_text("[]", encoding="utf-8")
    cached = DrawingResult(
        file=str(img), material="", material_key="RBSIC",
        od=100.0, id=50.0, height=20.0,
    )
    result_file.write_text(json.dumps(cached.to_dict(), ensure_ascii=False), encoding="utf-8")

    out = pipeline.process_drawing(img, _cfg(), use_cache=True)

    assert out.material_key == ""
    assert out.material_source == "none"
    assert out.unit_price == 0.0
    assert out.status == "未识别材质"


def test_legacy_override_conflicting_with_filename_is_ignored(tmp_path, monkeypatch):
    """旧版 overrides 会把默认 RBSIC 写进去，不能覆盖文件名里的 SSIC。"""
    img = tmp_path / "D-1877-551-D SSIC.jpg"
    img.write_bytes(b"fake-image")

    monkeypatch.setattr(pipeline, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(
        pipeline.overrides, "get",
        lambda name: {"material_key": "RBSIC"},
    )

    result_file, lines_file = pipeline._cache_paths(pipeline._cache_key(img))
    lines_file.write_text("[]", encoding="utf-8")
    cached = DrawingResult(
        file=str(img), material="", material_key="RBSIC",
        od=100.0, id=50.0, height=20.0,
    )
    result_file.write_text(json.dumps(cached.to_dict(), ensure_ascii=False), encoding="utf-8")

    out = pipeline.process_drawing(img, _cfg(), use_cache=True)

    assert out.material_key == "SSIC"
    assert out.material_source == "filename"


def test_new_manual_override_wins(tmp_path, monkeypatch):
    img = tmp_path / "D-1877-551-D SSIC.jpg"
    img.write_bytes(b"fake-image")

    monkeypatch.setattr(pipeline, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(
        pipeline.overrides, "get",
        lambda name: {"material_key": "RBSIC", "material_source": "manual"},
    )

    result_file, lines_file = pipeline._cache_paths(pipeline._cache_key(img))
    lines_file.write_text("[]", encoding="utf-8")
    cached = DrawingResult(
        file=str(img), material="", material_key="SSIC",
        od=100.0, id=50.0, height=20.0,
    )
    result_file.write_text(json.dumps(cached.to_dict(), ensure_ascii=False), encoding="utf-8")

    out = pipeline.process_drawing(img, _cfg(), use_cache=True)

    assert out.material_key == "RBSIC"
    assert out.material_source == "manual"


def test_legacy_override_kept_when_no_hint(tmp_path, monkeypatch):
    img = tmp_path / "drawing-01.jpg"
    img.write_bytes(b"fake-image")

    monkeypatch.setattr(pipeline, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(
        pipeline.overrides, "get",
        lambda name: {"material_key": "RBSIC"},
    )

    result_file, lines_file = pipeline._cache_paths(pipeline._cache_key(img))
    lines_file.write_text("[]", encoding="utf-8")
    cached = DrawingResult(
        file=str(img), material="", material_key="RBSIC",
        od=100.0, id=50.0, height=20.0,
    )
    result_file.write_text(json.dumps(cached.to_dict(), ensure_ascii=False), encoding="utf-8")

    out = pipeline.process_drawing(img, _cfg(), use_cache=True)

    assert out.material_key == "RBSIC"
    assert out.material_source == "manual"
