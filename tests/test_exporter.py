from openpyxl import load_workbook

from src.exporter import (
    DATA_START_ROW,
    HEADER_ROW,
    QUOTE_HEADERS,
    export_quote,
)
from src.material import UNRECOGNIZED, UNKNOWN_STATUS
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


def _unknown() -> DrawingResult:
    return DrawingResult(
        file="unknown.jpg",
        drawing_no="D-999",
        od=100.0,
        id=50.0,
        height=20.0,
        material_key="",
        coeff=1.0,
        material_cost=None,
        unit_price=0.0,
        status=UNKNOWN_STATUS,
        warnings=["未识别到材质，请人工选择材质后报价（当前单价按 0 计）"],
    )


def test_quote_sheet_uses_formulas(tmp_path):
    out = export_quote([_sample()], tmp_path / "quote.xlsx", CFG)
    ws = load_workbook(out)["报价单"]

    assert ws.cell(row=HEADER_ROW, column=11).value == "体积cm³"
    row = DATA_START_ROW
    # 体积 / 密度 / 重量 / 材料单价 / 材料成本 / 单价 必须是公式
    for col in ("K", "L", "M", "N", "O", "S"):
        value = ws[f"{col}{row}"].value
        assert isinstance(value, str) and value.startswith("="), f"{col}{row}={value!r}"

    # 密度 / 材料单价按材质查表
    assert "VLOOKUP" in ws[f"L{row}"].value
    assert "VLOOKUP" in ws[f"N{row}"].value

    # 公式需要的参数都必须在同一行可见
    assert ws[f"R{row}"].value == 1.5
    assert ws[f"G{row}"].value == 100.0
    assert ws[f"H{row}"].value == 50.0
    assert ws[f"I{row}"].value == 20.0

    # 合计行也是公式
    assert str(ws[f"S{row + 1}"].value).startswith("=SUM(")
    assert str(ws[f"O{row + 1}"].value).startswith("=SUM(")


def test_material_column_has_dropdown(tmp_path):
    out = export_quote([_sample()], tmp_path / "quote.xlsx", CFG)
    ws = load_workbook(out)["报价单"]

    validations = list(ws.data_validations.dataValidation)
    assert any(
        "参数说明" in str(dv.formula1) and "E" in str(dv.sqref)
        for dv in validations
    )
    param = load_workbook(out)["参数说明"]
    codes = [param.cell(row=r, column=1).value for r in range(1, param.max_row + 1)]
    assert UNRECOGNIZED in codes


def test_unrecognized_material_writes_zero_price_formula(tmp_path):
    out = export_quote([_unknown()], tmp_path / "quote.xlsx", CFG)
    ws = load_workbook(out)["报价单"]
    row = DATA_START_ROW

    assert ws[f"E{row}"].value == UNRECOGNIZED
    price_formula = ws[f"S{row}"].value
    assert "0" in price_formula and UNRECOGNIZED in price_formula
    # 状态/备注为联动公式，选材质后恢复内部值
    assert UNKNOWN_STATUS in ws[f"T{row}"].value
    assert ws[f"V{row}"].value.startswith("=")


def test_inferred_material_warning_is_kept(tmp_path):
    res = _sample()
    res.material = ""
    res.material_source = "filename"
    res.status = "需复核"
    res.warnings = ["图纸未标注材质，已按文件名推断为 RBSIC，请核对"]

    out = export_quote([res], tmp_path / "quote.xlsx", CFG)
    ws = load_workbook(out)["报价单"]
    row = DATA_START_ROW

    assert "文件名" in ws[f"X{row}"].value
    assert "W" in ws[f"T{row}"].value
    assert "X" in ws[f"V{row}"].value


def test_notes_do_not_show_zero_when_empty(tmp_path):
    """选好材质后，内部备注/状态为空时不能显示 0。"""
    out = export_quote([_sample()], tmp_path / "quote.xlsx", CFG)
    ws = load_workbook(out)["报价单"]
    row = DATA_START_ROW

    assert f'IF(X{row}=""' in ws[f"V{row}"].value
    assert f'IF(W{row}=""' in ws[f"T{row}"].value


def test_parameter_sheet_lists_inputs(tmp_path):
    out = export_quote([_sample()], tmp_path / "quote.xlsx", CFG)
    ws = load_workbook(out)["参数说明"]
    rows = [[c.value for c in row] for row in ws.iter_rows()]
    text = "\n".join(str(v) for row in rows for v in row if v is not None)
    assert "RBSIC" in text
    assert "IT7" in text
    assert UNRECOGNIZED in text

    material = next(row for row in rows if row and row[0] == "RBSIC")
    assert float(material[2]) == 3.05
    assert float(material[3]) == 30.0
