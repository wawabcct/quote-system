"""解析器回归测试（对照附件样例的 17 项）。"""
import pytest

from src.parser import parse_numeric, parse_dimensions, parse_gdt, split_parenthetical
from src.models import TextLine


def line(text, x=0, y=0, w=100, h=30, score=1.0):
    return TextLine(text=text, x0=x, y0=y, x1=x + w, y1=y + h, score=score)


@pytest.mark.parametrize(
    "raw,nominal,up,low",
    [
        ("60±0.2", 60.0, 0.2, -0.2),
        ("60+/-0.2", 60.0, 0.2, -0.2),
        ("φ105+0.035/0", 105.0, 0.035, 0.0),
        ("φ127 0/-0.035", 127.0, 0.0, -0.035),
        ("127-0.035", 127.0, None, -0.035),
        ("19.84+0.08/0", 19.84, 0.08, 0.0),
        ("3.18±0.06", 3.18, 0.06, -0.06),
        ("4.75±0.06", 4.75, 0.06, -0.06),
    ],
)
def test_parse_numeric_tolerance(raw, nominal, up, low):
    p = parse_numeric(raw)
    assert p is not None
    assert p["nominal"] == pytest.approx(nominal)
    assert p["upper"] == pytest.approx(up) if up is not None else p["upper"] is None
    assert p["lower"] == pytest.approx(low) if low is not None else p["lower"] is None


def test_types():
    assert parse_numeric("φ136.14±0.02")["kind"] == "直径"
    assert parse_numeric("R4")["kind"] == "圆角半径"
    assert parse_numeric("R1")["nominal"] == 1.0
    assert parse_numeric("C0.6")["kind"] == "倒角"
    assert parse_numeric("15°")["kind"] == "角度"
    assert parse_numeric("3.2")["nominal"] == 3.2
    assert parse_numeric("0.4")["nominal"] == 0.4


def test_reject_noise():
    assert parse_numeric("9100K1361130190") is None
    assert parse_numeric("136.14*113.49*19.84") is None
    assert parse_numeric("3条光带") is None
    assert parse_numeric("9225 87402528") is None
    assert parse_numeric("800+") is None


def test_split_parenthetical():
    main, inner = split_parenthetical("4.19±0.06（车3.6+0.1）")
    assert main == "4.19±0.06"
    assert inner == ["车3.6+0.1"]


def test_process_dimension():
    items = parse_dimensions([line("(车φ136.7+0.1)")])
    assert len(items) == 1
    assert items[0].is_process is True
    assert items[0].feature_type == "工艺尺寸"


def test_sample_17_items_core():
    """样例图纸的核心标注（含 φ、±、堆叠公差、形位公差）。"""
    texts = [
        "φ127 0/-0.035", "φ105+0.035/0", "60±0.2", "3", "3", "R4", "R4",
        "R1", "R1", "0.02 B", "0.02 A", "0.4", "3.2", "1.6", "3.2",
    ]
    lines = [line(t, x=i * 120, y=i * 40) for i, t in enumerate(texts)]
    items = parse_dimensions(lines)
    values = {round(it.nominal, 3) for it in items if it.nominal is not None}
    assert 127.0 in values and 105.0 in values and 60.0 in values
    assert sum(1 for it in items if it.feature_type == "圆角半径") == 4
    assert any(it.feature_type == "形位公差" for it in items)


def test_gdt():
    g = parse_gdt("∥0.05A")
    assert g and g["value"] == 0.05 and g["datum"] == "A"
    g2 = parse_gdt("0.02 B")
    assert g2 and g2["datum"] == "B"
