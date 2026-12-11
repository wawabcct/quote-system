"""端到端自动化验收测试套件。"""

from __future__ import annotations

import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import openpyxl
from PIL import Image
from app.defaults import create_default_config
from app.drawing_exporter import export_bubble_drawing, export_inspection_report, export_process_drawing, export_recognition_table, export_recognized_drawing
from app.excel_exporter import export_quote_workbook
from app.machining_drawing_generator import deduplicate_drawing_features, generate_machining_drawing
from app.models import CanvasNote, DemoOrder, DrawingItem, FeatureAnnotation, QuoteRecord, StageReview
from app.ocr_recognizer import create_drawing_items_from_files, recognize_drawing_item
from app.order_exporter import export_demo_order_excel, export_demo_order_pdf, load_quote_records, save_quote_record
from app.pricing_engine import calculate_quote, summarize_cost_composition
from app.process_engine import compute_drawing_process, is_full_grind_unit, resolve_effective_press_mode, find_material_spec


def test_process_rules() -> None:
    print("[1/5] 测试 DX101A / RBSiC / SSiC 工艺尺寸与红章规则...")
    cfg = create_default_config()

    # 算例1: DX101A 外径Φ12 -> 12.4, 内径Φ6 -> 5.6, 端面孔中心距68 -> 67.95,
    # 槽深不留余量(3.05 -> 3.05+0.1), 需磨台阶倒角(0.46 -> 0.46+0.25+0.25 = 0.96), 斜度(1.5*20° -> C0.6)
    it_dx = DrawingItem(
        uid="t1", file_path="", rel_path="t1.jpg", file_name="t1.jpg",
        drawing_no="DX-TEST", customer_unit="A01", material="DX101A", od=82.55, id_val=60.68, height=11.57,
        is_crane_customer=True,
        features=[
            FeatureAnnotation(id="f1", raw_text="φ82.55", feature_type="外径", nominal=82.55, need_grind=True),
            FeatureAnnotation(id="f2", raw_text="φ60.68", feature_type="内径", nominal=60.68, need_grind=True),
            FeatureAnnotation(id="f3", raw_text="11.57+0.064/0", feature_type="总高", nominal=11.57, tol_upper=0.064, tol_lower=0.0, need_grind=True),
            FeatureAnnotation(id="f4", raw_text="68", feature_type="端面孔中心距", nominal=68.0),
            FeatureAnnotation(id="f5", raw_text="3.05", feature_type="外槽深", nominal=3.05),
            FeatureAnnotation(id="f6", raw_text="0.46±0.33X45°", feature_type="倒角", nominal=0.46, need_grind=True),
            FeatureAnnotation(id="f7", raw_text="1.5*20°", feature_type="斜度", nominal=1.5, angle_deg=20.0),
        ],
    )
    compute_drawing_process(it_dx, cfg)
    assert it_dx.is_full_grind is True
    assert is_full_grind_unit("DX001-US-1", "", cfg) is True
    assert is_full_grind_unit("K49", "R02-123", cfg) is True
    assert "83.05" in it_dx.features[0].process_text, it_dx.features[0].process_text
    assert "60.18" in it_dx.features[1].process_text, it_dx.features[1].process_text
    assert "12.07" in it_dx.features[2].process_text, it_dx.features[2].process_text
    assert "磨11.63+0.02" in it_dx.features[2].grind_text, it_dx.features[2].grind_text
    assert "67.95" in it_dx.features[3].process_text, it_dx.features[3].process_text
    assert "铣深3.05+0.1" in it_dx.features[4].process_text, it_dx.features[4].process_text
    assert "车C0.96" in it_dx.features[5].process_text, it_dx.features[5].process_text
    assert "车C0.6" in it_dx.features[6].process_text, it_dx.features[6].process_text
    assert it_dx.features[4].rule_basis and it_dx.rule_audit_log

    # 克兰抛光台阶厚 17.45±0.13 -> 磨17.58+0.02（对照演示视频 05:31）
    it_crane = DrawingItem(
        uid="tc", file_path="", rel_path="tc.jpg", file_name="tc.jpg",
        drawing_no="BAS-XXX-64", customer_unit="DX001-US-1", material="SSiC(双向压常规)",
        od=123.37, id_val=103.68, height=17.45, is_crane_customer=True,
        features=[FeatureAnnotation(id="fc1", raw_text="17.45±0.13", feature_type="总高", nominal=17.45, tol_upper=0.13, tol_lower=-0.13, need_grind=True)],
    )
    compute_drawing_process(it_crane, cfg)
    assert "磨17.58+0.02" == it_crane.features[0].grind_text, it_crane.features[0].grind_text

    # 算例2: RBSiC 外径Φ12 -> 12.42, 总高7 -> 7.53
    it_rb = DrawingItem(
        uid="t2", file_path="", rel_path="t2.jpg", file_name="t2.jpg",
        drawing_no="RB-TEST", material="RBSiC", od=12.0, id_val=6.0, height=7.0,
        features=[
            FeatureAnnotation(id="f1", raw_text="φ12", feature_type="外径", nominal=12.0, need_grind=True),
            FeatureAnnotation(id="f2", raw_text="7", feature_type="总高", nominal=7.0, need_grind=True),
        ],
    )
    compute_drawing_process(it_rb, cfg)
    assert "12.42" in it_rb.features[0].process_text, it_rb.features[0].process_text
    assert "7.53" in it_rb.features[1].process_text, it_rb.features[1].process_text

    # 算例3: SSiC 双向压 外径Φ12 -> 15.12, 总高7 -> 9.76; 外径>=120自动判等静压
    it_ss = DrawingItem(
        uid="t3", file_path="", rel_path="t3.jpg", file_name="t3.jpg",
        drawing_no="SS-TEST", material="SSiC(双向压常规)", od=12.0, id_val=6.0, height=7.0,
        features=[
            FeatureAnnotation(id="f1", raw_text="φ12", feature_type="外径", nominal=12.0, need_grind=True),
            FeatureAnnotation(id="f2", raw_text="7", feature_type="总高", nominal=7.0, need_grind=True),
        ],
    )
    compute_drawing_process(it_ss, cfg)
    assert it_ss.effective_press_mode == "双向压"
    assert "15.12" in it_ss.features[0].process_text, it_ss.features[0].process_text
    assert "9.76" in it_ss.features[1].process_text, it_ss.features[1].process_text

    it_ss_big = DrawingItem(
        uid="t4", file_path="", rel_path="t4.jpg", file_name="t4.jpg",
        drawing_no="SS-BIG", material="SSiC(双向压常规)", od=127.0, id_val=105.0, height=60.0,
    )
    assert resolve_effective_press_mode(it_ss_big, find_material_spec(it_ss_big.material, cfg)) == "等静压"
    print("  -> 工艺规则算例全部通过!")


def test_real_drawings_ocr() -> list[DrawingItem]:
    print("[2/6] 测试第①步多文件上传与第②步纯离线 RapidOCR 识别（含动态项数/基准/技术要求/脱敏）...")
    cfg = create_default_config()
    mat_root = Path(r"D:\MLLM - Test\Materials")
    targets = [
        mat_root / "DX101A车铣计算" / "DX101A车铣计算图纸" / "CR-H97-34" / "CR-H97-34 260910.jpg",
        mat_root / "DX101A车铣计算" / "DX101A车铣计算图纸" / "588413-40-H97" / "588413-40-H97 260810 公制.jpg",
        mat_root / "DX101A" / "H-0800M-6563-A DX101A.JPG",
        mat_root / "SSiC车铣计算" / "SSiC车铣计算图纸" / "H-0600M-14494-A" / "H-0600M-14494-A 260910.jpg",
        mat_root / "气泡图+检验报告" / "9204640587" / "9204640587.JPG",
        mat_root / "福斯反应" / "0122 07 57 0 RBSIC.JPG",
        mat_root / "气泡图+检验报告" / "304500121001" / "304500121001.pdf",
    ]
    for p in targets:
        assert p.exists(), f"样本文件缺失: {p}"

    recognized_items = create_drawing_items_from_files(targets, cfg)
    assert len(recognized_items) == len(targets), "多文件上传数量不匹配"

    for matched in recognized_items:
        p = Path(matched.file_path)
        recognize_drawing_item(matched, cfg)
        assert matched.recognized is True
        assert len(matched.features) >= 3, f"识别特征过少 ({p.name}): {len(matched.features)}"
        assert matched.od > 5.0 and matched.quote.unit_price_incl_tax > 0
        assert matched.rule_audit_log
        # 模拟人工审核签核与图上加注释
        matched.reviews["recognize"] = StageReview(reviewer="张工", date="2026-12-10", status="已通过", remark="识图尺寸核对无误")
        matched.reviews["bubble"] = StageReview(reviewer="张工", date="2026-12-10", status="已通过", remark="气泡对比无遗漏")
        matched.reviews["process"] = StageReview(reviewer="李工", date="2026-12-10", status="已通过", remark="车铣余量已核")
        matched.reviews["drawing"] = StageReview(reviewer="李工", date="2026-12-10", status="已通过", remark="加工图纸确认")
        matched.canvas_notes.append(CanvasNote(id="n1", stage="drawing", text="优先加工抛光面", x=0.25, y=0.20))
        req_cats = [r.category for r in matched.requirements]
        print(f"  -> {p.name}: 材质={matched.material}, 克兰={matched.is_crane_customer}, OD={matched.od}, ID={matched.id_val}, H={matched.height}, 特征={len(matched.features)}, 附带要求={req_cats}, 含税单价=¥{matched.quote.unit_price_incl_tax}")

    # 核查 588413-40-H97（John Crane 原始公制图）应自动提取打字、光带与未注倒角要求
    jc_item = recognized_items[1]
    jc_cats = {r.category for r in jc_item.requirements}
    assert "抛光光带" in jc_cats and "打字标记" in jc_cats, f"未提取到附带要求: {jc_cats}"
    assert jc_item.is_crane_customer is True
    # 核查 H-0800M-6563-A DX101A.JPG（图内明确为 SSIC 等静压）不误判成 DX101A
    ss_in_dx = recognized_items[2]
    assert "SSIC" in ss_in_dx.material.upper(), f"图内SSIC材质应优先于文件名: {ss_in_dx.material}"
    return recognized_items


def test_excel_formulas_and_exports(items: list[DrawingItem]) -> None:
    print("[3/6] 测试全公式 4-Sheet Excel 报价单导出（含交期/有效期/审核信息）与公式审计...")
    cfg = create_default_config()
    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        xlsx_path = tdir / "报价单验证.xlsx"
        rv_q = StageReview(reviewer="王经理", date="2026-12-10", status="已通过", remark="确认报价")
        export_quote_workbook(items, cfg, xlsx_path, customer_name="测试客户", quote_no="QT-VERIFY-01", delivery_days=18, valid_days=45, review=rv_q)
        assert xlsx_path.exists()

        wb = openpyxl.load_workbook(xlsx_path, data_only=False)
        assert wb.sheetnames == ["报价汇总单", "报价计算明细", "参数与系数配置", "工艺尺寸与检验明细"]

        ws_sum = wb["报价汇总单"]
        ws_det = wb["报价计算明细"]
        ws_proc = wb["工艺尺寸与检验明细"]
        assert "18" in str(ws_sum["B4"].value)
        assert "45" in str(ws_sum["F4"].value)

        # 检查汇总单所有数据行和合计行均为公式
        for r in range(6, 6 + len(items)):
            for c in range(1, 15):
                val = str(ws_sum.cell(r, c).value or "")
                assert val.startswith("="), f"汇总单 R{r}C{c} 不是公式: {val}"
        tot_r = 6 + len(items)
        assert str(ws_sum.cell(tot_r, 8).value).startswith("=SUM(")
        assert str(ws_sum.cell(tot_r, 13).value).startswith("=SUM(")
        assert str(ws_sum.cell(tot_r, 14).value).startswith("=SUM(")

        # 检查报价计算明细所有派生列 (28..61) 100% 为公式，且不含不兼容高版本函数
        forbidden = ("XLOOKUP", "IFS(", "LET(", "LAMBDA(", "FILTER(", "UNIQUE(")
        for r in range(4, 4 + len(items)):
            for c in range(28, 62):
                val = str(ws_det.cell(r, c).value or "")
                assert val.startswith("="), f"明细表 R{r}C{c} 不是公式: {val}"
                for bad in forbidden:
                    assert bad not in val.upper(), f"明细表 R{r}C{c} 含不兼容函数 {bad}: {val}"
        det_tot = 4 + len(items)
        assert str(ws_det.cell(det_tot, 60).value).startswith("=SUM(")
        assert str(ws_det.cell(det_tot, 61).value).startswith("=SUM(")

        assert ws_proc.max_row >= 3 + len(items[0].features)
        for c in (8, 9, 10):
            assert str(ws_proc.cell(3, c).value).startswith("=")

        print("[4/6] 测试识别结果表、高清加工图、气泡图 PDF、全尺寸检验报告及第⑥步成本占比...")
        rec_xlsx = export_recognition_table(items[1], cfg, tdir / "rec.xlsx")
        proc_jpg = export_process_drawing(items[1], cfg, tdir / "proc.jpg", fmt="jpg")
        bub_pdf = export_bubble_drawing(items[1], cfg, tdir / "bub.pdf", fmt="pdf")
        rep_xlsx = export_inspection_report(items[1], cfg, tdir / "rep.xlsx")
        for f in (rec_xlsx, proc_jpg, bub_pdf, rep_xlsx):
            assert f.exists() and f.stat().st_size > 3000

        comp = summarize_cost_composition(items, cfg)
        comp_sum = sum(v for _, v in comp)
        excl_sum = sum(it.quote.subtotal_excl_tax for it in items)
        assert comp_sum > 0 and abs(comp_sum - excl_sum) <= max(5.0, excl_sum * 0.02), (comp_sum, excl_sum)

        print("[5/6] 测试第⑦步引用报价记录与《演示生产订单》Excel/PDF 导出...")
        qrec = QuoteRecord(
            record_id="QT-VERIFY-01", quote_no="QT-VERIFY-01", created_at="2026-12-10 10:00",
            customer_name="演示客户A", delivery_days=18, valid_days=45,
            total_qty=sum(x.quantity for x in items),
            total_excl_tax=round(excl_sum, 2),
            total_incl_tax=round(sum(x.quote.subtotal_incl_tax for x in items), 2),
            review=rv_q, items=items,
        )
        ord_obj = DemoOrder(
            order_no="ORD-VERIFY-01", quote_no=qrec.quote_no, created_at="2026-12-10 10:30",
            customer_name=qrec.customer_name, contact_name="陈先生", contact_phone="13800001111",
            delivery_date="2026-12-28", order_remark="全流程核查演示单",
            review=StageReview(reviewer="陈总监", date="2026-12-10", status="已通过", remark="准予投产"),
            record=qrec,
        )
        ord_xlsx = export_demo_order_excel(ord_obj, tdir / "order.xlsx")
        ord_pdf = export_demo_order_pdf(ord_obj, cfg, tdir / "order.pdf")
        assert ord_xlsx.exists() and ord_xlsx.stat().st_size > 5000
        assert ord_pdf.exists() and ord_pdf.stat().st_size > 15000
        print("  -> 7步业务导出与公式审计全部通过!")


def test_0900_tif_to_dx101a_pipeline() -> DrawingItem:
    print("[7/7] 专项验证 0900-635-088 260906.tif（原图）-> DX101A（加工图）完整识别、气泡与转换流程...")
    cfg = create_default_config()
    tif_path = Path(r"D:\MLLM - Test\Materials\DX101A车铣计算\DX101A车铣计算图纸\0900-635-088\0900-635-088 260906.tif")
    assert tif_path.exists(), f"未找到样本 TIF: {tif_path}"

    items = create_drawing_items_from_files([tif_path], cfg)
    assert len(items) == 1
    item = recognize_drawing_item(items[0], cfg)

    assert item.recognized is True
    assert item.material == "DX101A", item.material
    assert item.customer_unit == "A01", item.customer_unit
    assert item.series_code == "0900", item.series_code
    assert item.od == 141.5 and item.id_val == 112.0 and item.height == 25.0, (item.od, item.id_val, item.height)
    assert 10 <= len(item.features) <= 28, f"族表噪音未过滤或特征数异常: {len(item.features)}"
    # 流程②：不再删除客户信息
    assert len(item.redactions) == 0 and item.customer_info_removed is False, "流程②不应生成客户脱敏遮罩"
    assert len(item.requirements) >= 4
    assert len(item.transform_steps) >= 5

    # 校验流程③气泡互相防重叠，且全部在合理坐标区间
    for i, f1 in enumerate(item.features):
        assert -0.06 <= f1.bubble_x <= 1.06 and -0.05 <= f1.bubble_y <= 1.05
        for f2 in item.features[i + 1:]:
            dist = ((f1.bubble_x - f2.bubble_x) ** 2 + (f1.bubble_y - f2.bubble_y) ** 2) ** 0.5
            assert dist >= 0.035, f"气泡 #{f1.bubble_no} 与 #{f2.bubble_no} 间距过近: {dist:.4f}"

    all_proc = " | ".join(f.process_text for f in item.features)
    all_grind = " | ".join(f.grind_text for f in item.features)
    all_std = " | ".join(f.std_annotation for f in item.features)
    for expected in ("(车φ142.1-0.1)", "(车φ111.3+0.1)", "(车25.6+0.1)", "(铣9.4+0.1)", "6 磨(车6X15°)", "(铣116.7±0.05)"):
        assert expected in all_proc, f"缺少预期工艺标注 {expected}: {all_proc}"
    assert "磨25.12+0.02" in all_grind, all_grind
    for expected_std in ("3-8±0.07 均布", "3条光带内 ≤0.076", "0.178-0.33 哑光", "// 0.025 A", "⊥ 0.025 B", "◎ Ø0.013 B"):
        assert expected_std in all_std, f"缺少预期成品/标准标注 {expected_std}: {all_std}"

    # 校验流程⑤去重融合与无重复加工图重绘
    dedup = deduplicate_drawing_features(item, cfg)
    assert dedup["unique_feature_count"] < dedup["source_feature_count"], "未合并重复R1等特征"
    assert len(dedup["radii"]) <= 2
    assert dedup["light_text"] and not any("光带" in t for t in dedup["tech_notes"]), "光带标注与技术要求重复"
    synth_img = generate_machining_drawing(item, cfg)
    assert synth_img.size == (1654, 2339)

    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        rec_img = export_recognized_drawing(item, cfg, tdir / "0900_rec.jpg", fmt="jpg")
        bub_pdf = export_bubble_drawing(item, cfg, tdir / "0900_bub.pdf", fmt="pdf")
        proc_jpg = export_process_drawing(item, cfg, tdir / "0900_proc.jpg", fmt="jpg")
        rec_xlsx = export_recognition_table(item, cfg, tdir / "0900_rec.xlsx")
        rep_xlsx = export_inspection_report(item, cfg, tdir / "0900_rep.xlsx")
        for f in (rec_img, bub_pdf, proc_jpg, rec_xlsx, rep_xlsx):
            assert f.exists() and f.stat().st_size > 5000, f"导出文件无效: {f}"
        with Image.open(rec_img) as rim:
            assert rim.width > item.image_width and rim.height > item.image_height, "识别图应外扩空白边栏避免遮挡原图"
        with Image.open(proc_jpg) as pim:
            assert pim.size == (1654, 2339)
        wb = openpyxl.load_workbook(rec_xlsx, data_only=False)
        assert "原图到加工图处理流程" in wb.sheetnames
    print(f"  -> 0900 全流程验证通过（{len(item.features)}项 -> 去重{dedup['unique_feature_count']}项，无客户删改、②③零遮挡、⑤重绘标准加工图）!")
    return item


def test_ui_smoke(items: list[DrawingItem]) -> None:
    print("[6/7] 测试 PySide6 7步向导式界面无头冒烟运行（含第①->②->③步自动识别）...")
    import time
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication
    from app.ui.main_window import MainWindow
    from app.ui.styles import APP_QSS

    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(APP_QSS)
    win = MainWindow()
    win.items = items
    win.recalculate_all()
    for step_idx in range(7):
        win.go_step(step_idx)
        app.processEvents()
    # 测试弹出全局参数自定义窗口、改利润率并重算
    dlg = win.open_settings_dialog()
    dlg.params_tab.sp_profit.setValue(0.20)
    dlg.params_tab.write_to_config()
    win.recalculate_all()
    dlg.close()
    win.close()

    # 额外验证：从第①步导入未识别的 0900 TIF，点击进入第②步时必须自动触发识别并产出特征/气泡
    tif_0900 = r"D:\MLLM - Test\Materials\DX101A车铣计算\DX101A车铣计算图纸\0900-635-088\0900-635-088 260906.tif"
    win2 = MainWindow(initial_files=[tif_0900])
    assert win2.items[0].recognized is False
    win2.go_step(1)  # 进入第②步应自动启动后台识别
    t0 = time.time()
    while win2._rec_worker and win2._rec_worker.isRunning() and (time.time() - t0) < 240:
        app.processEvents()
        time.sleep(0.05)
    app.processEvents()
    assert win2.items[0].recognized is True and len(win2.items[0].features) >= 10, f"自动识别失败或特征不足: {len(win2.items[0].features)}"
    win2.go_step(2)
    app.processEvents()
    assert win2.step3.table.rowCount() == len(win2.items[0].features) and win2.step3.table.rowCount() >= 10
    win2.close()
    print("  -> PySide6 7步界面切换、第①->②->③步自动识别、双图对比、饼图与引用报价验证通过!")


if __name__ == "__main__":
    test_process_rules()
    rec_items = test_real_drawings_ocr()
    test_excel_formulas_and_exports(rec_items)
    test_0900_tif_to_dx101a_pipeline()
    test_ui_smoke(rec_items)
    print("\nALL AUTOMATED VERIFICATIONS PASSED!")
