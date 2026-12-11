"""标准化人工审核签核栏组件（审核状态、审核人、日期、备注及下一步按钮）。"""

from __future__ import annotations

import datetime as dt
from typing import Optional

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
)

from app.models import StageReview


class StageReviewBar(QFrame):
    """挂载在各步骤底部的标准化人工审核签核栏。"""

    review_saved = Signal(object)  # StageReview
    next_requested = Signal()

    def __init__(self, stage_title: str, next_btn_text: str = "保存审核并进入下一步 →", show_next: bool = True, parent=None):
        super().__init__(parent)
        self._review: Optional[StageReview] = None
        self._loading = False
        self.setStyleSheet(
            "StageReviewBar { background:#FFFFFF; border:1px solid #CBD5E1; border-top:3px solid #1E3A8A; border-radius:6px; }"
        )
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(8)

        self.lbl_title = QLabel(f"【{stage_title}】")
        self.lbl_title.setStyleSheet("font-weight:700; color:#1E3A8A;")

        self.lbl_status = QLabel("待审核")
        self.lbl_status.setStyleSheet("padding:3px 8px; border-radius:4px; background:#FEF3C7; color:#92400E; font-weight:700;")

        self.ed_reviewer = QLineEdit()
        self.ed_reviewer.setPlaceholderText("审核人姓名")
        self.ed_reviewer.setMaximumWidth(110)

        self.ed_date = QLineEdit()
        self.ed_date.setPlaceholderText("YYYY-MM-DD")
        self.ed_date.setMaximumWidth(105)

        self.ed_remark = QLineEdit()
        self.ed_remark.setPlaceholderText("填写人工审核意见、修改记录或追溯说明...")

        btn_pass = QPushButton("✓ 审核通过")
        btn_pass.setProperty("success", True)
        btn_pass.clicked.connect(lambda: self._apply_status("已通过"))

        btn_reject = QPushButton("✕ 退回修改")
        btn_reject.setProperty("danger", True)
        btn_reject.clicked.connect(lambda: self._apply_status("退回修改"))

        self.btn_next = QPushButton(next_btn_text)
        self.btn_next.clicked.connect(self._on_next_clicked)

        lay.addWidget(self.lbl_title)
        lay.addWidget(self.lbl_status)
        lay.addWidget(QLabel("审核人:"))
        lay.addWidget(self.ed_reviewer)
        lay.addWidget(QLabel("日期:"))
        lay.addWidget(self.ed_date)
        lay.addWidget(QLabel("备注:"))
        lay.addWidget(self.ed_remark, 1)
        lay.addWidget(btn_pass)
        lay.addWidget(btn_reject)
        if show_next:
            lay.addWidget(self.btn_next)

        self.ed_reviewer.editingFinished.connect(self._sync_fields)
        self.ed_date.editingFinished.connect(self._sync_fields)
        self.ed_remark.editingFinished.connect(self._sync_fields)

    def bind_review(self, review: Optional[StageReview], default_reviewer: str = "") -> None:
        self._loading = True
        self._review = review
        if review is None:
            self.lbl_status.setText("未加载")
            self.ed_reviewer.setText("")
            self.ed_date.setText(dt.date.today().strftime("%Y-%m-%d"))
            self.ed_remark.setText("")
        else:
            if not review.date:
                review.date = dt.date.today().strftime("%Y-%m-%d")
            if not review.reviewer and default_reviewer:
                review.reviewer = default_reviewer
            self.ed_reviewer.setText(review.reviewer)
            self.ed_date.setText(review.date)
            self.ed_remark.setText(review.remark)
            self._render_status(review.status)
        self._loading = False

    def _render_status(self, status: str) -> None:
        self.lbl_status.setText(status)
        if status == "已通过":
            self.lbl_status.setStyleSheet("padding:3px 8px; border-radius:4px; background:#DCFCE7; color:#166534; font-weight:700;")
        elif status == "退回修改":
            self.lbl_status.setStyleSheet("padding:3px 8px; border-radius:4px; background:#FEE2E2; color:#991B1B; font-weight:700;")
        else:
            self.lbl_status.setStyleSheet("padding:3px 8px; border-radius:4px; background:#FEF3C7; color:#92400E; font-weight:700;")

    def _sync_fields(self) -> None:
        if self._loading or self._review is None:
            return
        self._review.reviewer = self.ed_reviewer.text().strip()
        self._review.date = self.ed_date.text().strip() or dt.date.today().strftime("%Y-%m-%d")
        self._review.remark = self.ed_remark.text().strip()
        self._review.updated_at = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.review_saved.emit(self._review)

    def _apply_status(self, status: str) -> None:
        if self._review is None:
            return
        self._review.status = status
        self._sync_fields()
        self._render_status(status)

    def _on_next_clicked(self) -> None:
        if self._review is not None:
            if self._review.status == "待审核":
                self._review.status = "已通过"
                self._render_status("已通过")
            self._sync_fields()
        self.next_requested.emit()
