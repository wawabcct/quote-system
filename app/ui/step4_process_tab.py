"""步骤④：车铣工艺试算与人工审核（查看气泡图 + 自定义材质/成品尺寸/工艺参数 + 规则核对）。"""

from __future__ import annotations

from typing import Callable, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.models import (
    FEATURE_TYPE_OPTIONS,
    PART_CATEGORY_OPTIONS,
    PRESS_MODE_OPTIONS,
    AppConfig,
    DrawingItem,
    FeatureAnnotation,
    StageReview,
)
from app.pricing_engine import calculate_quote
from app.process_engine import compute_drawing_process
from app.ui.canvas_widget import DrawingCanvasWidget
from app.ui.review_bar import StageReviewBar


class Step4ProcessTab(QWidget):
    """④ 工艺计算与人工审核页。"""

    data_changed = Signal()
    open_settings_requested = Signal()
    next_requested = Signal()

    def __init__(self, get_config: Callable[[], AppConfig], get_items: Callable[[], List[DrawingItem]], parent=None):
        super().__init__(parent)
        self._get_config = get_config
        self._get_items = get_items
        self._current_item: Optional[DrawingItem] = None
        self._loading = False
        self._init_ui()

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        top = QHBoxLayout()
        top.addWidget(QLabel("④ 工艺试算与人工审核（左：气泡图参考，可缩放/拖动/加注释 | 右：材质/尺寸/工艺参数与车铣试算明细）："))
        top.addStretch(1)
        btn_std = QPushButton("自定义标准余量表 / 收缩比 / 规则库")
        btn_std.setProperty("secondary", True)
        btn_std.clicked.connect(self.open_settings_requested.emit)
        top.addWidget(btn_std)
        root.addLayout(top)

        split = QSplitter(Qt.Orientation.Horizontal)

        # 左：图纸清单
        left_w = QWidget()
        ll = QVBoxLayout(left_w)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(QLabel("图纸列表:"))
        self.list_w = QListWidget()
        self.list_w.currentRowChanged.connect(self._on_row_changed)
        ll.addWidget(self.list_w, 1)
        left_w.setMaximumWidth(210)
        split.addWidget(left_w)

        # 中：气泡图参考画布
        self.canvas = DrawingCanvasWidget(mode="process_ref", stage_key="process", editable=True)
        self.canvas.modified.connect(self.data_changed.emit)
        split.addWidget(self.canvas)

        # 右：工艺参数区 + 试算表 + 白话规则说明
        right_w = QWidget()
        rl = QVBoxLayout(right_w)
        rl.setContentsMargins(0, 0, 0, 0)

        grp = QGroupBox("自定义材质、成品尺寸与工艺参数（改后实时重算车铣尺寸）")
        form = QFormLayout(grp)
        self.cb_mat = QComboBox()
        self.cb_press = QComboBox()
        self.cb_press.addItems(PRESS_MODE_OPTIONS)
        self.cb_part_cat = QComboBox()
        self.cb_part_cat.addItems(PART_CATEGORY_OPTIONS)

        self.sp_od = QDoubleSpinBox(); self.sp_od.setRange(0.5, 2500); self.sp_od.setDecimals(2)
        self.sp_id = QDoubleSpinBox(); self.sp_id.setRange(0.0, 2400); self.sp_id.setDecimals(2)
        self.sp_h = QDoubleSpinBox(); self.sp_h.setRange(0.2, 1500); self.sp_h.setDecimals(2)
        self.chk_fg = QCheckBox("全磨单位")
        self.chk_dg = QCheckBox("双面磨")
        self.chk_gr = QCheckBox("撑石墨棒")
        self.chk_crane = QCheckBox("克兰缩公差与抛光磨余量")

        row_m = QHBoxLayout()
        row_m.addWidget(QLabel("材质")); row_m.addWidget(self.cb_mat, 1)
        row_m.addWidget(QLabel("成型")); row_m.addWidget(self.cb_press, 1)
        row_m.addWidget(QLabel("分类")); row_m.addWidget(self.cb_part_cat, 1)
        form.addRow("材料与成型:", row_m)

        row_d = QHBoxLayout()
        row_d.addWidget(QLabel("外径")); row_d.addWidget(self.sp_od)
        row_d.addWidget(QLabel("内径")); row_d.addWidget(self.sp_id)
        row_d.addWidget(QLabel("总高")); row_d.addWidget(self.sp_h)
        form.addRow("成品尺寸(mm):", row_d)

        row_c = QHBoxLayout()
        row_c.addWidget(self.chk_fg); row_c.addWidget(self.chk_dg)
        row_c.addWidget(self.chk_gr); row_c.addWidget(self.chk_crane)
        form.addRow("工艺选项:", row_c)

        self.lbl_summary = QLabel("工艺摘要")
        self.lbl_summary.setStyleSheet("background:#EFF6FF; color:#1E3A8A; padding:5px 8px; border-radius:4px; font-weight:600;")
        form.addRow(self.lbl_summary)
        rl.addWidget(grp)

        for w in (self.cb_mat, self.cb_press, self.cb_part_cat):
            w.currentTextChanged.connect(self._on_param_edited)
        for w in (self.sp_od, self.sp_id, self.sp_h):
            w.valueChanged.connect(self._on_param_edited)
        for w in (self.chk_fg, self.chk_dg, self.chk_gr, self.chk_crane):
            w.stateChanged.connect(self._on_param_edited)

        sub = QTabWidget()
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(["气泡#", "原图尺寸", "特征类型", "名义值", "需磨", "车铣试算尺寸", "磨削/内控公差", "计算规则依据"])
        self.table.cellChanged.connect(self._on_table_changed)
        sub.addTab(self.table, "车铣尺寸试算明细（可修改）")

        self.audit_edit = QPlainTextEdit()
        self.audit_edit.setReadOnly(True)
        sub.addTab(self.audit_edit, "白话工艺规则核对清单")
        rl.addWidget(sub, 1)

        split.addWidget(right_w)
        split.setSizes([180, 500, 620])
        root.addWidget(split, 1)

        self.review_bar = StageReviewBar("第④步 工艺计算审核", "保存审核并进入第⑤步：加工图纸确认 →")
        self.review_bar.review_saved.connect(lambda _rv: self._on_review_saved())
        self.review_bar.next_requested.connect(self.next_requested.emit)
        root.addWidget(self.review_bar)

    def refresh_view(self, select_uid: str | None = None) -> None:
        cfg = self._get_config()
        items = [it for it in self._get_items() if it.selected]
        target_uid = select_uid or (self._current_item.uid if self._current_item else None)

        self._loading = True
        self.cb_mat.clear()
        self.cb_mat.addItems([m.name for m in cfg.materials])
        self.list_w.clear()
        sel_row = 0 if items else -1
        for i, it in enumerate(items):
            rv = it.reviews.get("process")
            tag = f"[{rv.status}] " if rv else ""
            li = QListWidgetItem(f"{tag}{it.drawing_no or it.file_name}")
            li.setData(Qt.ItemDataRole.UserRole, it.uid)
            self.list_w.addItem(li)
            if it.uid == target_uid:
                sel_row = i
        self._loading = False
        if sel_row >= 0:
            self.list_w.setCurrentRow(sel_row)
            self.load_item(items[sel_row])
        else:
            self._current_item = None
            self.canvas.set_drawing(None, cfg)
            self.table.setRowCount(0)
            self.review_bar.bind_review(None)

    def _on_row_changed(self, row: int) -> None:
        if self._loading or row < 0:
            return
        uid = self.list_w.item(row).data(Qt.ItemDataRole.UserRole)
        for it in self._get_items():
            if it.uid == uid:
                self.load_item(it)
                break

    def load_item(self, item: DrawingItem) -> None:
        self._current_item = item
        cfg = self._get_config()
        compute_drawing_process(item, cfg)

        self._loading = True
        self.cb_mat.setCurrentText(item.material)
        self.cb_press.setCurrentText(item.press_mode)
        self.cb_part_cat.setCurrentText(item.part_category)
        self.sp_od.setValue(item.od)
        self.sp_id.setValue(item.id_val)
        self.sp_h.setValue(item.height)
        self.chk_fg.setChecked(item.is_full_grind)
        self.chk_dg.setChecked(item.is_double_grind)
        self.chk_gr.setChecked(item.use_graphite_rod)
        self.chk_crane.setChecked(item.is_crane_customer)
        self._loading = False

        self.canvas.set_drawing(item, cfg, fit=True)
        self._refresh_table_and_logs()
        rv = item.reviews.setdefault("process", StageReview())
        self.review_bar.bind_review(rv, cfg.default_author)

    def _refresh_table_and_logs(self) -> None:
        item = self._current_item
        if not item:
            return
        self.lbl_summary.setText(item.process_summary)
        self.audit_edit.setPlainText(item.rule_audit_log)

        self._loading = True
        self.table.setRowCount(len(item.features))
        for r, f in enumerate(item.features):
            it_no = QTableWidgetItem(str(f.bubble_no or r + 1))
            it_no.setFlags(it_no.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(r, 0, it_no)
            self.table.setItem(r, 1, QTableWidgetItem(f.raw_text))

            cb = QComboBox()
            cb.addItems(FEATURE_TYPE_OPTIONS)
            if f.feature_type in FEATURE_TYPE_OPTIONS:
                cb.setCurrentText(f.feature_type)
            cb.currentTextChanged.connect(lambda val, feat=f: self._on_feat_type_changed(feat, val))
            self.table.setCellWidget(r, 2, cb)

            self.table.setItem(r, 3, QTableWidgetItem(f"{f.nominal:g}"))

            chk = QCheckBox()
            chk.setChecked(f.need_grind)
            chk.stateChanged.connect(lambda st, feat=f: self._on_feat_grind_changed(feat, st))
            w_chk = QWidget()
            hl = QHBoxLayout(w_chk); hl.setContentsMargins(0, 0, 0, 0); hl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            hl.addWidget(chk)
            self.table.setCellWidget(r, 4, w_chk)

            self.table.setItem(r, 5, QTableWidgetItem(f.process_text))
            self.table.setItem(r, 6, QTableWidgetItem(" ".join(x for x in (f.grind_text, f.shrunk_tol_text) if x)))
            it_basis = QTableWidgetItem(f.rule_basis)
            it_basis.setFlags(it_basis.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(r, 7, it_basis)
        self.table.resizeColumnsToContents()
        self.table.setColumnWidth(0, 44)
        self.table.setColumnWidth(2, 108)
        self.table.setColumnWidth(4, 42)
        self._loading = False

    def _on_param_edited(self) -> None:
        if self._loading or not self._current_item:
            return
        item = self._current_item
        item.material = self.cb_mat.currentText()
        item.press_mode = self.cb_press.currentText()
        item.part_category = self.cb_part_cat.currentText()
        item.od = self.sp_od.value()
        item.id_val = self.sp_id.value()
        item.height = self.sp_h.value()
        item.is_full_grind = self.chk_fg.isChecked()
        item.is_double_grind = self.chk_dg.isChecked()
        item.use_graphite_rod = self.chk_gr.isChecked()
        item.is_crane_customer = self.chk_crane.isChecked()

        cfg = self._get_config()
        compute_drawing_process(item, cfg)
        calculate_quote(item, cfg)
        self._refresh_table_and_logs()
        self.data_changed.emit()

    def _on_feat_type_changed(self, feat: FeatureAnnotation, val: str) -> None:
        if self._loading or not self._current_item:
            return
        feat.feature_type = val
        compute_drawing_process(self._current_item, self._get_config())
        self._refresh_table_and_logs()
        self.data_changed.emit()

    def _on_feat_grind_changed(self, feat: FeatureAnnotation, state: int) -> None:
        if self._loading or not self._current_item:
            return
        feat.need_grind = state == Qt.CheckState.Checked.value
        compute_drawing_process(self._current_item, self._get_config())
        self._refresh_table_and_logs()
        self.data_changed.emit()

    def _on_table_changed(self, row: int, col: int) -> None:
        if self._loading or not self._current_item or row >= len(self._current_item.features):
            return
        feat = self._current_item.features[row]
        txt = (self.table.item(row, col).text() or "").strip()
        if col == 1:
            feat.raw_text = txt
        elif col == 3:
            try:
                feat.nominal = float(txt)
            except ValueError:
                self._refresh_table_and_logs()
                return
        elif col == 5:
            # 支持人工直接改写工艺文本
            feat.process_text = txt
            self.data_changed.emit()
            return
        elif col == 6:
            feat.grind_text = txt
            self.data_changed.emit()
            return
        else:
            return
        compute_drawing_process(self._current_item, self._get_config())
        self._refresh_table_and_logs()
        self.data_changed.emit()

    def _on_review_saved(self) -> None:
        if self._current_item:
            self.refresh_view(self._current_item.uid)
        self.data_changed.emit()
