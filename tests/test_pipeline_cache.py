"""缓存命中时也必须按当前参数重新计价。"""
import json

from src.models import DrawingResult
from src import pipeline


def _cfg(price=30.0, fee=0.0):
    return {
        "materials": {
            "materials": {"RBSIC": {"density_g_cm3": 3.05, "price_per_kg": price}},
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
