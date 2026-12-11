"""页签1：批量图纸扫描、识别与可编辑报价总表。"""

from __future__ import annotations

from typing import Callable, List

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.models import (
    PRESS_MODE_OPTIONS,
    SURFACE_POLISH_OPTIONS,
    AppConfig,
    DrawingItem,
)
from app.pricing_engine import calculate_quote
from app.process_engine import compute_drawing_process


class BatchTab(QWidget):
    """批量导入与报价总表页签。"""

    open_drawing_requested = Signal(str)  # uid
    data_changed = Signal()
    recognize_selected_requested = Signal()

    COLS = [
        "选用", "图号", "文件名", "客户单位", "材质", "压制方式",
        "外径", "内径", "总高", "数量", "最严公差", "粗糙度Ra",
        "抛光/光带", "全磨", "不含税单价", "含税小计", "识别状态",
    ]

    def __init__(self, get_config: Callable[[], AppConfig], get_items: Callable[[], List[DrawingItem]], parent=None):
        super().__init__(parent)
        self._get_config = get_config
        self._get_items = get_items
        self._building = False
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        # 顶部筛选与批量修改栏
        bar = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索图号 / 文件名 / 客户单位 / 材质...")
        self.search_edit.textChanged.connect(self.refresh_table)

        btn_all = QPushButton("全选")
        btn_all.setProperty("secondary", True)
        btn_all.clicked.connect(lambda: self._set_all_selected(True))

        btn_none = QPushButton("全不选")
        btn_none.setProperty("secondary", True)
        btn_none.clicked.connect(lambda: self._set_all_selected(False))

        self.batch_mat_combo = QComboBox()
        self.batch_mat_combo.setMinimumWidth(160)
        btn_apply_mat = QPushButton("批量改材质")
        btn_apply_mat.setProperty("secondary", True)
        btn_apply_mat.clicked.connect(self._apply_batch_material)

        self.batch_qty_spin = QSpinBox()
        self.batch_qty_spin.setRange(1, 1000000)
        self.batch_qty_spin.setValue(100)
        btn_apply_qty = QPushButton("批量改数量")
        btn_apply_qty.setProperty("secondary", True)
        btn_apply_qty.clicked.connect(self._apply_batch_qty)

        self.batch_unit_edit = QLineEdit()
        self.batch_unit_edit.setPlaceholderText("客户单位(如K160/A01)")
        self.batch_unit_edit.setMaximumWidth(140)
        btn_apply_unit = QPushButton("批量设单位")
        btn_apply_unit.setProperty("secondary", True)
        btn_apply_unit.clicked.connect(self._apply_batch_unit)

        btn_rec = QPushButton("识别选中图纸")
        btn_rec.clicked.connect(self.recognize_selected_requested.emit)

        bar.addWidget(QLabel("筛选:"))
        bar.addWidget(self.search_edit, 2)
        bar.addWidget(btn_all)
        bar.addWidget(btn_none)
        bar.addWidget(self.batch_mat_combo)
        bar.addWidget(btn_apply_mat)
        bar.addWidget(self.batch_qty_spin)
        bar.addWidget(btn_apply_qty)
        bar.addWidget(self.batch_unit_edit)
        bar.addWidget(btn_apply_unit)
        bar.addWidget(btn_rec)
        layout.addLayout(bar)

        # 表格
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.cellChanged.connect(self._on_cell_changed)
        self.table.cellDoubleClicked.connect(self._on_double_click)
        layout.addWidget(self.table, 1)

        # 底部提示与统计条
        foot = QHBoxLayout()
        self.summary_label = QLabel("请点击顶部工具栏「选择图纸文件夹」加载图纸。双击任意行可进入图纸交互标注工作台。")
        foot.addWidget(self.summary_label, 1)
        layout.addLayout(foot)

    def _reload_material_combo(self) -> None:
        cfg = self._get_config()
        cur = self.batch_mat_combo.currentText()
        self.batch_mat_combo.clear()
        for m in cfg.materials:
            self.batch_mat_combo.addItem(m.name)
        idx = self.batch_mat_combo.findText(cur)
        if idx >= 0:
            self.batch_mat_combo.setCurrentIndex(idx)

    def refresh_table(self) -> None:
        self._reload_material_combo()
        cfg = self._get_config()
        items = self._get_items()
        kw = self.search_edit.text().strip().lower()
        mat_names = [m.name for m in cfg.materials]

        visible = [
            it for it in items
            if not kw or kw in it.drawing_no.lower() or kw in it.file_name.lower()
            or kw in it.customer_unit.lower() or kw in it.material.lower()
        ]

        self._building = True
        self.table.setRowCount(len(visible))
        tot_qty = 0
        tot_incl = 0.0
        sel_cnt = 0

        for r, item in enumerate(visible):
            if item.selected:
                sel_cnt += 1
                tot_qty += item.quantity
                tot_incl += item.quote.subtotal_incl_tax

            # 0 勾选
            chk = QCheckBox()
            chk.setChecked(item.selected)
            chk.stateChanged.connect(lambda state, it=item: self._on_check_changed(it, state))
            w_chk = QWidget()
            hl = QHBoxLayout(w_chk)
            hl.setContentsMargins(0, 0, 0, 0)
            hl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            hl.addWidget(chk)
            self.table.setCellWidget(r, 0, w_chk)

            # 1 图号
            it_dno = QTableWidgetItem(item.drawing_no)
            it_dno.setData(Qt.ItemDataRole.UserRole, item.uid)
            self.table.setItem(r, 1, it_dno)

            # 2 文件名（只读）
            it_fn = QTableWidgetItem(item.rel_path)
            it_fn.setFlags(it_fn.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(r, 2, it_fn)

            # 3 客户单位
            self.table.setItem(r, 3, QTableWidgetItem(item.customer_unit))

            # 4 材质下拉
            cb_mat = QComboBox()
            cb_mat.addItems(mat_names)
            if item.material in mat_names:
                cb_mat.setCurrentText(item.material)
            cb_mat.currentTextChanged.connect(lambda val, it=item: self._on_combo_changed(it, "material", val))
            self.table.setCellWidget(r, 4, cb_mat)

            # 5 压制方式下拉
            cb_press = QComboBox()
            cb_press.addItems(PRESS_MODE_OPTIONS)
            if item.press_mode in PRESS_MODE_OPTIONS:
                cb_press.setCurrentText(item.press_mode)
            cb_press.currentTextChanged.connect(lambda val, it=item: self._on_combo_changed(it, "press_mode", val))
            self.table.setCellWidget(r, 5, cb_press)

            # 6..11 数值输入
            num_vals = [
                (6, f"{item.od:.2f}"),
                (7, f"{item.id_val:.2f}"),
                (8, f"{item.height:.2f}"),
                (9, str(item.quantity)),
                (10, f"{item.tightest_dim_tol:.3f}"),
                (11, f"{item.surface_ra:.2f}"),
            ]
            for c, s in num_vals:
                ti = QTableWidgetItem(s)
                ti.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(r, c, ti)

            # 12 抛光/光带下拉
            cb_pol = QComboBox()
            cb_pol.addItems(SURFACE_POLISH_OPTIONS)
            if item.polish_level in SURFACE_POLISH_OPTIONS:
                cb_pol.setCurrentText(item.polish_level)
            cb_pol.currentTextChanged.connect(lambda val, it=item: self._on_combo_changed(it, "polish_level", val))
            self.table.setCellWidget(r, 12, cb_pol)

            # 13 全磨勾选
            chk_fg = QCheckBox()
            chk_fg.setChecked(item.is_full_grind)
            chk_fg.stateChanged.connect(lambda state, it=item: self._on_full_grind_changed(it, state))
            w_fg = QWidget()
            hl2 = QHBoxLayout(w_fg)
            hl2.setContentsMargins(0, 0, 0, 0)
            hl2.setAlignment(Qt.AlignmentFlag.AlignCenter)
            hl2.addWidget(chk_fg)
            self.table.setCellWidget(r, 13, w_fg)

            # 14 不含税单价（只读）
            it_up = QTableWidgetItem(f"{item.quote.unit_price_excl_tax:,.2f}")
            it_up.setFlags(it_up.flags() & ~Qt.ItemFlag.ItemIsEditable)
            it_up.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(r, 14, it_up)

            # 15 含税小计（只读）
            it_sub = QTableWidgetItem(f"{item.quote.subtotal_incl_tax:,.2f}")
            it_sub.setFlags(it_sub.flags() & ~Qt.ItemFlag.ItemIsEditable)
            it_sub.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(r, 15, it_sub)

            # 16 状态（只读）
            it_st = QTableWidgetItem(item.status_text)
            it_st.setFlags(it_st.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(r, 16, it_st)

        self.table.resizeColumnsToContents()
        self.table.setColumnWidth(0, 48)
        self.table.setColumnWidth(2, 210)
        self.table.setColumnWidth(4, 165)
        self.table.setColumnWidth(5, 130)
        self.table.setColumnWidth(12, 145)
        self.table.setColumnWidth(13, 48)
        self._building = False

        self.summary_label.setText(
            f"共 {len(items)} 张图纸 | 当前显示 {len(visible)} 张 | 已勾选 {sel_cnt} 张 | "
            f"勾选总数量 {tot_qty} 件 | 勾选含税总金额 ¥{tot_incl:,.2f}（双击任意行进入交互标注工作台）"
        )

    def _find_item_by_row(self, row: int) -> DrawingItem | None:
        cell = self.table.item(row, 1)
        if not cell:
            return None
        uid = cell.data(Qt.ItemDataRole.UserRole)
        for it in self._get_items():
            if it.uid == uid:
                return it
        return None

    def _on_check_changed(self, item: DrawingItem, state: int) -> None:
        if self._building:
            return
        item.selected = state == Qt.CheckState.Checked.value
        self.data_changed.emit()

    def _on_full_grind_changed(self, item: DrawingItem, state: int) -> None:
        if self._building:
            return
        item.is_full_grind = state == Qt.CheckState.Checked.value
        cfg = self._get_config()
        compute_drawing_process(item, cfg)
        calculate_quote(item, cfg)
        self.refresh_table()
        self.data_changed.emit()

    def _on_combo_changed(self, item: DrawingItem, attr: str, val: str) -> None:
        if self._building:
            return
        setattr(item, attr, val)
        cfg = self._get_config()
        compute_drawing_process(item, cfg)
        calculate_quote(item, cfg)
        self.refresh_table()
        self.data_changed.emit()

    def _on_cell_changed(self, row: int, col: int) -> None:
        if self._building:
            return
        item = self._find_item_by_row(row)
        if not item:
            return
        text = (self.table.item(row, col).text() or "").strip()
        try:
            if col == 1:
                item.drawing_no = text
            elif col == 3:
                item.customer_unit = text
            elif col == 6:
                item.od = max(0.5, float(text))
            elif col == 7:
                item.id_val = max(0.0, float(text))
            elif col == 8:
                item.height = max(0.2, float(text))
            elif col == 9:
                item.quantity = max(1, int(float(text)))
            elif col == 10:
                item.tightest_dim_tol = max(0.001, float(text))
            elif col == 11:
                item.surface_ra = max(0.02, float(text))
            else:
                return
        except ValueError:
            self.refresh_table()
            return

        cfg = self._get_config()
        compute_drawing_process(item, cfg)
        calculate_quote(item, cfg)
        self.refresh_table()
        self.data_changed.emit()

    def _on_double_click(self, row: int, _col: int) -> None:
        item = self._find_item_by_row(row)
        if item:
            self.open_drawing_requested.emit(item.uid)

    def _set_all_selected(self, flag: bool) -> None:
        for it in self._get_items():
            it.selected = flag
        self.refresh_table()
        self.data_changed.emit()

    def _apply_batch_material(self) -> None:
        mat = self.batch_mat_combo.currentText()
        if not mat:
            return
        cfg = self._get_config()
        cnt = 0
        for it in self._get_items():
            if it.selected:
                it.material = mat
                compute_drawing_process(it, cfg)
                calculate_quote(it, cfg)
                cnt += 1
        self.refresh_table()
        self.data_changed.emit()
        if cnt == 0:
            QMessageBox.information(self, "提示", "请先勾选至少一张图纸。")

    def _apply_batch_qty(self) -> None:
        qty = self.batch_qty_spin.value()
        cfg = self._get_config()
        for it in self._get_items():
            if it.selected:
                it.quantity = qty
                calculate_quote(it, cfg)
        self.refresh_table()
        self.data_changed.emit()

    def _apply_batch_unit(self) -> None:
        unit = self.batch_unit_edit.text().strip()
        cfg = self._get_config()
        for it in self._get_items():
            if it.selected:
                it.customer_unit = unit
                compute_drawing_process(it, cfg)
                calculate_quote(it, cfg)
        self.refresh_table()
        self.data_changed.emit()
