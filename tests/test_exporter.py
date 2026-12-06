from openpyxl import load_workbook

from src.exporter import DATA_START_ROW, HEADER_ROW, export_quote
from src.models import DrawingResult

CFG = {
    "materials": {
        "materials": {
            "RBSIC": {
                "label": "反应烧结碳化硅",
                "density_g_cm3": 3.05,
                "price_per_kg": 30.0,
            }
        },
        "default_material": "RBSIC",
    },
    "pricing": {
        "precision_coeff": [
            {"grade": 11, "coeff": 1.0},
            {"grade": 7, "coeff": 1.5},
        ],
        "default_grade": 11,
        "fixed_fee_per_piece": 0.5,
        "min_unit_price": 0.0,
        "round_digits": 2,
    },
}


def _sample() -> DrawingResult:
    return DrawingResult(
        file="sample.jpg",
        drawing_no="D-001",
        part_no="P-001",
        model="M-001",
        material="RBSIC",
        material_key="RBSIC",
        od=100.0,
        id=50.0,
        height=20.0,
        density=3.05,
        price_per_kg=30.0,
        coeff=1.5,
        weight_g=100.0,
        material_cost=3.0,
        unit_price=5.0,
        tightest_tol=0.02,
        it_grade=7,
        status="ok",
    )


def test_quote_sheet_uses_formulas(tmp_path):
    out = export_quote([_sample()], tmp_path / "quote.xlsx", CFG)
    ws = load_workbook(out)["报价单"]

    assert ws.cell(row=HEADER_ROW, column=11).value == "体积cm³"
    row = DATA_START_ROW
    # 体积 / 重量 / 材料成本 / 单价 必须是公式
    for col in ("K", "M", "O", "S"):
        value = ws[f"{col}{row}"].value
        assert isinstance(value, str) and value.startswith("="), f"{col}{row}={value!r}"

    # 公式需要的参数都必须在同一行可见
    assert ws[f"L{row}"].value == 3.05
    assert ws[f"N{row}"].value == 30.0
    assert ws[f"R{row}"].value == 1.5
    assert ws[f"G{row}"].value == 100.0
    assert ws[f"H{row}"].value == 50.0
    assert ws[f"I{row}"].value == 20.0

    # 合计行也是公式
    assert str(ws[f"S{row + 1}"].value).startswith("=SUM(")
    assert str(ws[f"O{row + 1}"].value).startswith("=SUM(")


def test_parameter_sheet_lists_inputs(tmp_path):
    out = export_quote([_sample()], tmp_path / "quote.xlsx", CFG)
    ws = load_workbook(out)["参数说明"]
    rows = [[c.value for c in row] for row in ws.iter_rows()]
    text = "\n".join(str(v) for row in rows for v in row if v is not None)
    assert "RBSIC" in text
    assert "IT7" in text

    material = next(row for row in rows if row and row[0] == "RBSIC")
    assert float(material[2]) == 3.05
    assert float(material[3]) == 30.0
