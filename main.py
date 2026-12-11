"""独立桌面版「智能图纸标注与机加工报价系统」程序入口。"""

from __future__ import annotations

import os
import sys
import tempfile
import traceback
from pathlib import Path


def run_packaged_self_test() -> int:
    """无界面自检模式（供打包后 EXE 脱机冒烟验证使用，覆盖 JPG 与 Group4 TIF）。"""
    from PIL import Image, ImageDraw
    from app.defaults import create_default_config
    from app.drawing_exporter import (
        export_bubble_drawing,
        export_inspection_report,
        export_process_drawing,
        export_recognition_table,
        export_recognized_drawing,
    )
    from app.excel_exporter import export_quote_workbook
    from app.models import DemoOrder, DrawingItem, QuoteRecord, StageReview
    from app.ocr_recognizer import recognize_drawing_item
    from app.order_exporter import export_demo_order_excel, export_demo_order_pdf

    cfg = create_default_config()
    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        sample_img = tdir / "TEST-RING-001.jpg"
        im = Image.new("RGB", (1200, 900), (255, 255, 255))
        draw = ImageDraw.Draw(im)
        draw.text((120, 120), "φ75.87±0.18", fill=(0, 0, 0))
        draw.text((120, 220), "φ55.85±0.02", fill=(0, 0, 0))
        draw.text((120, 320), "14.27±0.1", fill=(0, 0, 0))
        im.save(sample_img, "JPEG")

        item = DrawingItem(
            uid="selftest01",
            file_path=str(sample_img),
            rel_path="TEST-RING-001.jpg",
            file_name="TEST-RING-001.jpg",
            drawing_no="TEST-RING-001",
            material="SSiC(双向压常规)",
            od=75.87,
            id_val=55.85,
            height=14.27,
            quantity=100,
        )
        recognize_drawing_item(item, cfg)
        assert len(item.features) >= 3, f"JPG OCR 识别特征不足: {len(item.features)}"
        assert item.quote.unit_price_incl_tax > 0

        # 同时验证 1-bit Group4 TIF 脱机识别
        sample_tif = tdir / "TEST-TIF-001.tif"
        im.convert("1").save(sample_tif, "TIFF", compression="group4")
        item_tif = DrawingItem(
            uid="selftest02",
            file_path=str(sample_tif),
            rel_path="TEST-TIF-001.tif",
            file_name="TEST-TIF-001.tif",
            drawing_no="TEST-TIF-001",
            material="DX101A",
            quantity=50,
        )
        recognize_drawing_item(item_tif, cfg)
        assert len(item_tif.features) >= 3, f"TIF OCR 识别特征不足: {len(item_tif.features)}"

        xlsx_out = export_quote_workbook([item], cfg, tdir / "quote.xlsx")
        rec_img_out = export_recognized_drawing(item, cfg, tdir / "rec.jpg", fmt="jpg")
        proc_out = export_process_drawing(item, cfg, tdir / "proc.jpg", fmt="jpg")
        bub_out = export_bubble_drawing(item, cfg, tdir / "bub.pdf", fmt="pdf")
        rep_out = export_inspection_report(item, cfg, tdir / "rep.xlsx")
        rec_out = export_recognition_table(item, cfg, tdir / "rec.xlsx")
        qrec = QuoteRecord(
            record_id="QT-ST", quote_no="QT-ST", created_at="2026-12-10",
            customer_name="自检客户", items=[item],
            review=StageReview(reviewer="自检员", date="2026-12-10", status="已通过"),
        )
        ord_obj = DemoOrder(
            order_no="ORD-ST", quote_no="QT-ST", created_at="2026-12-10",
            customer_name="自检客户", record=qrec,
            review=StageReview(reviewer="自检员", date="2026-12-10", status="已通过"),
        )
        oxlsx = export_demo_order_excel(ord_obj, tdir / "order.xlsx")
        opdf = export_demo_order_pdf(ord_obj, cfg, tdir / "order.pdf")
        for f in (xlsx_out, rec_img_out, proc_out, bub_out, rep_out, rec_out, oxlsx, opdf):
            assert f.exists() and f.stat().st_size > 1000
    print(f"SELF_TEST_PASSED (jpg_features={len(item.features)}, tif_features={len(item_tif.features)})")
    return 0


def run_self_test_file(file_path: str) -> int:
    """无界面识别指定真实图纸文件（用于打包 EXE 实机验收）。"""
    from app.defaults import create_default_config
    from app.ocr_recognizer import create_drawing_items_from_files, recognize_drawing_item

    p = Path(file_path)
    assert p.exists(), f"指定自检图纸不存在: {p}"
    cfg = create_default_config()
    items = create_drawing_items_from_files([p], cfg)
    assert len(items) == 1, "未能加载指定自检图纸"
    item = recognize_drawing_item(items[0], cfg)
    assert item.recognized is True
    assert len(item.features) >= 8, f"真实图纸识别特征过少: {len(item.features)}"
    assert len(item.redactions) == 0 and item.customer_info_removed is False
    assert item.od > 5.0
    print(
        f"FILE_SELF_TEST_PASSED: file={p.name}, no={item.drawing_no}, mat={item.material}, "
        f"unit={item.customer_unit}, series={item.series_code}, od={item.od}, id={item.id_val}, "
        f"h={item.height}, features={len(item.features)}, reqs={len(item.requirements)}, "
        f"redactions={len(item.redactions)}, steps={len(item.transform_steps)}"
    )
    return 0


def main() -> int:
    if "--self-test" in sys.argv:
        return run_packaged_self_test()
    if "--self-test-file" in sys.argv:
        idx = sys.argv.index("--self-test-file")
        if idx + 1 >= len(sys.argv):
            raise SystemExit("缺少 --self-test-file 参数路径")
        return run_self_test_file(sys.argv[idx + 1])

    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    from PySide6.QtWidgets import QApplication, QMessageBox
    from app.ui.main_window import MainWindow
    from app.ui.styles import APP_QSS

    app = QApplication(sys.argv)
    app.setStyleSheet(APP_QSS)

    initial_files = [arg for arg in sys.argv[1:] if not arg.startswith("-") and Path(arg).is_file()]

    try:
        win = MainWindow(initial_files=initial_files or None)
        win.show()
        return app.exec()
    except Exception:
        err = traceback.format_exc()
        QMessageBox.critical(None, "程序启动异常", f"发生未处理错误：\n{err}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
