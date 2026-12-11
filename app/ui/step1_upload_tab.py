"""步骤①：图纸上传（取消文件夹上传，支持单选/多选或拖放 JPG/PNG/PDF/TIF 图纸）。"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, List

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QImage, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.models import AppConfig, DrawingItem
from app.ocr_recognizer import SUPPORTED_EXTS, create_drawing_items_from_files, load_drawing_image
from app.pricing_engine import calculate_quote
from app.process_engine import compute_drawing_process


class Step1UploadTab(QWidget):
    """① 图纸上传页。"""

    items_changed = Signal()
    next_requested = Signal()

    def __init__(self, get_config: Callable[[], AppConfig], get_items: Callable[[], List[DrawingItem]], set_items: Callable[[List[DrawingItem]], None], parent=None):
        super().__init__(parent)
        self._get_config = get_config
        self._get_items = get_items
        self._set_items = set_items
        self._building = False
        self.setAcceptDrops(True)
        self._init_ui()

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        # 顶部拖放与选择文件卡片
        drop_box = QFrame()
        drop_box.setStyleSheet(
            "QFrame { background:#EFF6FF; border:2px dashed #3B82F6; border-radius:8px; padding:12px; }"
        )
        dl = QHBoxLayout(drop_box)
        lbl_hint = QLabel(
            "① 图纸上传：请选择单个或多个 JPG / PNG / PDF / TIF 图纸文件（或直接将图纸文件拖放到此窗口）。\n"
            "提示：已取消整文件夹强制上传，可按需分批添加、删除并预选材质。"
        )
        lbl_hint.setStyleSheet("border:none; background:transparent; color:#1E3A8A; font-weight:600;")

        btn_pick = QPushButton("+ 选择图纸文件（单选/多选）")
        btn_pick.setMinimumHeight(40)
        btn_pick.clicked.connect(self._choose_files)

        btn_del = QPushButton("移除选中")
        btn_del.setProperty("secondary", True)
        btn_del.clicked.connect(self._remove_selected_rows)

        btn_clear = QPushButton("清空列表")
        btn_clear.setProperty("danger", True)
        btn_clear.clicked.connect(self._clear_all)

        dl.addWidget(lbl_hint, 1)
        dl.addWidget(btn_pick)
        dl.addWidget(btn_del)
        dl.addWidget(btn_clear)
        root.addWidget(drop_box)

        # 中间：文件清单表 + 右侧缩略图预览
        split = QSplitter(Qt.Orientation.Horizontal)

        cols = ["选用", "文件名", "预判图号", "预选材质", "客户单位", "文件类型", "大小(KB)", "状态"]
        self.table = QTableWidget(0, len(cols))
        self.table.setHorizontalHeaderLabels(cols)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.currentCellChanged.connect(self._on_row_selected)
        self.table.cellChanged.connect(self._on_cell_changed)
        split.addWidget(self.table)

        prev_box = QFrame()
        prev_box.setStyleSheet("QFrame { background:#FFFFFF; border:1px solid #CBD5E1; border-radius:6px; }")
        pl = QVBoxLayout(prev_box)
        self.lbl_prev_title = QLabel("图纸预览（点击左侧文件查看）")
        self.lbl_prev_title.setStyleSheet("font-weight:700; color:#1E293B;")
        self.lbl_preview = QLabel("暂无预览")
        self.lbl_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_preview.setMinimumSize(320, 320)
        pl.addWidget(self.lbl_prev_title)
        pl.addWidget(self.lbl_preview, 1)
        split.addWidget(prev_box)
        split.setSizes([780, 360])
        root.addWidget(split, 1)

        # 底部操作栏
        foot = QHBoxLayout()
        self.lbl_count = QLabel("当前已上传 0 张图纸")
        btn_next = QPushButton("进入第②步并自动识别图纸 →")
        btn_next.setProperty("success", True)
        btn_next.setMinimumHeight(38)
        btn_next.clicked.connect(self.next_requested.emit)
        foot.addWidget(self.lbl_count, 1)
        foot.addWidget(btn_next)
        root.addLayout(foot)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        paths = []
        for url in event.mimeData().urls():
            p = Path(url.toLocalFile())
            if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS:
                paths.append(str(p))
        if paths:
            self.add_files(paths)

    def _choose_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "选择图纸文件（支持单选或多选）",
            "",
            "图纸文件 (*.jpg *.jpeg *.png *.pdf *.tif *.tiff *.bmp);;所有文件 (*.*)",
        )
        if files:
            self.add_files(files)

    def add_files(self, file_paths: List[str]) -> None:
        cfg = self._get_config()
        existing_paths = {Path(it.file_path).resolve() for it in self._get_items() if it.file_path}
        new_paths = [p for p in file_paths if Path(p).resolve() not in existing_paths]
        if not new_paths:
            return
        created = create_drawing_items_from_files(new_paths, cfg)
        items = self._get_items() + created
        self._set_items(items)
        self.refresh_table()
        self.items_changed.emit()

    def refresh_table(self) -> None:
        cfg = self._get_config()
        items = self._get_items()
        mat_names = [m.name for m in cfg.materials]

        self._building = True
        self.table.setRowCount(len(items))
        for r, it in enumerate(items):
            chk = QCheckBox()
            chk.setChecked(it.selected)
            chk.stateChanged.connect(lambda st, item=it: self._on_check_changed(item, st))
            w_chk = QWidget()
            hl = QHBoxLayout(w_chk); hl.setContentsMargins(0, 0, 0, 0); hl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            hl.addWidget(chk)
            self.table.setCellWidget(r, 0, w_chk)

            it_fn = QTableWidgetItem(it.file_name)
            it_fn.setFlags(it_fn.flags() & ~Qt.ItemFlag.ItemIsEditable)
            it_fn.setData(Qt.ItemDataRole.UserRole, it.uid)
            self.table.setItem(r, 1, it_fn)

            self.table.setItem(r, 2, QTableWidgetItem(it.drawing_no))

            cb_mat = QComboBox()
            cb_mat.addItems(mat_names)
            if it.material in mat_names:
                cb_mat.setCurrentText(it.material)
            cb_mat.currentTextChanged.connect(lambda val, item=it: self._on_mat_changed(item, val))
            self.table.setCellWidget(r, 3, cb_mat)

            self.table.setItem(r, 4, QTableWidgetItem(it.customer_unit))

            ext = Path(it.file_name).suffix.upper().lstrip(".")
            it_ext = QTableWidgetItem(ext)
            it_ext.setFlags(it_ext.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(r, 5, it_ext)

            kb = Path(it.file_path).stat().st_size / 1024.0 if it.file_path and Path(it.file_path).exists() else 0.0
            it_sz = QTableWidgetItem(f"{kb:,.1f}")
            it_sz.setFlags(it_sz.flags() & ~Qt.ItemFlag.ItemIsEditable)
            it_sz.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(r, 6, it_sz)

            it_st = QTableWidgetItem(it.status_text)
            it_st.setFlags(it_st.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(r, 7, it_st)

        self.table.resizeColumnsToContents()
        self.table.setColumnWidth(0, 48)
        self.table.setColumnWidth(3, 180)
        self._building = False

        sel_cnt = sum(1 for x in items if x.selected)
        self.lbl_count.setText(f"已上传 {len(items)} 张图纸（当前勾选启用 {sel_cnt} 张）")
        if items and self.table.currentRow() < 0:
            self.table.selectRow(0)

    def _on_check_changed(self, item: DrawingItem, state: int) -> None:
        if self._building:
            return
        item.selected = state == Qt.CheckState.Checked.value
        self.items_changed.emit()

    def _on_mat_changed(self, item: DrawingItem, val: str) -> None:
        if self._building:
            return
        item.material = val
        cfg = self._get_config()
        compute_drawing_process(item, cfg)
        calculate_quote(item, cfg)
        self.items_changed.emit()

    def _on_cell_changed(self, row: int, col: int) -> None:
        if self._building:
            return
        items = self._get_items()
        if row < 0 or row >= len(items):
            return
        it = items[row]
        txt = (self.table.item(row, col).text() or "").strip()
        if col == 2:
            it.drawing_no = txt
        elif col == 4:
            it.customer_unit = txt
            compute_drawing_process(it, self._get_config())
        self.items_changed.emit()

    def _on_row_selected(self, row: int, _col: int, _pr: int, _pc: int) -> None:
        items = self._get_items()
        if row < 0 or row >= len(items):
            self.lbl_preview.setText("暂无预览")
            return
        it = items[row]
        self.lbl_prev_title.setText(f"预览：{it.file_name}")
        try:
            pil_img, _ = load_drawing_image(it.file_path, pdf_dpi=140, rotation_deg=it.rotation_deg)
            pil_img.thumbnail((600, 600))
            raw = pil_img.tobytes("raw", "RGB")
            qimg = QImage(raw, pil_img.width, pil_img.height, pil_img.width * 3, QImage.Format.Format_RGB888)
            pix = QPixmap.fromImage(qimg.copy())
            self.lbl_preview.setPixmap(pix.scaled(self.lbl_preview.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        except Exception as exc:
            self.lbl_preview.setText(f"预览失败: {exc}")

    def _remove_selected_rows(self) -> None:
        rows = sorted({idx.row() for idx in self.table.selectedIndexes()}, reverse=True)
        if not rows:
            return
        items = list(self._get_items())
        for r in rows:
            if 0 <= r < len(items):
                items.pop(r)
        self._set_items(items)
        self.refresh_table()
        self.items_changed.emit()

    def _clear_all(self) -> None:
        self._set_items([])
        self.refresh_table()
        self.lbl_preview.clear()
        self.lbl_preview.setText("暂无预览")
        self.items_changed.emit()
