"""步骤⑦：下单（引用报价记录 + 一页总览全部图纸与审核追溯 + 导出《演示生产订单》Excel/PDF）。"""

from __future__ import annotations

import copy
import datetime as dt
import re
from pathlib import Path
from typing import Callable, List, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.drawing_exporter import export_bubble_drawing, export_inspection_report, export_process_drawing
from app.excel_exporter import export_quote_workbook
from app.models import AppConfig, DemoOrder, DrawingItem, QuoteRecord, StageReview
from app.order_exporter import export_demo_order_excel, export_demo_order_pdf, load_quote_records
from app.paths import get_orders_dir
from app.ui.canvas_widget import DrawingCanvasWidget
from app.ui.review_bar import StageReviewBar


class Step7OrderTab(QWidget):
    """⑦ 下单与演示订单导出页。"""

    def __init__(
        self,
        get_config: Callable[[], AppConfig],
        get_current_record: Callable[[], Optional[QuoteRecord]],
        parent=None,
    ):
        super().__init__(parent)
        self._get_config = get_config
        self._get_current_record = get_current_record
        self._records: List[QuoteRecord] = []
        self._active_record: Optional[QuoteRecord] = None
        self.order_review = StageReview()
        self._init_ui()

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # 顶部：引用报价记录选择器
        top = QHBoxLayout()
        top.addWidget(QLabel("引用报价记录:"))
        self.cb_records = QComboBox()
        self.cb_records.setMinimumWidth(360)
        self.cb_records.currentIndexChanged.connect(self._on_record_selected)

        btn_load_cur = QPushButton("载入第⑥步当前报价")
        btn_load_cur.setProperty("secondary", True)
        btn_load_cur.clicked.connect(self._load_step6_record)

        btn_refresh = QPushButton("刷新历史报价记录")
        btn_refresh.setProperty("secondary", True)
        btn_refresh.clicked.connect(self.refresh_records)

        top.addWidget(self.cb_records)
        top.addWidget(btn_load_cur)
        top.addWidget(btn_refresh)
        top.addStretch(1)
        root.addLayout(top)

        # 订单基本信息区
        grp_ord = QGroupBox("演示生产订单信息")
        form = QHBoxLayout(grp_ord)

        f1 = QFormLayout()
        self.ed_order_no = QLineEdit()
        self.ed_quote_no = QLineEdit(); self.ed_quote_no.setReadOnly(True)
        self.ed_cust = QLineEdit()
        f1.addRow("订单编号:", self.ed_order_no)
        f1.addRow("引用报价单号:", self.ed_quote_no)
        f1.addRow("客户名称:", self.ed_cust)

        f2 = QFormLayout()
        self.ed_contact = QLineEdit()
        self.ed_phone = QLineEdit()
        self.ed_deliv_date = QLineEdit()
        f2.addRow("联系人:", self.ed_contact)
        f2.addRow("联系电话:", self.ed_phone)
        f2.addRow("预计交货日期:", self.ed_deliv_date)

        f3 = QFormLayout()
        self.ed_pay = QLineEdit("预付30%，发货前付清70%")
        self.ed_remark = QLineEdit()
        self.lbl_tot = QLabel("含税总金额：¥0.00 | 交期：-")
        self.lbl_tot.setStyleSheet("color:#991B1B; font-weight:700;")
        f3.addRow("付款条款:", self.ed_pay)
        f3.addRow("下单备注:", self.ed_remark)
        f3.addRow("订单金额:", self.lbl_tot)

        form.addLayout(f1, 1)
        form.addLayout(f2, 1)
        form.addLayout(f3, 1)
        root.addWidget(grp_ord)

        # 中央一页总览：左（图纸清单表 + 全流程审核追溯表） | 右（实时加工图/气泡图画布预览）
        split = QSplitter(Qt.Orientation.Horizontal)

        left_w = QWidget()
        ll = QVBoxLayout(left_w)
        ll.setContentsMargins(0, 0, 0, 0)
        sub = QTabWidget()

        self.items_table = QTableWidget(0, 9)
        self.items_table.setHorizontalHeaderLabels(["图号", "材质", "成型工艺", "规格(mm)", "数量", "含税单价", "含税小计", "工艺摘要", "加工图审核"])
        self.items_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.items_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.items_table.currentCellChanged.connect(self._on_item_row_changed)
        sub.addTab(self.items_table, "该报价对应的全部图纸与数据（点击右侧预览）")

        self.trace_table = QTableWidget(0, 6)
        self.trace_table.setHorizontalHeaderLabels(["图号/范围", "审核环节", "状态", "审核人", "日期", "审核备注"])
        self.trace_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        sub.addTab(self.trace_table, "全流程人工审核追溯记录（第②~⑥步）")

        ll.addWidget(sub, 1)
        split.addWidget(left_w)

        right_w = QWidget()
        rl = QVBoxLayout(right_w)
        rl.setContentsMargins(0, 0, 0, 0)
        p_top = QHBoxLayout()
        p_top.addWidget(QLabel("图纸预览模式:"))
        self.cb_prev_mode = QComboBox()
        self.cb_prev_mode.addItem("加工图纸（含工艺红字与印章）", "drawing")
        self.cb_prev_mode.addItem("气泡图纸（红圈序号）", "bubble")
        self.cb_prev_mode.currentIndexChanged.connect(self._refresh_preview_canvas)
        p_top.addWidget(self.cb_prev_mode)
        p_top.addStretch(1)
        rl.addLayout(p_top)

        self.preview_canvas = DrawingCanvasWidget(mode="drawing", stage_key="drawing", editable=False)
        rl.addWidget(self.preview_canvas, 1)
        split.addWidget(right_w)
        split.setSizes([640, 620])
        root.addWidget(split, 1)

        # 导出按钮栏
        exp_row = QHBoxLayout()
        btn_xlsx = QPushButton("导出《演示生产订单》Excel (.xlsx)")
        btn_xlsx.setProperty("success", True)
        btn_xlsx.clicked.connect(self._export_order_excel)

        btn_pdf = QPushButton("导出《演示生产订单》PDF（含加工图）")
        btn_pdf.setProperty("success", True)
        btn_pdf.clicked.connect(self._export_order_pdf)

        btn_bundle = QPushButton("一键打包整套订单交付资料")
        btn_bundle.clicked.connect(self._export_full_bundle)

        exp_row.addStretch(1)
        exp_row.addWidget(btn_xlsx)
        exp_row.addWidget(btn_pdf)
        exp_row.addWidget(btn_bundle)
        root.addLayout(exp_row)

        # 底部人工下单确认审核栏
        self.review_bar = StageReviewBar("第⑦步 下单最终确认", "导出演示订单", show_next=False)
        root.addWidget(self.review_bar)

    def refresh_records(self) -> None:
        self._records = load_quote_records()
        cur_rec = self._get_current_record()
        if cur_rec and all(r.record_id != cur_rec.record_id for r in self._records):
            self._records.insert(0, cur_rec)

        self.cb_records.blockSignals(True)
        self.cb_records.clear()
        for r in self._records:
            self.cb_records.addItem(
                f"{r.quote_no} | {r.customer_name} | {len(r.items)}张图 | ¥{r.total_incl_tax:,.2f} ({r.created_at})",
                r.record_id,
            )
        self.cb_records.blockSignals(False)

        if self._records:
            self.load_record(self._records[0])
        else:
            self._active_record = None
            self.items_table.setRowCount(0)
            self.trace_table.setRowCount(0)
            self.preview_canvas.set_drawing(None, self._get_config())

    def _load_step6_record(self) -> None:
        rec = self._get_current_record()
        if not rec:
            QMessageBox.information(self, "提示", "第⑥步暂无有效报价，请先完成图纸报价。")
            return
        self.refresh_records()
        idx = self.cb_records.findData(rec.record_id)
        if idx >= 0:
            self.cb_records.setCurrentIndex(idx)
        self.load_record(rec)

    def _on_record_selected(self, idx: int) -> None:
        if idx < 0 or idx >= len(self._records):
            return
        self.load_record(self._records[idx])

    def load_record(self, rec: QuoteRecord) -> None:
        self._active_record = rec
        cfg = self._get_config()
        if not self.ed_order_no.text().strip():
            self.ed_order_no.setText(f"ORD-{dt.datetime.now().strftime('%Y%m%d-%H%M')}")
        self.ed_quote_no.setText(rec.quote_no)
        self.ed_cust.setText(rec.customer_name)
        deliv_dt = (dt.date.today() + dt.timedelta(days=max(1, rec.delivery_days))).strftime("%Y-%m-%d")
        self.ed_deliv_date.setText(deliv_dt)
        self.lbl_tot.setText(f"含税总额：¥{rec.total_incl_tax:,.2f}（{rec.total_qty}件） | 交期：{rec.delivery_days}天 | 有效期：{rec.valid_days}天")

        items = [it for it in rec.items if it.selected]
        self.items_table.setRowCount(len(items))
        for r, it in enumerate(items):
            rv_d = it.reviews.get("drawing")
            vals = [
                it.drawing_no or it.file_name,
                it.material,
                it.effective_press_mode,
                f"{it.od:g}*{it.id_val:g}*{it.height:g}",
                str(it.quantity),
                f"¥{it.quote.unit_price_incl_tax:,.2f}",
                f"¥{it.quote.subtotal_incl_tax:,.2f}",
                it.process_summary,
                rv_d.status if rv_d else "待审核",
            ]
            for c, v in enumerate(vals):
                cell = QTableWidgetItem(v)
                cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter if c in (4, 5, 6) else Qt.AlignmentFlag.AlignCenter)
                self.items_table.setItem(r, c, cell)
        self.items_table.resizeColumnsToContents()

        # 填充全流程追溯记录表
        trace_rows = []
        for it in items:
            for skey, sname in [("recognize", "②识别"), ("bubble", "③气泡"), ("process", "④工艺"), ("drawing", "⑤加工图")]:
                rv = it.reviews.get(skey)
                trace_rows.append((
                    it.drawing_no or it.file_name, sname,
                    rv.status if rv else "待审核",
                    rv.reviewer if rv else "",
                    rv.date if rv else "",
                    rv.remark if rv else "",
                ))
        trace_rows.append(("整单", "⑥智能报价", rec.review.status, rec.review.reviewer, rec.review.date, rec.review.remark))

        self.trace_table.setRowCount(len(trace_rows))
        for r, row in enumerate(trace_rows):
            for c, v in enumerate(row):
                self.trace_table.setItem(r, c, QTableWidgetItem(v))
        self.trace_table.resizeColumnsToContents()

        if items:
            self.items_table.selectRow(0)
            self._show_preview_for(items[0])
        else:
            self.preview_canvas.set_drawing(None, cfg)
        self.review_bar.bind_review(self.order_review, cfg.default_author)

    def _on_item_row_changed(self, row: int, _col: int, _pr: int, _pc: int) -> None:
        if not self._active_record or row < 0:
            return
        items = [it for it in self._active_record.items if it.selected]
        if row < len(items):
            self._show_preview_for(items[row])

    def _refresh_preview_canvas(self) -> None:
        row = self.items_table.currentRow()
        if not self._active_record or row < 0:
            return
        items = [it for it in self._active_record.items if it.selected]
        if row < len(items):
            self._show_preview_for(items[row])

    def _show_preview_for(self, item: DrawingItem) -> None:
        mode = self.cb_prev_mode.currentData() or "drawing"
        self.preview_canvas.mode = mode
        self.preview_canvas.stage_key = mode
        self.preview_canvas.set_drawing(item, self._get_config(), fit=True)

    def build_demo_order(self) -> DemoOrder | None:
        if not self._active_record:
            return None
        return DemoOrder(
            order_no=self.ed_order_no.text().strip() or f"ORD-{dt.datetime.now().strftime('%Y%m%d-%H%M')}",
            quote_no=self._active_record.quote_no,
            created_at=dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
            customer_name=self.ed_cust.text().strip() or self._active_record.customer_name,
            contact_name=self.ed_contact.text().strip(),
            contact_phone=self.ed_phone.text().strip(),
            delivery_date=self.ed_deliv_date.text().strip(),
            payment_terms=self.ed_pay.text().strip(),
            order_remark=self.ed_remark.text().strip(),
            review=copy.deepcopy(self.order_review),
            record=self._active_record,
        )

    def _export_order_excel(self) -> None:
        order = self.build_demo_order()
        if not order:
            QMessageBox.warning(self, "无报价记录", "请先引用一条有效报价记录。")
            return
        default_p = str(get_orders_dir() / f"演示生产订单_{order.order_no}.xlsx")
        path, _ = QFileDialog.getSaveFileName(self, "导出演示生产订单 Excel", default_p, "Excel (*.xlsx)")
        if not path:
            return
        export_demo_order_excel(order, path)
        QMessageBox.information(self, "导出成功", f"《演示生产订单》Excel 已导出至：\n{path}")

    def _export_order_pdf(self) -> None:
        order = self.build_demo_order()
        if not order:
            QMessageBox.warning(self, "无报价记录", "请先引用一条有效报价记录。")
            return
        default_p = str(get_orders_dir() / f"演示生产订单_{order.order_no}.pdf")
        path, _ = QFileDialog.getSaveFileName(self, "导出演示生产订单 PDF", default_p, "PDF (*.pdf)")
        if not path:
            return
        export_demo_order_pdf(order, self._get_config(), path)
        QMessageBox.information(self, "导出成功", f"《演示生产订单》PDF 已导出至：\n{path}")

    def _export_full_bundle(self) -> None:
        order = self.build_demo_order()
        if not order or not order.record:
            QMessageBox.warning(self, "无报价记录", "请先引用一条有效报价记录。")
            return
        out_dir = QFileDialog.getExistingDirectory(self, "选择订单交付包输出目录", str(get_orders_dir()))
        if not out_dir:
            return
        cfg = self._get_config()
        base = Path(out_dir) / f"订单交付包_{order.order_no}"
        base.mkdir(parents=True, exist_ok=True)
        export_demo_order_excel(order, base / f"1_演示生产订单_{order.order_no}.xlsx")
        export_demo_order_pdf(order, cfg, base / f"1_演示生产订单_{order.order_no}.pdf")
        export_quote_workbook(
            order.record.items, cfg, base / f"2_机加工报价表_{order.quote_no}.xlsx",
            customer_name=order.customer_name, quote_no=order.quote_no,
            delivery_days=order.record.delivery_days, valid_days=order.record.valid_days,
            review=order.record.review,
        )
        for it in order.record.items:
            if not it.selected:
                continue
            safe = re.sub(r'[\\/:*?"<>|]+', "_", it.drawing_no or Path(it.file_name).stem)
            export_process_drawing(it, cfg, base / "3_加工图纸" / f"{safe}_加工图纸.jpg", fmt="jpg")
            export_bubble_drawing(it, cfg, base / "4_气泡图纸" / f"{safe}_气泡图.pdf", fmt="pdf")
            export_inspection_report(it, cfg, base / "5_全尺寸检验报告" / f"全尺寸检验报告_{safe}.xlsx")
        QMessageBox.information(self, "打包完成", f"整套订单交付资料（订单+报价单+加工图+气泡图+检验报告）已生成：\n{base}")
