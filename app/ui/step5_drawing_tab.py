"""步骤⑤：加工图纸确认与审核（将气泡与工艺数据标注到原图生成加工图纸并审核）。"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Callable, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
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
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.drawing_exporter import export_process_drawing
from app.machining_drawing_generator import deduplicate_drawing_features, generate_machining_drawing
from app.models import STANDARD_STAMPS, AppConfig, DrawingItem, DrawingNoteRequirement, StageReview, StampAnnotation
from app.paths import get_default_output_dir
from app.process_engine import compute_drawing_process
from app.ui.canvas_widget import DrawingCanvasWidget
from app.ui.review_bar import StageReviewBar


class Step5DrawingTab(QWidget):
    """⑤ 加工图纸确认与人工审核页。"""

    data_changed = Signal()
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

        # 顶部控制栏：印章加盖 + 导出加工图纸
        top = QHBoxLayout()
        top.addWidget(QLabel("企业印章库:"))
        self.cb_stamp = QComboBox()
        self.cb_stamp.setEditable(True)
        self.cb_stamp.addItems(STANDARD_STAMPS)

        btn_stamp = QPushButton("+ 加盖红框印章")
        btn_stamp.setProperty("secondary", True)
        btn_stamp.clicked.connect(self._add_stamp)

        btn_clear_st = QPushButton("清除手工印章")
        btn_clear_st.setProperty("secondary", True)
        btn_clear_st.clicked.connect(self._clear_manual_stamps)

        btn_regen = QPushButton("重算并重绘加工图")
        btn_regen.setProperty("secondary", True)
        btn_regen.clicked.connect(self._regen_annotations)

        self.chk_synth_view = QCheckBox("自动绘制标准加工图纸(去重·无遮挡)")
        self.chk_synth_view.setChecked(True)
        self.chk_synth_view.toggled.connect(lambda _c: self._refresh_canvas_view(fit=True))

        btn_exp_jpg = QPushButton("导出当前加工图纸 (JPG)")
        btn_exp_jpg.setProperty("success", True)
        btn_exp_jpg.clicked.connect(lambda: self._export_single("jpg"))

        btn_exp_pdf = QPushButton("导出当前加工图纸 (PDF)")
        btn_exp_pdf.setProperty("success", True)
        btn_exp_pdf.clicked.connect(lambda: self._export_single("pdf"))

        btn_exp_all = QPushButton("批量导出全部加工图纸")
        btn_exp_all.clicked.connect(self._export_all)

        top.addWidget(self.cb_stamp)
        top.addWidget(btn_stamp)
        top.addWidget(btn_clear_st)
        top.addWidget(btn_regen)
        top.addWidget(self.chk_synth_view)
        top.addStretch(1)
        top.addWidget(btn_exp_jpg)
        top.addWidget(btn_exp_pdf)
        top.addWidget(btn_exp_all)
        root.addLayout(top)

        self.lbl_dedup = QLabel("已自动融合原图 + 识别结果 + 气泡 + 工艺数据并执行去重")
        self.lbl_dedup.setStyleSheet("color:#1E3A8A; font-weight:600; padding:2px 4px;")
        root.addWidget(self.lbl_dedup)

        split = QSplitter(Qt.Orientation.Horizontal)

        # 左：图纸清单
        left_w = QWidget()
        ll = QVBoxLayout(left_w)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(QLabel("图纸列表:"))
        self.list_w = QListWidget()
        self.list_w.currentRowChanged.connect(self._on_row_changed)
        ll.addWidget(self.list_w, 1)
        left_w.setMaximumWidth(200)
        split.addWidget(left_w)

        # 中：工艺数据与附带技术要求核对表
        mid_w = QWidget()
        ml = QVBoxLayout(mid_w)
        ml.setContentsMargins(0, 0, 0, 0)
        sub = QTabWidget()

        self.proc_table = QTableWidget(0, 5)
        self.proc_table.setHorizontalHeaderLabels(["#", "显示红字", "原图尺寸", "车铣标注", "磨削/缩公差"])
        self.proc_table.cellChanged.connect(self._on_proc_cell_changed)
        sub.addTab(self.proc_table, "加工工艺标注明细")

        req_w = QWidget()
        rl = QVBoxLayout(req_w)
        r_btns = QHBoxLayout()
        b_add_r = QPushButton("+ 新增附带要求")
        b_add_r.setProperty("secondary", True)
        b_add_r.clicked.connect(self._add_req)
        b_del_r = QPushButton("- 删除选中")
        b_del_r.setProperty("danger", True)
        b_del_r.clicked.connect(self._del_req)
        r_btns.addWidget(b_add_r); r_btns.addWidget(b_del_r); r_btns.addStretch(1)
        rl.addLayout(r_btns)

        self.req_table = QTableWidget(0, 3)
        self.req_table.setHorizontalHeaderLabels(["显示", "要求类别", "图上中文标注"])
        self.req_table.cellChanged.connect(self._on_req_cell_changed)
        rl.addWidget(self.req_table, 1)
        sub.addTab(req_w, "附带技术要求标注")

        ml.addWidget(sub, 1)
        mid_w.setMinimumWidth(360)
        mid_w.setMaximumWidth(480)
        split.addWidget(mid_w)

        # 右：生成的加工图纸交互画布（可缩放/拖动/拖放标注/加注释）
        self.canvas = DrawingCanvasWidget(mode="drawing", stage_key="drawing", editable=True)
        self.canvas.modified.connect(self.data_changed.emit)
        split.addWidget(self.canvas)
        split.setSizes([180, 400, 720])
        root.addWidget(split, 1)

        self.review_bar = StageReviewBar("第⑤步 加工图纸确认审核", "保存审核并进入第⑥步：智能报价 →")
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
            rv = it.reviews.get("drawing")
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
            self.proc_table.setRowCount(0)
            self.req_table.setRowCount(0)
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
        self._load_tables()
        self._refresh_canvas_view(fit=True)
        rv = item.reviews.setdefault("drawing", StageReview())
        self.review_bar.bind_review(rv, cfg.default_author)

    def _refresh_canvas_view(self, fit: bool = False) -> None:
        item = self._current_item
        cfg = self._get_config()
        if not item:
            self.canvas.set_drawing(None, cfg)
            return
        dedup = deduplicate_drawing_features(item, cfg)
        self.lbl_dedup.setText(
            f"⑤ 加工图纸融合去重完成：原特征 {dedup['source_feature_count']} 项 → 去重整合 {dedup['unique_feature_count']} 项有效不重复特征"
            f"（{len(dedup['tech_notes'])} 条去重技术要求，{len(dedup['extra_features'])} 项补充明细）"
        )
        if self.chk_synth_view.isChecked():
            synth_img = generate_machining_drawing(item, cfg)
            self.canvas.set_rendered_image(synth_img, item, cfg, fit=fit)
        else:
            self.canvas.set_drawing(item, cfg, fit=fit)

    def _load_tables(self) -> None:
        item = self._current_item
        if not item:
            return
        self._loading = True
        self.proc_table.setRowCount(len(item.features))
        for r, f in enumerate(item.features):
            it_no = QTableWidgetItem(str(f.bubble_no or r + 1))
            it_no.setFlags(it_no.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.proc_table.setItem(r, 0, it_no)

            chk = QCheckBox()
            chk.setChecked(f.show_process)
            chk.stateChanged.connect(lambda st, feat=f: self._on_show_proc(feat, st))
            w_chk = QWidget()
            hl = QHBoxLayout(w_chk); hl.setContentsMargins(0, 0, 0, 0); hl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            hl.addWidget(chk)
            self.proc_table.setCellWidget(r, 1, w_chk)

            it_raw = QTableWidgetItem(f.raw_text)
            it_raw.setFlags(it_raw.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.proc_table.setItem(r, 2, it_raw)
            self.proc_table.setItem(r, 3, QTableWidgetItem(f.process_text))
            self.proc_table.setItem(r, 4, QTableWidgetItem(" ".join(x for x in (f.grind_text, f.shrunk_tol_text) if x)))
        self.proc_table.resizeColumnsToContents()
        self.proc_table.setColumnWidth(0, 34)
        self.proc_table.setColumnWidth(1, 56)

        self.req_table.setRowCount(len(item.requirements))
        for r, req in enumerate(item.requirements):
            chk = QCheckBox()
            chk.setChecked(req.enabled)
            chk.stateChanged.connect(lambda st, rq=req: self._on_req_enabled(rq, st))
            w_chk = QWidget()
            hl = QHBoxLayout(w_chk); hl.setContentsMargins(0, 0, 0, 0); hl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            hl.addWidget(chk)
            self.req_table.setCellWidget(r, 0, w_chk)
            self.req_table.setItem(r, 1, QTableWidgetItem(req.category))
            self.req_table.setItem(r, 2, QTableWidgetItem(req.annotation_text))
        self.req_table.resizeColumnsToContents()
        self.req_table.setColumnWidth(0, 44)
        self._loading = False

    def _on_show_proc(self, feat, state: int) -> None:
        if self._loading:
            return
        feat.show_process = state == Qt.CheckState.Checked.value
        self._refresh_canvas_view(fit=False)
        self.data_changed.emit()

    def _on_proc_cell_changed(self, row: int, col: int) -> None:
        if self._loading or not self._current_item or row >= len(self._current_item.features):
            return
        feat = self._current_item.features[row]
        txt = (self.proc_table.item(row, col).text() or "").strip()
        if col == 3:
            feat.process_text = txt
        elif col == 4:
            feat.grind_text = txt
        self._refresh_canvas_view(fit=False)
        self.data_changed.emit()

    def _on_req_enabled(self, req: DrawingNoteRequirement, state: int) -> None:
        if self._loading:
            return
        req.enabled = state == Qt.CheckState.Checked.value
        self._refresh_canvas_view(fit=False)
        self.data_changed.emit()

    def _on_req_cell_changed(self, row: int, col: int) -> None:
        if self._loading or not self._current_item or row >= len(self._current_item.requirements):
            return
        req = self._current_item.requirements[row]
        txt = (self.req_table.item(row, col).text() or "").strip()
        if col == 1:
            req.category = txt
        elif col == 2:
            req.annotation_text = txt
        self._refresh_canvas_view(fit=False)
        self.data_changed.emit()

    def _add_req(self) -> None:
        if not self._current_item:
            return
        self._current_item.requirements.append(
            DrawingNoteRequirement(id=uuid.uuid4().hex[:8], category="工艺规范", source_text="人工添加", annotation_text="新工艺标注", x=0.5, y=0.16)
        )
        self._load_tables()
        self._refresh_canvas_view(fit=False)
        self.data_changed.emit()

    def _del_req(self) -> None:
        if not self._current_item:
            return
        row = self.req_table.currentRow()
        if 0 <= row < len(self._current_item.requirements):
            self._current_item.requirements.pop(row)
            self._load_tables()
            self._refresh_canvas_view(fit=False)
            self.data_changed.emit()

    def _add_stamp(self) -> None:
        if not self._current_item:
            return
        txt = self.cb_stamp.currentText().strip()
        if not txt:
            return
        offset = (len([s for s in self._current_item.stamps if not s.auto]) % 5) * 0.05
        self._current_item.stamps.append(StampAnnotation(text=txt, x=0.20, y=0.35 + offset, framed=True, auto=False))
        self._refresh_canvas_view(fit=False)
        self.data_changed.emit()

    def _clear_manual_stamps(self) -> None:
        if not self._current_item:
            return
        self._current_item.stamps = [s for s in self._current_item.stamps if s.auto]
        self._refresh_canvas_view(fit=False)
        self.data_changed.emit()

    def _regen_annotations(self) -> None:
        if not self._current_item:
            return
        compute_drawing_process(self._current_item, self._get_config())
        self._load_tables()
        self._refresh_canvas_view(fit=False)
        self.data_changed.emit()

    def _export_single(self, fmt: str) -> None:
        if not self._current_item:
            return
        ext = "pdf" if fmt == "pdf" else "jpg"
        default_p = str(get_default_output_dir() / f"{self._current_item.drawing_no or Path(self._current_item.file_name).stem}_加工图纸.{ext}")
        path, _ = QFileDialog.getSaveFileName(self, "导出加工图纸", default_p, "JPG (*.jpg);;PDF (*.pdf)")
        if not path:
            return
        real_fmt = "pdf" if path.lower().endswith(".pdf") else "jpg"
        mode = "synthesized" if self.chk_synth_view.isChecked() else "overlay"
        export_process_drawing(self._current_item, self._get_config(), path, fmt=real_fmt, mode=mode)
        QMessageBox.information(self, "导出成功", f"加工图纸已导出至：\n{path}")

    def _export_all(self) -> None:
        items = [it for it in self._get_items() if it.selected]
        if not items:
            return
        out_dir = QFileDialog.getExistingDirectory(self, "选择批量导出加工图纸目录", str(get_default_output_dir()))
        if not out_dir:
            return
        cfg = self._get_config()
        mode = "synthesized" if self.chk_synth_view.isChecked() else "overlay"
        cnt = 0
        for it in items:
            name = (it.drawing_no or Path(it.file_name).stem).replace("/", "_")
            export_process_drawing(it, cfg, Path(out_dir) / f"{name}_加工图纸.jpg", fmt="jpg", mode=mode)
            cnt += 1
        QMessageBox.information(self, "批量导出完成", f"已成功导出 {cnt} 张加工图纸至：\n{out_dir}")

    def _on_review_saved(self) -> None:
        if self._current_item:
            self.refresh_view(self._current_item.uid)
        self.data_changed.emit()
