"""主窗口：7 步向导式工作流导航（①上传→②识别→③气泡→④工艺→⑤加工图→⑥报价→⑦下单）与全局参数设置弹窗。"""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app import APP_NAME, __version__
from app.defaults import load_app_config
from app.models import AppConfig, DrawingItem
from app.pricing_engine import calculate_quote
from app.process_engine import compute_drawing_process
from app.ui.params_tab import ParamsTab
from app.ui.step1_upload_tab import Step1UploadTab
from app.ui.step2_recognize_tab import Step2RecognizeTab
from app.ui.step3_bubble_tab import Step3BubbleTab
from app.ui.step4_process_tab import Step4ProcessTab
from app.ui.step5_drawing_tab import Step5DrawingTab
from app.ui.step6_quote_tab import Step6QuoteTab
from app.ui.step7_order_tab import Step7OrderTab
from app.ui.workers import BatchRecognizeWorker


STEP_TITLES = [
    "① 图纸上传",
    "② 图纸识别",
    "③ 气泡标注",
    "④ 工艺计算",
    "⑤ 加工图纸确认",
    "⑥ 智能报价",
    "⑦ 下单",
]


class SettingsDialog(QDialog):
    """随时可打开的全局参数、标准库与离线识别配置弹窗（选图前后均可自定义）。"""

    def __init__(self, get_config, set_config, on_applied, parent=None):
        super().__init__(parent)
        self.setWindowTitle("全局参数、材料单价/余量/收缩比标准库与识别配置")
        self.resize(1180, 760)
        lay = QVBoxLayout(self)
        self.params_tab = ParamsTab(get_config, set_config, self)
        self.params_tab.config_applied.connect(on_applied)
        lay.addWidget(self.params_tab, 1)


class MainWindow(QMainWindow):
    """7 步全流程智能图纸标注、工艺、报价与下单系统主窗口。"""

    def __init__(self, initial_files: List[str] | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"{APP_NAME} v{__version__}（7步全流程版）")
        self.resize(1500, 920)

        self.config: AppConfig = load_app_config()
        self.items: List[DrawingItem] = []
        self._rec_worker: Optional[BatchRecognizeWorker] = None
        self._auto_rec_triggered: bool = False
        self._settings_dlg: Optional[SettingsDialog] = None

        self._init_ui()

        if initial_files:
            self.step1.add_files(initial_files)

    def _init_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        main_l = QVBoxLayout(central)
        main_l.setContentsMargins(8, 8, 8, 6)
        main_l.setSpacing(8)

        # 顶部 7 步向导导航栏 + 全局操作按钮
        nav_frame = QFrame()
        nav_frame.setStyleSheet("QFrame { background:#FFFFFF; border:1px solid #CBD5E1; border-radius:6px; }")
        nav_l = QHBoxLayout(nav_frame)
        nav_l.setContentsMargins(8, 6, 8, 6)
        nav_l.setSpacing(4)

        self.step_group = QButtonGroup(self)
        self.step_group.setExclusive(True)
        self.step_buttons: List[QPushButton] = []

        for idx, title in enumerate(STEP_TITLES):
            btn = QPushButton(title)
            btn.setCheckable(True)
            btn.setMinimumHeight(34)
            btn.setStyleSheet(
                "QPushButton { background:#F1F5F9; color:#334155; border:1px solid #CBD5E1; border-radius:5px; padding:6px 12px; font-weight:700; }"
                "QPushButton:hover { background:#E2E8F0; }"
                "QPushButton:checked { background:#1E3A8A; color:#FFFFFF; border-color:#1E3A8A; }"
            )
            btn.clicked.connect(lambda _c, i=idx: self.go_step(i))
            self.step_group.addButton(btn, idx)
            self.step_buttons.append(btn)
            nav_l.addWidget(btn)
            if idx < len(STEP_TITLES) - 1:
                arr = QLabel("→")
                arr.setStyleSheet("color:#94A3B8; font-weight:700; border:none;")
                nav_l.addWidget(arr)

        nav_l.addStretch(1)

        btn_open_proj = QPushButton("打开项目")
        btn_open_proj.setProperty("secondary", True)
        btn_open_proj.clicked.connect(self._open_project)

        btn_save_proj = QPushButton("保存项目")
        btn_save_proj.setProperty("secondary", True)
        btn_save_proj.clicked.connect(self._save_project)

        btn_settings = QPushButton("全局参数/标准库设置")
        btn_settings.clicked.connect(self.open_settings_dialog)

        nav_l.addWidget(btn_open_proj)
        nav_l.addWidget(btn_save_proj)
        nav_l.addWidget(btn_settings)
        main_l.addWidget(nav_frame)

        # 中央 7 步堆栈页面
        self.stack = QStackedWidget()
        main_l.addWidget(self.stack, 1)

        get_cfg = lambda: self.config
        set_cfg = self._set_config
        get_items = lambda: self.items
        set_items = self._set_items

        self.step1 = Step1UploadTab(get_cfg, get_items, set_items, self)
        self.step2 = Step2RecognizeTab(get_cfg, get_items, self)
        self.step3 = Step3BubbleTab(get_cfg, get_items, self)
        self.step4 = Step4ProcessTab(get_cfg, get_items, self)
        self.step5 = Step5DrawingTab(get_cfg, get_items, self)
        self.step6 = Step6QuoteTab(get_cfg, get_items, self)
        self.step7 = Step7OrderTab(get_cfg, lambda: self.step6.latest_record, self)

        for w in (self.step1, self.step2, self.step3, self.step4, self.step5, self.step6, self.step7):
            self.stack.addWidget(w)

        # 绑定各步流转与同步信号
        self.step1.items_changed.connect(self._on_data_updated)
        self.step1.next_requested.connect(lambda: self.go_step(1))

        self.step2.data_changed.connect(self._on_data_updated)
        self.step2.batch_recognize_requested.connect(self.start_batch_recognize)
        self.step2.next_requested.connect(lambda: self.go_step(2))

        self.step3.data_changed.connect(self._on_data_updated)
        self.step3.recognize_requested.connect(self.start_batch_recognize)
        self.step3.next_requested.connect(lambda: self.go_step(3))

        self.step4.data_changed.connect(self._on_data_updated)
        self.step4.open_settings_requested.connect(self.open_settings_dialog)
        self.step4.next_requested.connect(lambda: self.go_step(4))

        self.step5.data_changed.connect(self._on_data_updated)
        self.step5.next_requested.connect(lambda: self.go_step(5))

        self.step6.data_changed.connect(self._on_data_updated)
        self.step6.open_settings_requested.connect(self.open_settings_dialog)
        self.step6.next_requested.connect(lambda: self.go_step(6))

        # 状态栏
        sb = self.statusBar()
        self.status_lbl = QLabel("就绪（请在第①步选择单个或多个图纸文件开始 7 步流程，纯本地离线运行）")
        self.progress_bar = QProgressBar()
        self.progress_bar.setMaximumWidth(260)
        self.progress_bar.setVisible(False)
        sb.addWidget(self.status_lbl, 1)
        sb.addPermanentWidget(self.progress_bar)

        self.go_step(0)

    def _set_config(self, cfg: AppConfig) -> None:
        self.config = cfg

    def _set_items(self, items: List[DrawingItem]) -> None:
        self.items = items

    def go_step(self, idx: int) -> None:
        if idx < 0 or idx >= self.stack.count():
            return
        self.step_buttons[idx].setChecked(True)
        self.stack.setCurrentIndex(idx)
        if idx == 0:
            self.step1.refresh_table()
        elif idx == 1:
            self.step2.refresh_view()
        elif idx == 2:
            self.step3.refresh_view()
        elif idx == 3:
            self.step4.refresh_view()
        elif idx == 4:
            self.step5.refresh_view()
        elif idx == 5:
            self.step6.refresh_view()
        elif idx == 6:
            self.step7.refresh_records()

        # 进入第②步或第③步时，若存在尚未识别的勾选图纸，自动触发离线识别以免停留在 0 特征 / 0 气泡
        if idx in (1, 2) and self.config.recognition.mode != "manual":
            has_unrec = any(it.selected and not it.recognized for it in self.items)
            if has_unrec and not (self._rec_worker and self._rec_worker.isRunning()):
                self.start_batch_recognize(only_unrecognized=True, auto_triggered=True)

    def open_settings_dialog(self) -> SettingsDialog:
        if self._settings_dlg is None:
            self._settings_dlg = SettingsDialog(
                lambda: self.config,
                self._set_config,
                self.recalculate_all,
                self,
            )
        self._settings_dlg.params_tab.load_from_config()
        self._settings_dlg.show()
        self._settings_dlg.raise_()
        return self._settings_dlg

    def recalculate_all(self) -> None:
        for it in self.items:
            compute_drawing_process(it, self.config)
            calculate_quote(it, self.config)
        self.go_step(self.stack.currentIndex())
        self.status_lbl.setText("全部图纸工艺尺寸与报价已按最新自定义参数重算")

    def _on_data_updated(self) -> None:
        sel = sum(1 for x in self.items if x.selected)
        tot = sum(x.quote.subtotal_incl_tax for x in self.items if x.selected)
        self.status_lbl.setText(f"已加载 {len(self.items)} 张图纸（启用 {sel} 张） | 当前含税合计 ¥{tot:,.2f}")

    def start_batch_recognize(self, only_unrecognized: bool = False, auto_triggered: bool = False) -> None:
        if self._rec_worker and self._rec_worker.isRunning():
            if not auto_triggered:
                QMessageBox.information(self, "正在识别", "后台识别任务正在运行，请稍候。")
            return
        targets = [it for it in self.items if it.selected and (not only_unrecognized or not it.recognized)]
        if not targets:
            if not auto_triggered:
                QMessageBox.warning(self, "无图纸", "请先在第①步上传并勾选至少一张图纸。")
            return

        self._auto_rec_triggered = auto_triggered
        self.progress_bar.setVisible(True)
        self.progress_bar.setRange(0, len(targets))
        self.progress_bar.setValue(0)
        self.status_lbl.setText(f"⏳ 正在自动识别 {len(targets)} 张图纸，请稍候...")
        self.step2.lbl_stat.setText("⏳ 正在执行离线图纸识别，请稍候...")
        self._rec_worker = BatchRecognizeWorker(targets, self.config, self)
        self._rec_worker.progress.connect(self._on_worker_progress)
        self._rec_worker.item_done.connect(self._on_worker_item_done)
        self._rec_worker.finished_all.connect(self._on_rec_finished)
        self._rec_worker.start()

    def _on_worker_item_done(self, _uid: str) -> None:
        cur = self.stack.currentIndex()
        if cur == 1:
            self.step2.refresh_view()
        elif cur == 2:
            self.step3.refresh_view()

    def _on_worker_progress(self, cur: int, total: int, msg: str) -> None:
        self.progress_bar.setRange(0, max(1, total))
        self.progress_bar.setValue(cur)
        self.status_lbl.setText(msg)

    def _on_rec_finished(self, ok: int, err: int) -> None:
        self.progress_bar.setVisible(False)
        cur = self.stack.currentIndex()
        if cur == 1:
            self.step2.refresh_view()
        elif cur == 2:
            self.step3.refresh_view()
        else:
            self.step2.refresh_view()
        self._on_data_updated()
        auto = self._auto_rec_triggered
        self._auto_rec_triggered = False
        if err > 0:
            err_msgs = [f"- {it.file_name}: {it.status_text}" for it in self.items if it.selected and "失败" in it.status_text]
            detail = "\n".join(err_msgs[:5])
            QMessageBox.warning(self, "部分图纸识别失败", f"完成：成功 {ok} 张，失败 {err} 张\n{detail}")
        elif not auto:
            QMessageBox.information(self, "识别完成", f"已完成批量图纸识别：\n成功 {ok} 张，失败 {err} 张")
        else:
            tot_f = sum(len(it.features) for it in self.items if it.selected)
            self.status_lbl.setText(f"自动识别完成：成功 {ok} 张，共提取 {tot_f} 项特征")

    def closeEvent(self, event) -> None:
        if self._rec_worker and self._rec_worker.isRunning():
            self._rec_worker.cancel()
            self._rec_worker.wait(5000)
        super().closeEvent(event)

    def _save_project(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "保存报价项目", "机加工7步项目.qproj.json", "项目文件 (*.qproj.json *.json)")
        if not path:
            return
        payload = {
            "config": self.config.to_dict(),
            "items": [asdict(it) for it in self.items],
        }
        Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        self.status_lbl.setText(f"项目已保存至 {path}")

    def _open_project(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "打开报价项目", "", "项目文件 (*.qproj.json *.json)")
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            if "config" in data:
                self.config = AppConfig.from_dict(data["config"])
            if "items" in data:
                self.items = [DrawingItem.from_dict(x) for x in data["items"]]
            self.recalculate_all()
            self.status_lbl.setText(f"已加载项目 {path}（{len(self.items)} 张图纸）")
        except Exception as exc:
            QMessageBox.critical(self, "打开失败", f"项目文件解析失败：\n{exc}")
