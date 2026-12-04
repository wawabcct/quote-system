"""规格估算与人工修正持久化测试。"""
import pytest

from src.models import DimensionItem
from src.spec_estimate import estimate_ring


def item(nominal, kind="线性尺寸", tol=None, process=False, gdt=False):
    return DimensionItem(
        seq=0, raw=str(nominal), feature_type=kind, nominal=nominal,
        tolerance=tol, is_process=process, is_gdt=gdt,
    )


def test_estimate_ring_basic():
    items = [
        item(368.3), item(353.5), item(347.7), item(338.0), item(325.3),
        item(21.0), item(8.0), item(4.65), item(6.5, "圆角半径"),
        item(0.05, "形位公差", gdt=True),
    ]
    od, id_, h = estimate_ring(items)
    assert od == pytest.approx(368.3)
    assert id_ == pytest.approx(325.3)
    assert h == pytest.approx(21.0)


def test_estimate_ring_small():
    items = [item(98.43), item(82.75), item(72.36), item(43.66), item(15.98, process=True)]
    od, id_, h = estimate_ring(items)
    assert od == pytest.approx(98.43)
    assert id_ == pytest.approx(72.36)
    assert h == pytest.approx(15.98)


def test_estimate_ring_missing():
    assert estimate_ring([]) is None
    assert estimate_ring([item(10.0)]) is None
