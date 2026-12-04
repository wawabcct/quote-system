"""几何与报价计算测试。"""
import pytest

from src.geometry import ring_volume_cm3, weight_g
from src.precision import it_grade
from src.pricing import coeff_for_grade


def test_ring_volume():
    # H-4375-200: 136.14 × 113.49 × 19.84
    v = ring_volume_cm3(136.14, 113.49, 19.84)
    assert v == pytest.approx(88.1, abs=0.2)
    assert weight_g(v, 3.05) == pytest.approx(268.7, abs=1.0)


def test_ring_invalid():
    assert ring_volume_cm3(100, 120, 10) is None
    assert ring_volume_cm3(None, 100, 10) is None


def test_it_grade():
    # 136mm 上 0.04mm 公差带 ≈ IT7
    assert it_grade(136.14, 0.04) == 7
    # 60mm 上 0.4mm 公差带 ≈ IT13
    assert it_grade(60, 0.4) == 13


def test_coeff():
    cfg = {"precision_coeff": [{"grade": 7, "coeff": 1.5}, {"grade": 11, "coeff": 1.0}], "default_grade": 11}
    assert coeff_for_grade(7, cfg) == 1.5
    assert coeff_for_grade(None, cfg) == 1.0
    assert coeff_for_grade(6, cfg) == 1.5
