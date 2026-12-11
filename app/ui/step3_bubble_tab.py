"""步骤③：气泡标注与「原图纸 vs 气泡图」对比人工审核。"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Callable, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.drawing_exporter import export_bubble_drawing, export_inspection_report
from app.models import AppConfig, DrawingItem, FeatureAnnotation, StageReview
from app.ocr_recognizer import _deconflict_positions, load_drawing_image
from app.paths import get_default_output_dir
from app.process_engine import compute_drawing_process
from app.ui.canvas_widget import DualCompareCanvasWidget
from app.ui.review_bar import StageReviewBar


class Step3BubbleTab(QWidget):
    """③ 气泡标注与原图对比审核页。"""

    data_changed = Signal()
    recognize_requested = Signal()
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

        # 工具栏
        top = QHBoxLayout()
        self.btn_rec_now = QPushButton("立即识别当前图纸并生成气泡")
        self.btn_rec_now.clicked.connect(self.recognize_requested.emit)

        btn_rearrange = QPushButton("自动防重叠重排气泡")
        btn_rearrange.setProperty("secondary", True)
        btn_rearrange.clicked.connect(self._rearrange_bubbles)

        btn_exp_pdf = QPushButton("导出气泡图 (PDF)")
        btn_exp_pdf.setProperty("success", True)
        btn_exp_pdf.clicked.connect(lambda: self._export_bubble("pdf"))

        btn_exp_jpg = QPushButton("导出气泡图 (JPG)")
        btn_exp_jpg.setProperty("success", True)
        btn_exp_jpg.clicked.connect(lambda: self._export_bubble("jpg"))

        btn_exp_rep = QPushButton("导出全尺寸检验报告 (.xlsx)")
        btn_exp_rep.setProperty("success", True)
        btn_exp_rep.clicked.connect(self._export_report)

        top.addWidget(QLabel("③ 气泡标注对比审核（左：原图纸  右：气泡标注图）："))
        top.addWidget(self.btn_rec_now)
        top.addStretch(1)
        top.addWidget(btn_rearrange)
        top.addWidget(btn_exp_pdf)
        top.addWidget(btn_exp_jpg)
        top.addWidget(btn_exp_rep)
        root.addLayout(top)

        # 中央布局：左图纸列表 | 中双图对比画布 | 右气泡清单表
        split = QSplitter(Qt.Orientation.Horizontal)

        left_w = QWidget()
        ll = QVBoxLayout(left_w)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(QLabel("图纸列表:"))
        self.list_w = QListWidget()
        self.list_w.currentRowChanged.connect(self._on_row_changed)
        ll.addWidget(self.list_w, 1)
        left_w.setMaximumWidth(210)
        split.addWidget(left_w)

        self.compare_canvas = DualCompareCanvasWidget(self)
        self.compare_canvas.modified.connect(self.data_changed.emit)
        self.compare_canvas.bubble_added.connect(self._on_bubble_added_at)
        split.addWidget(self.compare_canvas)

        right_w = QWidget()
        rl = QVBoxLayout(right_w)
        rl.setContentsMargins(0, 0, 0, 0)
        b_row = QHBoxLayout()
        btn_add = QPushButton("+ 新增气泡")
        btn_add.setProperty("secondary", True)
        btn_add.clicked.connect(lambda: self._on_bubble_added_at(0.5, 0.5))
        btn_del = QPushButton("- 删除选中气泡")
        btn_del.setProperty("danger", True)
        btn_del.clicked.connect(self._del_selected_bubble)
        b_row.addWidget(btn_add)
        b_row.addWidget(btn_del)
        b_row.addStretch(1)
        rl.addLayout(b_row)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["气泡#", "显示", "原图标注", "特征类型", "转换后成品/工艺", "原图→加工图说明", "备注"])
        self.table.cellChanged.connect(self._on_table_changed)
        rl.addWidget(self.table, 1)
        right_w.setMinimumWidth(340)
        right_w.setMaximumWidth(520)
        split.addWidget(right_w)
        split.setSizes([180, 740, 400])
        root.addWidget(split, 1)

        # 底部人工审核栏
        self.review_bar = StageReviewBar("第③步 气泡图对比审核", "保存审核并进入第④步：工艺计算 →")
        self.review_bar.review_saved.connect(lambda _rv: self._on_review_saved())
        self.review_bar.next_requested.connect(self.next_requested.emit)
        root.addWidget(self.review_bar)

    def refresh_view(self, select_uid: str | None = None) -> None:
        cfg = self._get_config()
        items = [it for it in self._get_items() if it.selected]
        target_uid = select_uid or (self._current_item.uid if self._current_item else None)
        self._loading = True
        self.list_w.clear()
        sel_row = 0 if items else -1
        for i, it in enumerate(items):
            rv = it.reviews.get("bubble")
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
            self.compare_canvas.set_drawing(None, cfg)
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
        self.compare_canvas.set_drawing(item, cfg)
        self._load_table()
        rv = item.reviews.setdefault("bubble", StageReview())
        self.review_bar.bind_review(rv, cfg.default_author)

    def _load_table(self) -> None:
        item = self._current_item
        if not item:
            return
        self._loading = True
        self.btn_rec_now.setVisible(not item.recognized or len(item.features) == 0)
        self.table.setRowCount(len(item.features))
        for r, feat in enumerate(item.features):
            feat.bubble_no = r + 1
            it_no = QTableWidgetItem(str(feat.bubble_no))
            it_no.setFlags(it_no.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(r, 0, it_no)

            chk = QCheckBox()
            chk.setChecked(feat.show_bubble)
            chk.stateChanged.connect(lambda st, f=feat: self._on_show_changed(f, st))
            w_chk = QWidget()
            hl = QHBoxLayout(w_chk); hl.setContentsMargins(0, 0, 0, 0); hl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            hl.addWidget(chk)
            self.table.setCellWidget(r, 1, w_chk)

            self.table.setItem(r, 2, QTableWidgetItem(feat.raw_text))
            it_tp = QTableWidgetItem(feat.feature_type)
            it_tp.setFlags(it_tp.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(r, 3, it_tp)

            conv_s = " / ".join(x for x in (feat.std_annotation, feat.grind_text, feat.process_text) if x and x != feat.raw_text)
            it_cv = QTableWidgetItem(conv_s or feat.process_text or "-")
            it_cv.setFlags(it_cv.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(r, 4, it_cv)

            it_nt = QTableWidgetItem(feat.transform_note or feat.rule_basis or "-")
            it_nt.setFlags(it_nt.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(r, 5, it_nt)

            self.table.setItem(r, 6, QTableWidgetItem(feat.remark))

        self.table.resizeColumnsToContents()
        self.table.setColumnWidth(0, 44)
        self.table.setColumnWidth(1, 42)
        self._loading = False

    def _on_show_changed(self, feat: FeatureAnnotation, state: int) -> None:
        if self._loading:
            return
        feat.show_bubble = state == Qt.CheckState.Checked.value
        self.compare_canvas.redraw_overlays()
        self.data_changed.emit()

    def _on_table_changed(self, row: int, col: int) -> None:
        if self._loading or not self._current_item or row >= len(self._current_item.features):
            return
        feat = self._current_item.features[row]
        txt = (self.table.item(row, col).text() or "").strip()
        if col == 2:
            feat.raw_text = txt
        elif col == 6:
            feat.remark = txt
        self.data_changed.emit()

    def _on_bubble_added_at(self, nx: float, ny: float) -> None:
        if not self._current_item:
            return
        idx = len(self._current_item.features) + 1
        self._current_item.features.append(
            FeatureAnnotation(
                id=uuid.uuid4().hex[:8],
                bubble_no=idx,
                raw_text="新气泡特征",
                feature_type="外径",
                nominal=self._current_item.od,
                anchor_x=nx,
                anchor_y=ny,
                bubble_x=min(0.96, nx + 0.04),
                bubble_y=max(0.04, ny - 0.04),
                process_x=min(0.96, nx + 0.05),
                process_y=min(0.96, ny + 0.03),
                source="manual",
            )
        )
        compute_drawing_process(self._current_item, self._get_config())
        self._load_table()
        self.compare_canvas.redraw_overlays()
        self.data_changed.emit()

    def _del_selected_bubble(self) -> None:
        if not self._current_item:
            return
        row = self.table.currentRow()
        if 0 <= row < len(self._current_item.features):
            self._current_item.features.pop(row)
            compute_drawing_process(self._current_item, self._get_config())
            self._load_table()
            self.compare_canvas.redraw_overlays()
            self.data_changed.emit()

    def _rearrange_bubbles(self) -> None:
        if not self._current_item:
            return
        img = None
        if self._current_item.file_path and Path(self._current_item.file_path).exists():
            try:
                cfg = self._get_config()
                img, _ = load_drawing_image(
                    self._current_item.file_path,
                    pdf_dpi=cfg.recognition.pdf_dpi,
                    rotation_deg=self._current_item.rotation_deg,
                )
            except Exception:
                img = None
        _deconflict_positions(self._current_item.features, img=img)
        self._load_table()
        self.compare_canvas.redraw_overlays()
        self.data_changed.emit()

    def _export_bubble(self, fmt: str) -> None:
        if not self._current_item:
            return
        ext = "pdf" if fmt == "pdf" else "jpg"
        default_p = str(get_default_output_dir() / f"{self._current_item.drawing_no or Path(self._current_item.file_name).stem}_气泡图.{ext}")
        path, _ = QFileDialog.getSaveFileName(self, "导出气泡图", default_p, "PDF (*.pdf);;JPG (*.jpg)")
        if not path:
            return
        real_fmt = "jpg" if path.lower().endswith(".jpg") else "pdf"
        export_bubble_drawing(self._current_item, self._get_config(), path, fmt=real_fmt)
        QMessageBox.information(self, "导出成功", f"气泡图已导出至：\n{path}")

    def _export_report(self) -> None:
        if not self._current_item:
            return
        default_p = str(get_default_output_dir() / f"全尺寸检验报告_{self._current_item.drawing_no or Path(self._current_item.file_name).stem}.xlsx")
        path, _ = QFileDialog.getSaveFileName(self, "导出全尺寸检验报告", default_p, "Excel (*.xlsx)")
        if not path:
            return
        export_inspection_report(self._current_item, self._get_config(), path)
        QMessageBox.information(self, "导出成功", f"全尺寸检验报告已导出至：\n{path}")

    def _on_review_saved(self) -> None:
        if self._current_item:
            self.refresh_view(self._current_item.uid)
        self.data_changed.emit()
