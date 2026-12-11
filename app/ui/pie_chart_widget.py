"""基于 QPainter 的实时成本构成矢量饼图组件。"""

from __future__ import annotations

from typing import List, Tuple

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget


PALETTE = [
    "#2563EB",  # 材料费
    "#0D9488",  # 成型与烧结
    "#F59E0B",  # 精密车铣
    "#DC2626",  # 磨削与精研
    "#7C3AED",  # 标准/检验附加
    "#64748B",  # 损耗与管理费
    "#10B981",  # 报价利润
]


class CostPieChartWidget(QWidget):
    """实时绘制成本构成饼图及占比图例。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._slices: List[Tuple[str, float]] = []
        self._title: str = "实时成本构成占比"
        self.setMinimumSize(360, 260)

    def set_data(self, slices: List[Tuple[str, float]], title: str = "实时成本构成占比") -> None:
        self._slices = [(k, max(0.0, float(v))) for k, v in slices]
        self._title = title
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.rect()

        painter.fillRect(rect, QColor("#FFFFFF"))
        painter.setPen(QPen(QColor("#CBD5E1"), 1))
        painter.drawRoundedRect(rect.adjusted(1, 1, -2, -2), 6, 6)

        painter.setPen(QColor("#0F172A"))
        painter.setFont(QFont("Microsoft YaHei", 11, QFont.Weight.Bold))
        painter.drawText(QRectF(14, 10, rect.width() - 28, 24), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._title)

        total = sum(v for _, v in self._slices)
        if total <= 0:
            painter.setPen(QColor("#64748B"))
            painter.setFont(QFont("Microsoft YaHei", 10))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "暂无有效报价成本数据")
            return

        # 左侧绘制饼图，右侧绘制明细图例
        avail_h = max(120, rect.height() - 52)
        dia = min(avail_h, max(120, int(rect.width() * 0.44)))
        pie_rect = QRectF(20, 42 + (avail_h - dia) / 2.0, dia, dia)

        start_angle = 90 * 16
        for idx, (label, val) in enumerate(self._slices):
            if val <= 0:
                continue
            span = int(round((val / total) * 360.0 * 16))
            color = QColor(PALETTE[idx % len(PALETTE)])
            painter.setBrush(QBrush(color))
            painter.setPen(QPen(QColor("#FFFFFF"), 2))
            painter.drawPie(pie_rect, start_angle, -span)
            start_angle -= span

        # 内挖空白形成美观环形图
        hole_d = dia * 0.48
        hole_rect = QRectF(
            pie_rect.center().x() - hole_d / 2.0,
            pie_rect.center().y() - hole_d / 2.0,
            hole_d,
            hole_d,
        )
        painter.setBrush(QBrush(QColor("#FFFFFF")))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(hole_rect)

        painter.setPen(QColor("#0F172A"))
        painter.setFont(QFont("Microsoft YaHei", 9, QFont.Weight.Bold))
        painter.drawText(hole_rect, Qt.AlignmentFlag.AlignCenter, f"总金额\n¥{total:,.0f}")

        # 右侧图例
        lx = pie_rect.right() + 18
        ly = 46.0
        row_h = max(22.0, (rect.height() - 56) / max(1, len(self._slices)))
        painter.setFont(QFont("Microsoft YaHei", 9))
        for idx, (label, val) in enumerate(self._slices):
            pct = (val / total) * 100.0 if total > 0 else 0.0
            color = QColor(PALETTE[idx % len(PALETTE)])
            painter.setBrush(QBrush(color))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(QRectF(lx, ly + 4, 12, 12), 2, 2)

            painter.setPen(QColor("#1E293B"))
            txt = f"{label}:  {pct:5.1f}%  (¥{val:,.2f})"
            painter.drawText(QRectF(lx + 18, ly, rect.width() - lx - 26, row_h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, txt)
            ly += row_h
