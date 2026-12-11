"""步骤②：图纸识别与结构化审核（OCR/解析、删除客户信息、结构化识别表、人工审核签核）。"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Callable, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.drawing_exporter import export_recognition_table, export_recognized_drawing
from app.models import FEATURE_TYPE_OPTIONS, AppConfig, DrawingItem, FeatureAnnotation, RedactionMask, StageReview
from app.ocr_recognizer import recognize_drawing_item
from app.paths import get_default_output_dir
from app.pricing_engine import calculate_quote
from app.process_engine import compute_drawing_process
from app.ui.canvas_widget import DrawingCanvasWidget
from app.ui.review_bar import StageReviewBar


class Step2RecognizeTab(QWidget):
    """② 图纸识别与人工审核页。"""

    data_changed = Signal()
    batch_recognize_requested = Signal()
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

        # 顶部识别控制栏
        top = QHBoxLayout()
        top.addWidget(QLabel("识别引擎:"))
        self.cb_mode = QComboBox()
        self.cb_mode.addItem("纯离线 RapidOCR + 规则引擎", "offline_ocr")
        self.cb_mode.addItem("OCR + 本机 Ollama 混合", "hybrid")
        self.cb_mode.addItem("仅本机 Ollama 视觉", "ollama_vision")
        self.cb_mode.addItem("纯手工校对模式", "manual")
        self.cb_mode.currentIndexChanged.connect(self._on_mode_changed)

        btn_batch = QPushButton("批量识别全部选用图纸")
        btn_batch.clicked.connect(self.batch_recognize_requested.emit)

        btn_cur = QPushButton("重新识别当前图纸")
        btn_cur.setProperty("secondary", True)
        btn_cur.clicked.connect(self._recognize_current)

        btn_exp_img = QPushButton("导出识别标注图(.jpg)")
        btn_exp_img.setProperty("secondary", True)
        btn_exp_img.clicked.connect(self._export_rec_drawing)

        btn_exp = QPushButton("导出结构化识别结果表(.xlsx)")
        btn_exp.setProperty("success", True)
        btn_exp.clicked.connect(self._export_table)

        top.addWidget(self.cb_mode)
        top.addWidget(btn_batch)
        top.addWidget(btn_cur)
        top.addStretch(1)
        top.addWidget(btn_exp_img)
        top.addWidget(btn_exp)
        root.addLayout(top)

        # 中央三栏：左图纸清单 | 中间画布（缩放/拖动/加注释/脱敏） | 右侧结构化识别结果表
        split = QSplitter(Qt.Orientation.Horizontal)

        left_w = QWidget()
        ll = QVBoxLayout(left_w)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(QLabel("图纸清单:"))
        self.list_w = QListWidget()
        self.list_w.currentRowChanged.connect(self._on_row_changed)
        ll.addWidget(self.list_w, 1)
        left_w.setMaximumWidth(230)
        split.addWidget(left_w)

        self.canvas = DrawingCanvasWidget(mode="recognize", stage_key="recognize", editable=True)
        self.canvas.modified.connect(self.data_changed.emit)
        split.addWidget(self.canvas)

        right_w = QWidget()
        rl = QVBoxLayout(right_w)
        rl.setContentsMargins(0, 0, 0, 0)

        # 搜索筛选与识别计数摘要
        sr_row = QHBoxLayout()
        self.lbl_stat = QLabel("动态识别项数：0 项")
        self.lbl_stat.setStyleSheet("font-weight:700; color:#1E3A8A;")
        self.ed_filter = QLineEdit()
        self.ed_filter.setPlaceholderText("检索尺寸/类型/基准/备注...")
        self.ed_filter.textChanged.connect(self._load_tables)
        sr_row.addWidget(self.lbl_stat)
        sr_row.addWidget(self.ed_filter, 1)
        rl.addLayout(sr_row)

        self.sub_tabs = QTabWidget()
        # 子页1：结构化识别结果表
        t1_w = QWidget()
        t1_l = QVBoxLayout(t1_w)
        b_row = QHBoxLayout()
        b_add = QPushButton("+ 新增识别项")
        b_add.setProperty("secondary", True)
        b_add.clicked.connect(self._add_feat)
        b_del = QPushButton("- 删除选中项")
        b_del.setProperty("danger", True)
        b_del.clicked.connect(self._del_feat)
        b_row.addWidget(b_add)
        b_row.addWidget(b_del)
        b_row.addStretch(1)
        t1_l.addLayout(b_row)

        self.feat_table = QTableWidget(0, 11)
        self.feat_table.setHorizontalHeaderLabels(["#", "原图尺寸文本", "特征类型", "名义值", "上公差", "下公差", "基准", "转换后成品/工艺", "原图→加工图处理说明", "来源", "审核备注"])
        self.feat_table.cellChanged.connect(self._on_feat_changed)
        t1_l.addWidget(self.feat_table, 1)
        self.sub_tabs.addTab(t1_w, "结构化识别特征")

        # 子页2：识别到的技术要求
        t2_w = QWidget()
        t2_l = QVBoxLayout(t2_w)
        self.req_table = QTableWidget(0, 3)
        self.req_table.setHorizontalHeaderLabels(["类别", "标准中文标注", "原图提取依据"])
        t2_l.addWidget(self.req_table, 1)
        self.sub_tabs.addTab(t2_w, "图纸附带技术要求")

        # 子页3：原图→加工图分步处理流程
        t3_w = QWidget()
        t3_l = QVBoxLayout(t3_w)
        self.steps_table = QTableWidget(0, 4)
        self.steps_table.setHorizontalHeaderLabels(["步骤/特征", "原图依据", "应用规则", "转换结果"])
        t3_l.addWidget(self.steps_table, 1)
        self.sub_tabs.addTab(t3_w, "原图→加工图处理流程")

        rl.addWidget(self.sub_tabs, 1)
        split.addWidget(right_w)
        split.setSizes([200, 560, 520])
        root.addWidget(split, 1)

        # 底部人工审核栏
        self.review_bar = StageReviewBar("第②步 识图人工审核", "保存审核并进入第③步：气泡标注 →")
        self.review_bar.review_saved.connect(lambda _rv: self._on_review_saved())
        self.review_bar.next_requested.connect(self.next_requested.emit)
        root.addWidget(self.review_bar)

    def _on_mode_changed(self) -> None:
        cfg = self._get_config()
        cfg.recognition.mode = self.cb_mode.currentData() or "offline_ocr"

    def refresh_view(self, select_uid: str | None = None) -> None:
        cfg = self._get_config()
        idx = self.cb_mode.findData(cfg.recognition.mode)
        if idx >= 0:
            self.cb_mode.blockSignals(True)
            self.cb_mode.setCurrentIndex(idx)
            self.cb_mode.blockSignals(False)

        items = [it for it in self._get_items() if it.selected]
        target_uid = select_uid or (self._current_item.uid if self._current_item else None)
        self._loading = True
        self.list_w.clear()
        sel_row = 0 if items else -1
        for i, it in enumerate(items):
            rv = it.reviews.get("recognize")
            tag = f"[{rv.status}] " if rv else ""
            li = QListWidgetItem(f"{tag}{it.drawing_no or it.file_name} ({len(it.features)}项)")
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
            self.feat_table.setRowCount(0)
            self.req_table.setRowCount(0)
            self.steps_table.setRowCount(0)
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
        self.canvas.set_drawing(item, cfg, fit=True)
        self._load_tables()
        rv = item.reviews.setdefault("recognize", StageReview())
        self.review_bar.bind_review(rv, cfg.default_author)

    def _load_tables(self) -> None:
        item = self._current_item
        if not item:
            return
        kw = self.ed_filter.text().strip().lower()
        feats = [
            (i, f) for i, f in enumerate(item.features)
            if not kw or kw in f.raw_text.lower() or kw in f.feature_type.lower() or kw in f.datum.lower() or kw in f.remark.lower()
        ]
        if not item.recognized:
            self.lbl_stat.setText(
                f"状态：{item.status_text}（尚未识别，请点击“批量识别”或“重新识别当前图纸”）"
            )
        else:
            ser = f" | 族表:{item.series_code}" if item.series_code else ""
            self.lbl_stat.setText(
                f"动态识别：{len(item.features)} 项{ser} | 规格 {item.od:g}*{item.id_val:g}*{item.height:g} | 原图完整保留（图外无遮挡标注）"
            )

        self._loading = True
        self.feat_table.setRowCount(len(feats))
        for row_i, (orig_idx, f) in enumerate(feats):
            it_no = QTableWidgetItem(str(orig_idx + 1))
            it_no.setFlags(it_no.flags() & ~Qt.ItemFlag.ItemIsEditable)
            it_no.setData(Qt.ItemDataRole.UserRole, orig_idx)
            self.feat_table.setItem(row_i, 0, it_no)
            self.feat_table.setItem(row_i, 1, QTableWidgetItem(f.raw_text))

            cb = QComboBox()
            cb.addItems(FEATURE_TYPE_OPTIONS)
            if f.feature_type in FEATURE_TYPE_OPTIONS:
                cb.setCurrentText(f.feature_type)
            cb.currentTextChanged.connect(lambda val, feat=f: self._on_feat_type_changed(feat, val))
            self.feat_table.setCellWidget(row_i, 2, cb)

            self.feat_table.setItem(row_i, 3, QTableWidgetItem(f"{f.nominal:g}"))
            self.feat_table.setItem(row_i, 4, QTableWidgetItem(f"{f.tol_upper:g}"))
            self.feat_table.setItem(row_i, 5, QTableWidgetItem(f"{f.tol_lower:g}"))
            self.feat_table.setItem(row_i, 6, QTableWidgetItem(f.datum))
            conv_s = " / ".join(x for x in (f.std_annotation, f.grind_text, f.process_text) if x and x != f.raw_text)
            it_conv = QTableWidgetItem(conv_s or f.process_text or "-")
            it_conv.setFlags(it_conv.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.feat_table.setItem(row_i, 7, it_conv)
            it_note = QTableWidgetItem(f.transform_note or f.rule_basis or "-")
            it_note.setFlags(it_note.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.feat_table.setItem(row_i, 8, it_note)
            it_src = QTableWidgetItem(f.source)
            it_src.setFlags(it_src.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.feat_table.setItem(row_i, 9, it_src)
            self.feat_table.setItem(row_i, 10, QTableWidgetItem(f.remark))

        self.feat_table.resizeColumnsToContents()
        self.feat_table.setColumnWidth(0, 34)
        self.feat_table.setColumnWidth(2, 106)

        self.req_table.setRowCount(len(item.requirements))
        for r, req in enumerate(item.requirements):
            self.req_table.setItem(r, 0, QTableWidgetItem(req.category))
            self.req_table.setItem(r, 1, QTableWidgetItem(req.annotation_text))
            self.req_table.setItem(r, 2, QTableWidgetItem(req.source_text))
        self.req_table.resizeColumnsToContents()

        self.steps_table.setRowCount(len(item.transform_steps))
        for r, st in enumerate(item.transform_steps):
            for c, key in enumerate(("step", "source", "rule", "result")):
                cell = QTableWidgetItem(st.get(key, ""))
                cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.steps_table.setItem(r, c, cell)
        self.steps_table.resizeColumnsToContents()
        self._loading = False

    def _on_feat_type_changed(self, feat: FeatureAnnotation, val: str) -> None:
        if self._loading or not self._current_item:
            return
        feat.feature_type = val
        compute_drawing_process(self._current_item, self._get_config())
        self.data_changed.emit()

    def _on_feat_changed(self, row: int, col: int) -> None:
        if self._loading or not self._current_item:
            return
        orig_idx = self.feat_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        if orig_idx is None or orig_idx >= len(self._current_item.features):
            return
        feat = self._current_item.features[orig_idx]
        txt = (self.feat_table.item(row, col).text() or "").strip()
        try:
            if col == 1:
                feat.raw_text = txt
            elif col == 3:
                feat.nominal = float(txt)
            elif col == 4:
                feat.tol_upper = float(txt)
            elif col == 5:
                feat.tol_lower = float(txt)
            elif col == 6:
                feat.datum = txt
            elif col == 10:
                feat.remark = txt
            else:
                return
        except ValueError:
            self._load_tables()
            return
        compute_drawing_process(self._current_item, self._get_config())
        calculate_quote(self._current_item, self._get_config())
        self.data_changed.emit()

    def _add_feat(self) -> None:
        if not self._current_item:
            return
        self._current_item.features.append(
            FeatureAnnotation(
                id=uuid.uuid4().hex[:8],
                bubble_no=len(self._current_item.features) + 1,
                raw_text="新增识别特征",
                feature_type="其他尺寸",
                nominal=0.0,
                source="manual",
            )
        )
        compute_drawing_process(self._current_item, self._get_config())
        self._load_tables()
        self.canvas.redraw_overlays()
        self.data_changed.emit()

    def _del_feat(self) -> None:
        if not self._current_item:
            return
        row = self.feat_table.currentRow()
        if row < 0:
            return
        orig_idx = self.feat_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        if 0 <= orig_idx < len(self._current_item.features):
            self._current_item.features.pop(orig_idx)
            compute_drawing_process(self._current_item, self._get_config())
            self._load_tables()
            self.canvas.redraw_overlays()
            self.data_changed.emit()

    def _recognize_current(self) -> None:
        if not self._current_item:
            return
        try:
            recognize_drawing_item(self._current_item, self._get_config())
            self.load_item(self._current_item)
            self.data_changed.emit()
        except Exception as exc:
            QMessageBox.critical(self, "识别出错", f"当前图纸识别失败：\n{exc}")

    def _auto_redact_customer(self) -> None:
        if not self._current_item:
            return
        item = self._current_item
        if not item.redactions:
            item.redactions = [
                RedactionMask(id=uuid.uuid4().hex[:8], x=0.68, y=0.88, w=0.14, h=0.08),
                RedactionMask(id=uuid.uuid4().hex[:8], x=0.28, y=0.90, w=0.40, h=0.06),
            ]
        item.customer_info_removed = True
        self._load_tables()
        self.canvas.redraw_overlays()
        self.data_changed.emit()
        QMessageBox.information(self, "已删除客户信息", "已在图纸客户 Logo 与版权声明区域生成白色脱敏遮罩，您可在画布上拖动或右键调整遮罩位置。")

    def _export_rec_drawing(self) -> None:
        if not self._current_item:
            return
        default_p = str(get_default_output_dir() / f"识别标注图_{self._current_item.drawing_no or Path(self._current_item.file_name).stem}.jpg")
        path, _ = QFileDialog.getSaveFileName(self, "导出识别标注图", default_p, "JPEG (*.jpg);;PDF (*.pdf)")
        if not path:
            return
        fmt = "pdf" if path.lower().endswith(".pdf") else "jpg"
        export_recognized_drawing(self._current_item, self._get_config(), path, fmt=fmt)
        QMessageBox.information(self, "导出成功", f"已导出识别标注图至：\n{path}")

    def _export_table(self) -> None:
        if not self._current_item:
            return
        default_p = str(get_default_output_dir() / f"结构化识别结果_{self._current_item.drawing_no or Path(self._current_item.file_name).stem}.xlsx")
        path, _ = QFileDialog.getSaveFileName(self, "导出结构化识别结果表", default_p, "Excel (*.xlsx)")
        if not path:
            return
        export_recognition_table(self._current_item, self._get_config(), path)
        QMessageBox.information(self, "导出成功", f"已导出结构化识别结果表至：\n{path}")

    def _on_review_saved(self) -> None:
        if self._current_item:
            self.refresh_view(self._current_item.uid)
        self.data_changed.emit()
