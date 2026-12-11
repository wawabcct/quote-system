"""页签4：报价汇总预览、全公式 Excel 导出与批量交付打包。"""

from __future__ import annotations

import datetime as dt
from typing import Callable, List

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.excel_exporter import export_quote_workbook
from app.models import AppConfig, DrawingItem
from app.paths import get_default_output_dir


class SummaryTab(QWidget):
    """报价汇总预览与导出交付中心。"""

    batch_export_requested = Signal(str, bool, bool, bool)  # out_dir, proc, bubble, report

    def __init__(self, get_config: Callable[[], AppConfig], get_items: Callable[[], List[DrawingItem]], parent=None):
        super().__init__(parent)
        self._get_config = get_config
        self._get_items = get_items
        self._init_ui()

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(10)

        # 抬头输入区
        grp_meta = QGroupBox("报价单抬头信息")
        gl = QGridLayout(grp_meta)
        self.ed_cust = QLineEdit()
        self.ed_qno = QLineEdit()
        self.ed_author = QLineEdit()
        gl.addWidget(QLabel("客户名称:"), 0, 0)
        gl.addWidget(self.ed_cust, 0, 1)
        gl.addWidget(QLabel("报价单号:"), 0, 2)
        gl.addWidget(self.ed_qno, 0, 3)
        gl.addWidget(QLabel("制 单 人:"), 0, 4)
        gl.addWidget(self.ed_author, 0, 5)
        root.addWidget(grp_meta)

        # KPI 卡片区
        kpi_row = QHBoxLayout()
        self.lbl_cnt = self._make_kpi_card("选用图纸数量", "0 项", kpi_row)
        self.lbl_qty = self._make_kpi_card("总加工数量", "0 件", kpi_row)
        self.lbl_excl = self._make_kpi_card("不含税总金额", "¥0.00", kpi_row)
        self.lbl_incl = self._make_kpi_card("含税总金额", "¥0.00", kpi_row)
        root.addLayout(kpi_row)

        # 汇总预览表
        cols = [
            "序号", "图号", "材质", "成型工艺", "规格(OD*ID*H)", "数量",
            "净重(g)", "毛重(g)", "材料费", "成型烧结", "车铣费", "磨抛费",
            "不含税单价", "含税单价", "含税小计",
        ]
        self.table = QTableWidget(0, len(cols))
        self.table.setHorizontalHeaderLabels(cols)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        root.addWidget(self.table, 1)

        # 导出区
        exp_box = QGroupBox("批量成果交付")
        el = QHBoxLayout(exp_box)
        self.chk_proc = QCheckBox("车铣工艺标注图(JPG)")
        self.chk_proc.setChecked(True)
        self.chk_bub = QCheckBox("气泡图(PDF)")
        self.chk_bub.setChecked(True)
        self.chk_rep = QCheckBox("全尺寸检验报告(Excel)")
        self.chk_rep.setChecked(True)

        btn_excel = QPushButton("导出全公式 Excel 报价单")
        btn_excel.setProperty("success", True)
        btn_excel.clicked.connect(self._export_excel_quote)

        btn_batch_draw = QPushButton("一键批量导出图纸与检验报告")
        btn_batch_draw.clicked.connect(self._trigger_batch_export)

        el.addWidget(self.chk_proc)
        el.addWidget(self.chk_bub)
        el.addWidget(self.chk_rep)
        el.addStretch(1)
        el.addWidget(btn_excel)
        el.addWidget(btn_batch_draw)
        root.addWidget(exp_box)

    def _make_kpi_card(self, title: str, val: str, parent_layout: QHBoxLayout) -> QLabel:
        frame = QFrame()
        frame.setProperty("kpiCard", True)
        vl = QVBoxLayout(frame)
        t_lbl = QLabel(title)
        t_lbl.setStyleSheet("color:#64748B; font-size:12px;")
        v_lbl = QLabel(val)
        v_lbl.setStyleSheet("color:#0F172A; font-size:20px; font-weight:700;")
        vl.addWidget(t_lbl)
        vl.addWidget(v_lbl)
        parent_layout.addWidget(frame)
        return v_lbl

    def refresh_summary(self) -> None:
        cfg = self._get_config()
        if not self.ed_cust.text().strip():
            self.ed_cust.setText(cfg.default_customer_name)
        if not self.ed_qno.text().strip():
            self.ed_qno.setText(f"{cfg.quote_prefix}{dt.datetime.now().strftime('%Y%m%d-%H%M')}")
        if not self.ed_author.text().strip():
            self.ed_author.setText(cfg.default_author)

        items = [it for it in self._get_items() if it.selected]
        self.table.setRowCount(len(items))

        tot_qty = 0
        tot_excl = 0.0
        tot_incl = 0.0
        for r, it in enumerate(items):
            q = it.quote
            tot_qty += it.quantity
            tot_excl += q.subtotal_excl_tax
            tot_incl += q.subtotal_incl_tax
            row_vals = [
                str(r + 1), it.drawing_no, it.material, it.effective_press_mode,
                f"{it.od:g}*{it.id_val:g}*{it.height:g}", str(it.quantity),
                f"{q.net_weight_g:.2f}", f"{q.blank_weight_g:.2f}",
                f"{q.material_cost:.2f}", f"{q.forming_sinter_cost:.2f}",
                f"{q.turning_milling_cost:.2f}", f"{q.grinding_polish_cost:.2f}",
                f"{q.unit_price_excl_tax:,.2f}", f"{q.unit_price_incl_tax:,.2f}",
                f"{q.subtotal_incl_tax:,.2f}",
            ]
            for c, val in enumerate(row_vals):
                cell = QTableWidgetItem(val)
                if c >= 5:
                    cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                else:
                    cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(r, c, cell)
        self.table.resizeColumnsToContents()

        self.lbl_cnt.setText(f"{len(items)} 项")
        self.lbl_qty.setText(f"{tot_qty:,} 件")
        self.lbl_excl.setText(f"¥{tot_excl:,.2f}")
        self.lbl_incl.setText(f"¥{tot_incl:,.2f}")

    def _export_excel_quote(self) -> None:
        items = [it for it in self._get_items() if it.selected]
        if not items:
            QMessageBox.warning(self, "无选中图纸", "请先在「批量图纸与报价总表」勾选至少一张图纸。")
            return
        cfg = self._get_config()
        qno = self.ed_qno.text().strip() or f"{cfg.quote_prefix}{dt.datetime.now().strftime('%Y%m%d-%H%M')}"
        default_path = str(get_default_output_dir() / f"机加工报价单_{qno}.xlsx")
        path, _ = QFileDialog.getSaveFileName(self, "导出全公式 Excel 报价单", default_path, "Excel 工作簿 (*.xlsx)")
        if not path:
            return
        cfg.default_author = self.ed_author.text().strip() or cfg.default_author
        out = export_quote_workbook(
            items, cfg, path,
            customer_name=self.ed_cust.text().strip() or cfg.default_customer_name,
            quote_no=qno,
        )
        QMessageBox.information(
            self, "导出成功",
            f"已成功导出全公式 4-Sheet 联动报价单：\n{out}\n\n"
            f"提示：在 Excel 或 WPS 中修改「参数与系数配置」或「报价计算明细」的浅蓝基础列，所有单价与合计将自动重算！"
        )

    def _trigger_batch_export(self) -> None:
        items = [it for it in self._get_items() if it.selected]
        if not items:
            QMessageBox.warning(self, "无选中图纸", "请先勾选至少一张图纸。")
            return
        out_dir = QFileDialog.getExistingDirectory(self, "选择批量交付输出目录", str(get_default_output_dir()))
        if not out_dir:
            return
        self.batch_export_requested.emit(
            out_dir,
            self.chk_proc.isChecked(),
            self.chk_bub.isChecked(),
            self.chk_rep.isChecked(),
        )
