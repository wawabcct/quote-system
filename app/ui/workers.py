"""后台 QThread 任务线程（批量识别与批量导出，保持界面流畅响应）。"""

from __future__ import annotations

import re
from pathlib import Path
from typing import List

from PySide6.QtCore import QThread, Signal

from app.drawing_exporter import (
    export_bubble_drawing,
    export_inspection_report,
    export_process_drawing,
)
from app.models import AppConfig, DrawingItem
from app.ocr_recognizer import recognize_drawing_item


def _safe_name(text: str) -> str:
    return re.sub(r'[\\/:*?"<>|]+', "_", text or "drawing").strip()


class BatchRecognizeWorker(QThread):
    """后台批量执行图纸离线 OCR / 本地 Ollama 识别。"""

    progress = Signal(int, int, str)  # current, total, message
    item_done = Signal(str)           # item uid
    finished_all = Signal(int, int)   # success_count, error_count

    def __init__(self, items: List[DrawingItem], config: AppConfig, parent=None):
        super().__init__(parent)
        self.items = items
        self.config = config
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        total = len(self.items)
        ok = 0
        err = 0
        for idx, item in enumerate(self.items, start=1):
            if self._cancel:
                break
            self.progress.emit(idx - 1, total, f"正在识别 ({idx}/{total}): {item.file_name}")
            try:
                recognize_drawing_item(item, self.config)
                ok += 1
            except Exception as exc:
                item.status_text = f"识别失败: {exc}"
                err += 1
            self.item_done.emit(item.uid)
        self.progress.emit(total, total, f"批量识别完成：成功 {ok} 张，失败 {err} 张")
        self.finished_all.emit(ok, err)


class BatchExportWorker(QThread):
    """后台批量导出车铣标注图、气泡图与全尺寸检验报告。"""

    progress = Signal(int, int, str)
    finished_all = Signal(str, int, int)  # out_dir, success_count, error_count

    def __init__(
        self,
        items: List[DrawingItem],
        config: AppConfig,
        out_dir: str,
        export_process: bool = True,
        export_bubble: bool = True,
        export_report: bool = True,
        parent=None,
    ):
        super().__init__(parent)
        self.items = items
        self.config = config
        self.out_dir = Path(out_dir)
        self.export_process = export_process
        self.export_bubble = export_bubble
        self.export_report = export_report
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        total = len(self.items)
        ok = 0
        err = 0
        proc_dir = self.out_dir / "1_车铣工艺标注图"
        bub_dir = self.out_dir / "2_气泡图"
        rep_dir = self.out_dir / "3_全尺寸检验报告"

        for idx, item in enumerate(self.items, start=1):
            if self._cancel:
                break
            base = _safe_name(item.drawing_no or Path(item.file_name).stem)
            self.progress.emit(idx - 1, total, f"正在导出 ({idx}/{total}): {base}")
            try:
                if self.export_process:
                    export_process_drawing(item, self.config, proc_dir / f"{base}_工艺标注.jpg", fmt="jpg")
                if self.export_bubble:
                    export_bubble_drawing(item, self.config, bub_dir / f"{base}_气泡图.pdf", fmt="pdf")
                if self.export_report:
                    export_inspection_report(item, self.config, rep_dir / f"{base}_全尺寸检验报告.xlsx")
                ok += 1
            except Exception:
                err += 1
        self.progress.emit(total, total, f"批量交付完成：成功 {ok} 套，失败 {err} 套")
        self.finished_all.emit(str(self.out_dir), ok, err)
