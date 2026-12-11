"""步骤⑥：智能报价（全参数自定义 + 实时成本构成饼图 + 报价审核 + 保存记录与全公式Excel导出）。"""

from __future__ import annotations

import copy
import datetime as dt
import uuid
from typing import Callable, List

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.excel_exporter import export_quote_workbook
from app.models import SURFACE_POLISH_OPTIONS, AppConfig, DrawingItem, QuoteRecord, StageReview
from app.order_exporter import save_quote_record
from app.paths import get_default_output_dir
from app.pricing_engine import calculate_quote, summarize_cost_composition
from app.process_engine import compute_drawing_process, find_material_spec
from app.ui.pie_chart_widget import CostPieChartWidget
from app.ui.review_bar import StageReviewBar


class Step6QuoteTab(QWidget):
    """⑥ 智能报价与实时饼图页。"""

    data_changed = Signal()
    open_settings_requested = Signal()
    record_saved = Signal(object)  # QuoteRecord
    next_requested = Signal()

    COLS = [
        "图号", "数量(件)", "材料", "材料密度(g/cm³)", "材料单价(元/kg)",
        "成型与烧结倍率", "精密车铣倍率", "磨削与精研倍率", "抛光/光带",
        "报价微调系数", "交期(天)", "材料费", "成型烧结", "车铣费", "磨抛费",
        "不含税单价", "含税单价", "含税小计",
    ]

    def __init__(self, get_config: Callable[[], AppConfig], get_items: Callable[[], List[DrawingItem]], parent=None):
        super().__init__(parent)
        self._get_config = get_config
        self._get_items = get_items
        self._building = False
        self.quote_review = StageReview()
        self.latest_record: QuoteRecord | None = None
        self._init_ui()

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # 顶部：全局报价参数自定义卡片
        grp_top = QGroupBox("报价单抬头与全局商务参数（随时修改即时刷新饼图与全部单价）")
        gl = QGridLayout(grp_top)

        self.ed_cust = QLineEdit()
        self.ed_qno = QLineEdit()
        self.sp_deliv = QSpinBox(); self.sp_deliv.setRange(1, 365); self.sp_deliv.setValue(15)
        self.sp_valid = QSpinBox(); self.sp_valid.setRange(1, 365); self.sp_valid.setValue(30)
        self.sp_tax = QDoubleSpinBox(); self.sp_tax.setRange(0.0, 0.5); self.sp_tax.setDecimals(2); self.sp_tax.setSingleStep(0.01)
        self.sp_profit = QDoubleSpinBox(); self.sp_profit.setRange(0.0, 2.0); self.sp_profit.setDecimals(2); self.sp_profit.setSingleStep(0.02)
        self.sp_mgmt = QDoubleSpinBox(); self.sp_mgmt.setRange(0.0, 1.0); self.sp_mgmt.setDecimals(2); self.sp_mgmt.setSingleStep(0.01)

        btn_adv = QPushButton("高级材料/工序费率与标准库设置")
        btn_adv.setProperty("secondary", True)
        btn_adv.clicked.connect(self.open_settings_requested.emit)

        gl.addWidget(QLabel("客户名称:"), 0, 0); gl.addWidget(self.ed_cust, 0, 1)
        gl.addWidget(QLabel("报价单号:"), 0, 2); gl.addWidget(self.ed_qno, 0, 3)
        gl.addWidget(QLabel("交期(天):"), 0, 4); gl.addWidget(self.sp_deliv, 0, 5)
        gl.addWidget(QLabel("报价有效期(天):"), 0, 6); gl.addWidget(self.sp_valid, 0, 7)

        gl.addWidget(QLabel("税率:"), 1, 0); gl.addWidget(self.sp_tax, 1, 1)
        gl.addWidget(QLabel("利润率:"), 1, 2); gl.addWidget(self.sp_profit, 1, 3)
        gl.addWidget(QLabel("管理费率:"), 1, 4); gl.addWidget(self.sp_mgmt, 1, 5)
        gl.addWidget(btn_adv, 1, 6, 1, 2)
        root.addWidget(grp_top)

        for w in (self.sp_tax, self.sp_profit, self.sp_mgmt):
            w.valueChanged.connect(self._on_global_rate_changed)
        self.sp_deliv.valueChanged.connect(self._on_delivery_changed)

        # 中央左右分栏：左自定义报价明细表 | 右 KPI 卡片 + 实时成本饼图
        split = QSplitter(Qt.Orientation.Horizontal)

        left_w = QWidget()
        ll = QVBoxLayout(left_w)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(QLabel("单件报价明细参数（可直接修改数量、材料、密度、单价、成型/车铣/磨抛倍率、报价系数、交期）："))
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.setAlternatingRowColors(True)
        self.table.cellChanged.connect(self._on_cell_changed)
        ll.addWidget(self.table, 1)
        split.addWidget(left_w)

        right_w = QWidget()
        rl = QVBoxLayout(right_w)
        rl.setContentsMargins(0, 0, 0, 0)

        kpi_row = QHBoxLayout()
        self.lbl_qty = self._kpi("总件数", "0 件", kpi_row)
        self.lbl_excl = self._kpi("不含税总额", "¥0.00", kpi_row)
        self.lbl_incl = self._kpi("含税总额", "¥0.00", kpi_row)
        rl.addLayout(kpi_row)

        self.pie_chart = CostPieChartWidget(self)
        rl.addWidget(self.pie_chart, 1)

        btn_row = QHBoxLayout()
        btn_save_rec = QPushButton("保存至报价记录")
        btn_save_rec.clicked.connect(self._save_record_with_msg)
        btn_exp_xlsx = QPushButton("导出全公式 Excel 报价表")
        btn_exp_xlsx.setProperty("success", True)
        btn_exp_xlsx.clicked.connect(self._export_excel)
        btn_row.addWidget(btn_save_rec)
        btn_row.addWidget(btn_exp_xlsx)
        rl.addLayout(btn_row)

        right_w.setMinimumWidth(420)
        split.addWidget(right_w)
        split.setSizes([820, 460])
        root.addWidget(split, 1)

        # 底部人工审核栏
        self.review_bar = StageReviewBar("第⑥步 报价人工审核", "确认报价并进入第⑦步：下单 →")
        self.review_bar.review_saved.connect(lambda _rv: self._persist_quote_record(silent=True))
        self.review_bar.next_requested.connect(self._on_next_clicked)
        root.addWidget(self.review_bar)

    def _kpi(self, title: str, val: str, parent_lay: QHBoxLayout) -> QLabel:
        f = QFrame()
        f.setProperty("kpiCard", True)
        vl = QVBoxLayout(f)
        t = QLabel(title); t.setStyleSheet("color:#64748B; font-size:12px;")
        v = QLabel(val); v.setStyleSheet("color:#0F172A; font-size:18px; font-weight:700;")
        vl.addWidget(t); vl.addWidget(v)
        parent_lay.addWidget(f)
        return v

    def refresh_view(self) -> None:
        cfg = self._get_config()
        self._building = True
        if not self.ed_cust.text().strip():
            self.ed_cust.setText(cfg.default_customer_name)
        if not self.ed_qno.text().strip():
            self.ed_qno.setText(f"{cfg.quote_prefix}{dt.datetime.now().strftime('%Y%m%d-%H%M')}")
        self.sp_tax.setValue(cfg.pricing.tax_rate)
        self.sp_profit.setValue(cfg.pricing.profit_rate)
        self.sp_mgmt.setValue(cfg.pricing.mgmt_rate)

        items = [it for it in self._get_items() if it.selected]
        mat_names = [m.name for m in cfg.materials]
        self.table.setRowCount(len(items))

        tot_qty = 0
        tot_excl = 0.0
        tot_incl = 0.0
        for r, it in enumerate(items):
            calculate_quote(it, cfg)
            mat = find_material_spec(it.material, cfg)
            eff_den = it.override_density if it.override_density > 0 else mat.finished_density
            eff_pkg = it.override_material_price if it.override_material_price > 0 else mat.price_per_kg
            q = it.quote
            tot_qty += it.quantity
            tot_excl += q.subtotal_excl_tax
            tot_incl += q.subtotal_incl_tax

            it_dno = QTableWidgetItem(it.drawing_no or it.file_name)
            it_dno.setFlags(it_dno.flags() & ~Qt.ItemFlag.ItemIsEditable)
            it_dno.setData(Qt.ItemDataRole.UserRole, it.uid)
            self.table.setItem(r, 0, it_dno)

            self.table.setItem(r, 1, QTableWidgetItem(str(it.quantity)))

            cb_mat = QComboBox()
            cb_mat.addItems(mat_names)
            if it.material in mat_names:
                cb_mat.setCurrentText(it.material)
            cb_mat.currentTextChanged.connect(lambda val, item=it: self._on_mat_changed(item, val))
            self.table.setCellWidget(r, 2, cb_mat)

            self.table.setItem(r, 3, QTableWidgetItem(f"{eff_den:.2f}"))
            self.table.setItem(r, 4, QTableWidgetItem(f"{eff_pkg:.2f}"))
            self.table.setItem(r, 5, QTableWidgetItem(f"{it.forming_coeff:.2f}"))
            self.table.setItem(r, 6, QTableWidgetItem(f"{it.turning_coeff:.2f}"))
            self.table.setItem(r, 7, QTableWidgetItem(f"{it.grinding_coeff:.2f}"))

            cb_pol = QComboBox()
            cb_pol.addItems(SURFACE_POLISH_OPTIONS)
            if it.polish_level in SURFACE_POLISH_OPTIONS:
                cb_pol.setCurrentText(it.polish_level)
            cb_pol.currentTextChanged.connect(lambda val, item=it: self._on_polish_changed(item, val))
            self.table.setCellWidget(r, 8, cb_pol)

            self.table.setItem(r, 9, QTableWidgetItem(f"{it.manual_adj_coeff:.2f}"))
            self.table.setItem(r, 10, QTableWidgetItem(str(it.delivery_days)))

            ro_vals = [
                q.material_cost, q.forming_sinter_cost, q.turning_milling_cost, q.grinding_polish_cost,
                q.unit_price_excl_tax, q.unit_price_incl_tax, q.subtotal_incl_tax,
            ]
            for off, v in enumerate(ro_vals, start=11):
                cell = QTableWidgetItem(f"{v:,.2f}")
                cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
                cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(r, off, cell)

        self.table.resizeColumnsToContents()
        self.table.setColumnWidth(2, 160)
        self.table.setColumnWidth(8, 145)
        self._building = False

        self.lbl_qty.setText(f"{tot_qty:,} 件")
        self.lbl_excl.setText(f"¥{tot_excl:,.2f}")
        self.lbl_incl.setText(f"¥{tot_incl:,.2f}")

        comp = summarize_cost_composition(items, cfg)
        self.pie_chart.set_data(comp, title=f"实时成本构成占比（共 {len(items)} 项，含税合计 ¥{tot_incl:,.2f}）")
        self.review_bar.bind_review(self.quote_review, cfg.default_author)

    def _on_global_rate_changed(self) -> None:
        if self._building:
            return
        cfg = self._get_config()
        cfg.pricing.tax_rate = self.sp_tax.value()
        cfg.pricing.profit_rate = self.sp_profit.value()
        cfg.pricing.mgmt_rate = self.sp_mgmt.value()
        self.refresh_view()
        self.data_changed.emit()

    def _on_delivery_changed(self) -> None:
        if self._building:
            return
        days = self.sp_deliv.value()
        for it in self._get_items():
            it.delivery_days = days
        self.refresh_view()

    def _on_mat_changed(self, item: DrawingItem, val: str) -> None:
        if self._building:
            return
        item.material = val
        item.override_density = 0.0
        item.override_material_price = 0.0
        cfg = self._get_config()
        compute_drawing_process(item, cfg)
        calculate_quote(item, cfg)
        self.refresh_view()
        self.data_changed.emit()

    def _on_polish_changed(self, item: DrawingItem, val: str) -> None:
        if self._building:
            return
        item.polish_level = val
        calculate_quote(item, self._get_config())
        self.refresh_view()
        self.data_changed.emit()

    def _on_cell_changed(self, row: int, col: int) -> None:
        if self._building:
            return
        uid = self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        item = next((x for x in self._get_items() if x.uid == uid), None)
        if not item:
            return
        txt = (self.table.item(row, col).text() or "").strip()
        try:
            if col == 1:
                item.quantity = max(1, int(float(txt)))
            elif col == 3:
                item.override_density = max(0.1, float(txt))
            elif col == 4:
                item.override_material_price = max(0.0, float(txt))
            elif col == 5:
                item.forming_coeff = max(0.0, float(txt))
            elif col == 6:
                item.turning_coeff = max(0.0, float(txt))
            elif col == 7:
                item.grinding_coeff = max(0.0, float(txt))
            elif col == 9:
                item.manual_adj_coeff = max(0.1, float(txt))
            elif col == 10:
                item.delivery_days = max(1, int(float(txt)))
            else:
                return
        except ValueError:
            self.refresh_view()
            return
        calculate_quote(item, self._get_config())
        self.refresh_view()
        self.data_changed.emit()

    def build_quote_record(self, excel_path: str = "") -> QuoteRecord:
        cfg = self._get_config()
        items = [copy.deepcopy(it) for it in self._get_items() if it.selected]
        for it in items:
            it.delivery_days = it.delivery_days or self.sp_deliv.value()
            it.quote_valid_days = self.sp_valid.value()
            calculate_quote(it, cfg)
        qno = self.ed_qno.text().strip() or f"{cfg.quote_prefix}{dt.datetime.now().strftime('%Y%m%d-%H%M')}"
        cust = self.ed_cust.text().strip() or cfg.default_customer_name
        return QuoteRecord(
            record_id=qno,
            quote_no=qno,
            created_at=dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
            customer_name=cust,
            delivery_days=self.sp_deliv.value(),
            valid_days=self.sp_valid.value(),
            currency=cfg.pricing.currency,
            tax_rate=cfg.pricing.tax_rate,
            total_qty=sum(it.quantity for it in items),
            total_excl_tax=round(sum(it.quote.subtotal_excl_tax for it in items), 2),
            total_incl_tax=round(sum(it.quote.subtotal_incl_tax for it in items), 2),
            review=copy.deepcopy(self.quote_review),
            config_snapshot=cfg.to_dict(),
            items=items,
            excel_path=excel_path,
        )

    def _persist_quote_record(self, excel_path: str = "", silent: bool = False) -> QuoteRecord | None:
        items = [it for it in self._get_items() if it.selected]
        if not items:
            if not silent:
                QMessageBox.warning(self, "无图纸", "请先上传并选用至少一张图纸。")
            return None
        rec = self.build_quote_record(excel_path=excel_path)
        save_quote_record(rec)
        self.latest_record = rec
        self.record_saved.emit(rec)
        return rec

    def _save_record_with_msg(self) -> None:
        rec = self._persist_quote_record(silent=False)
        if rec:
            QMessageBox.information(self, "已保存", f"报价记录 {rec.quote_no} 已保存，可在第⑦步「下单」中直接引用。")

    def _export_excel(self) -> None:
        items = [it for it in self._get_items() if it.selected]
        if not items:
            QMessageBox.warning(self, "无图纸", "请先上传并选用至少一张图纸。")
            return
        cfg = self._get_config()
        qno = self.ed_qno.text().strip() or f"{cfg.quote_prefix}{dt.datetime.now().strftime('%Y%m%d-%H%M')}"
        default_p = str(get_default_output_dir() / f"机加工报价表_{qno}.xlsx")
        path, _ = QFileDialog.getSaveFileName(self, "导出全公式 Excel 报价表", default_p, "Excel (*.xlsx)")
        if not path:
            return
        export_quote_workbook(
            items, cfg, path,
            customer_name=self.ed_cust.text().strip() or cfg.default_customer_name,
            quote_no=qno,
            delivery_days=self.sp_deliv.value(),
            valid_days=self.sp_valid.value(),
            review=self.quote_review,
        )
        self._persist_quote_record(excel_path=path, silent=True)
        QMessageBox.information(self, "导出成功", f"已导出全公式 4-Sheet 报价表并自动保存至报价记录：\n{path}")

    def _on_next_clicked(self) -> None:
        if self.quote_review.status == "待审核":
            self.quote_review.status = "已通过"
        self._persist_quote_record(silent=True)
        self.next_requested.emit()
