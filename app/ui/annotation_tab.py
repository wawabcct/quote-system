"""页签2：QGraphicsView 交互式图纸标注工作台（工艺红字 + 气泡图 + 特征微调）。"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Callable, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsLineItem,
    QGraphicsPixmapItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.drawing_exporter import (
    export_bubble_drawing,
    export_inspection_report,
    export_process_drawing,
)
from app.models import (
    FEATURE_TYPE_OPTIONS,
    PART_CATEGORY_OPTIONS,
    PRESS_MODE_OPTIONS,
    STANDARD_STAMPS,
    SURFACE_POLISH_OPTIONS,
    AppConfig,
    DrawingItem,
    DrawingNoteRequirement,
    FeatureAnnotation,
    RedactionMask,
    StampAnnotation,
)
from app.ocr_recognizer import load_drawing_image, recognize_drawing_item
from app.pricing_engine import calculate_quote
from app.process_engine import compute_drawing_process


class DraggableBubbleItem(QGraphicsEllipseItem):
    """可拖拽的红圈编号气泡图元。"""

    def __init__(self, feat: FeatureAnnotation, img_w: int, img_h: int, radius: float, on_moved: Callable[[], None]):
        super().__init__(-radius, -radius, radius * 2, radius * 2)
        self.feat = feat
        self.img_w = max(1, img_w)
        self.img_h = max(1, img_h)
        self.on_moved = on_moved
        self.setPos(feat.bubble_x * self.img_w, feat.bubble_y * self.img_h)
        self.setBrush(QBrush(QColor(255, 255, 255, 235)))
        self.setPen(QPen(QColor(215, 24, 24), max(2.0, radius * 0.14)))
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.setZValue(20)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

        txt = QGraphicsSimpleTextItem(str(feat.bubble_no), self)
        f = QFont("Microsoft YaHei", max(10, int(radius * 0.85)), QFont.Weight.Bold)
        txt.setFont(f)
        txt.setBrush(QBrush(QColor(215, 24, 24)))
        br = txt.boundingRect()
        txt.setPos(-br.width() / 2.0, -br.height() / 2.0)

        self.leader: Optional[QGraphicsLineItem] = None

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged and self.leader is not None:
            pos = self.pos()
            ax = self.feat.anchor_x * self.img_w
            ay = self.feat.anchor_y * self.img_h
            self.leader.setLine(ax, ay, pos.x(), pos.y())
        return super().itemChange(change, value)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        pos = self.pos()
        self.feat.bubble_x = min(0.99, max(0.01, pos.x() / self.img_w))
        self.feat.bubble_y = min(0.99, max(0.01, pos.y() / self.img_h))
        self.on_moved()


class DraggableProcessItem(QGraphicsRectItem):
    """可拖拽的车铣工艺红字图元。"""

    def __init__(self, feat: FeatureAnnotation, img_w: int, img_h: int, font_px: int, show_grind: bool, on_moved: Callable[[], None]):
        super().__init__()
        self.feat = feat
        self.img_w = max(1, img_w)
        self.img_h = max(1, img_h)
        self.on_moved = on_moved

        lines = []
        if feat.process_text:
            lines.append(feat.process_text)
        if show_grind and feat.grind_text:
            lines.append(feat.grind_text)
        if show_grind and feat.shrunk_tol_text:
            lines.append(f"[内控:{feat.shrunk_tol_text}]")
        label = "\n".join(lines)

        txt = QGraphicsSimpleTextItem(label, self)
        f = QFont("Microsoft YaHei", max(10, font_px), QFont.Weight.Bold)
        txt.setFont(f)
        txt.setBrush(QBrush(QColor(210, 20, 20)))
        br = txt.boundingRect()
        pad = 4.0
        self.setRect(-br.width() / 2.0 - pad, -br.height() / 2.0 - pad, br.width() + pad * 2, br.height() + pad * 2)
        txt.setPos(-br.width() / 2.0, -br.height() / 2.0)

        self.setPos(feat.process_x * self.img_w, feat.process_y * self.img_h)
        self.setBrush(QBrush(QColor(255, 250, 250, 225)))
        self.setPen(QPen(QColor(240, 140, 140, 180), 1.0))
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.setZValue(15)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.leader: Optional[QGraphicsLineItem] = None

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged and self.leader is not None:
            pos = self.pos()
            ax = self.feat.anchor_x * self.img_w
            ay = self.feat.anchor_y * self.img_h
            self.leader.setLine(ax, ay, pos.x(), pos.y())
        return super().itemChange(change, value)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        pos = self.pos()
        self.feat.process_x = min(0.99, max(0.01, pos.x() / self.img_w))
        self.feat.process_y = min(0.99, max(0.01, pos.y() / self.img_h))
        self.on_moved()


class DraggableStampItem(QGraphicsRectItem):
    """可拖拽的红框工艺印章图元。"""

    def __init__(self, stamp: StampAnnotation, img_w: int, img_h: int, font_px: int, on_moved: Callable[[], None]):
        super().__init__()
        self.stamp = stamp
        self.img_w = max(1, img_w)
        self.img_h = max(1, img_h)
        self.on_moved = on_moved

        txt = QGraphicsSimpleTextItem(stamp.text, self)
        f = QFont("Microsoft YaHei", max(12, font_px), QFont.Weight.Bold)
        txt.setFont(f)
        txt.setBrush(QBrush(QColor(210, 20, 20)))
        br = txt.boundingRect()
        px, py = (10.0, 5.0) if stamp.framed else (4.0, 2.0)
        self.setRect(-br.width() / 2.0 - px, -br.height() / 2.0 - py, br.width() + px * 2, br.height() + py * 2)
        txt.setPos(-br.width() / 2.0, -br.height() / 2.0)

        self.setPos(stamp.x * self.img_w, stamp.y * self.img_h)
        self.setBrush(QBrush(QColor(255, 255, 255, 235)))
        if stamp.framed:
            self.setPen(QPen(QColor(210, 20, 20), 3.0))
        else:
            self.setPen(QPen(Qt.PenStyle.NoPen))
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setZValue(25)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        pos = self.pos()
        self.stamp.x = min(0.98, max(0.02, pos.x() / self.img_w))
        self.stamp.y = min(0.98, max(0.02, pos.y() / self.img_h))
        self.stamp.auto = False
        self.on_moved()


class DraggableRequirementItem(QGraphicsRectItem):
    """可拖拽的图纸附带技术要求标注图元。"""

    def __init__(self, req: DrawingNoteRequirement, img_w: int, img_h: int, font_px: int, on_moved: Callable[[], None]):
        super().__init__()
        self.req = req
        self.img_w = max(1, img_w)
        self.img_h = max(1, img_h)
        self.on_moved = on_moved

        txt = QGraphicsSimpleTextItem(req.annotation_text, self)
        f = QFont("Microsoft YaHei", max(10, font_px), QFont.Weight.Bold)
        txt.setFont(f)
        color = QColor(210, 20, 20) if req.category in ("打字标记", "未注倒角", "抛光光带") else QColor(25, 85, 190)
        txt.setBrush(QBrush(color))
        br = txt.boundingRect()
        px, py = 6.0, 3.0
        self.setRect(-br.width() / 2.0 - px, -br.height() / 2.0 - py, br.width() + px * 2, br.height() + py * 2)
        txt.setPos(-br.width() / 2.0, -br.height() / 2.0)

        self.setPos(req.x * self.img_w, req.y * self.img_h)
        self.setBrush(QBrush(QColor(255, 252, 245, 235)))
        self.setPen(QPen(color, 1.5 if req.framed else 0.8))
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setZValue(22)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        pos = self.pos()
        self.req.x = min(0.98, max(0.02, pos.x() / self.img_w))
        self.req.y = min(0.98, max(0.02, pos.y() / self.img_h))
        self.on_moved()


class DraggableMaskItem(QGraphicsRectItem):
    """可拖拽的客户 Logo / 版权栏脱敏白框。"""

    def __init__(self, mask: RedactionMask, img_w: int, img_h: int, on_moved: Callable[[], None]):
        super().__init__(0, 0, mask.w * max(1, img_w), mask.h * max(1, img_h))
        self.mask = mask
        self.img_w = max(1, img_w)
        self.img_h = max(1, img_h)
        self.on_moved = on_moved
        self.setPos(mask.x * self.img_w, mask.y * self.img_h)
        self.setBrush(QBrush(QColor(255, 255, 255, 240)))
        self.setPen(QPen(QColor(148, 163, 184), 1.5, Qt.PenStyle.DashLine))
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setZValue(8)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        pos = self.pos()
        self.mask.x = min(0.95, max(0.0, pos.x() / self.img_w))
        self.mask.y = min(0.95, max(0.0, pos.y() / self.img_h))
        self.on_moved()


class DrawingGraphicsView(QGraphicsView):
    """支持滚轮缩放与点击添加标注的图纸视图。"""

    canvas_clicked = Signal(float, float)  # scene_x, scene_y

    def __init__(self, scene: QGraphicsScene, parent=None):
        super().__init__(scene, parent)
        self.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.add_mode = False

    def set_add_mode(self, enabled: bool) -> None:
        self.add_mode = enabled
        self.setDragMode(QGraphicsView.DragMode.NoDrag if enabled else QGraphicsView.DragMode.ScrollHandDrag)
        self.viewport().setCursor(Qt.CursorShape.CrossCursor if enabled else Qt.CursorShape.ArrowCursor)

    def wheelEvent(self, event):
        factor = 1.15 if event.angleDelta().y() > 0 else (1.0 / 1.15)
        self.scale(factor, factor)

    def mousePressEvent(self, event):
        if self.add_mode and event.button() == Qt.MouseButton.LeftButton:
            pt = self.mapToScene(event.pos())
            self.canvas_clicked.emit(pt.x(), pt.y())
            return
        super().mousePressEvent(event)


class AnnotationTab(QWidget):
    """交互式图纸标注与工艺精修工作台。"""

    data_changed = Signal()

    def __init__(self, get_config: Callable[[], AppConfig], get_items: Callable[[], List[DrawingItem]], parent=None):
        super().__init__(parent)
        self._get_config = get_config
        self._get_items = get_items
        self._current_item: Optional[DrawingItem] = None
        self._img_w = 1
        self._img_h = 1
        self._loading = False
        self._init_ui()

    def _init_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter)

        # 左栏：图纸快速切换列表
        left_w = QWidget()
        left_l = QVBoxLayout(left_w)
        left_l.setContentsMargins(0, 0, 0, 0)
        left_l.addWidget(QLabel("图纸列表 (点击切换):"))
        self.drawing_list = QListWidget()
        self.drawing_list.currentRowChanged.connect(self._on_list_row_changed)
        left_l.addWidget(self.drawing_list, 1)
        left_w.setMinimumWidth(190)
        left_w.setMaximumWidth(260)
        splitter.addWidget(left_w)

        # 中栏：图纸交互画布 + 图层控制条
        mid_w = QWidget()
        mid_l = QVBoxLayout(mid_w)
        mid_l.setContentsMargins(4, 0, 4, 0)

        tool_bar = QHBoxLayout()
        self.chk_show_proc = QCheckBox("工艺红字")
        self.chk_show_proc.setChecked(True)
        self.chk_show_proc.stateChanged.connect(self._redraw_overlays)

        self.chk_show_grind = QCheckBox("磨削/缩公差")
        self.chk_show_grind.setChecked(True)
        self.chk_show_grind.stateChanged.connect(self._redraw_overlays)

        self.chk_show_req = QCheckBox("附带要求")
        self.chk_show_req.setChecked(True)
        self.chk_show_req.stateChanged.connect(self._redraw_overlays)

        self.chk_show_bubble = QCheckBox("红圈气泡")
        self.chk_show_bubble.setChecked(True)
        self.chk_show_bubble.stateChanged.connect(self._redraw_overlays)

        self.chk_show_stamps = QCheckBox("工艺红章")
        self.chk_show_stamps.setChecked(True)
        self.chk_show_stamps.stateChanged.connect(self._redraw_overlays)

        self.chk_show_mask = QCheckBox("脱敏遮罩")
        self.chk_show_mask.setChecked(True)
        self.chk_show_mask.stateChanged.connect(self._redraw_overlays)

        self.btn_add_mode = QPushButton("点击图纸加标注: 关")
        self.btn_add_mode.setCheckable(True)
        self.btn_add_mode.setProperty("secondary", True)
        self.btn_add_mode.toggled.connect(self._toggle_add_mode)

        btn_rot_l = QPushButton("左旋90°")
        btn_rot_l.setProperty("secondary", True)
        btn_rot_l.clicked.connect(lambda: self._rotate_current(-90))

        btn_rot_r = QPushButton("右旋90°")
        btn_rot_r.setProperty("secondary", True)
        btn_rot_r.clicked.connect(lambda: self._rotate_current(90))

        btn_fit = QPushButton("适应窗口")
        btn_fit.setProperty("secondary", True)
        btn_fit.clicked.connect(self._fit_view)

        btn_re_ocr = QPushButton("重新识别此图")
        btn_re_ocr.clicked.connect(self._re_recognize_current)

        tool_bar.addWidget(self.chk_show_proc)
        tool_bar.addWidget(self.chk_show_grind)
        tool_bar.addWidget(self.chk_show_req)
        tool_bar.addWidget(self.chk_show_bubble)
        tool_bar.addWidget(self.chk_show_stamps)
        tool_bar.addWidget(self.chk_show_mask)
        tool_bar.addWidget(self.btn_add_mode)
        tool_bar.addStretch(1)
        tool_bar.addWidget(btn_rot_l)
        tool_bar.addWidget(btn_rot_r)
        tool_bar.addWidget(btn_fit)
        tool_bar.addWidget(btn_re_ocr)
        mid_l.addLayout(tool_bar)

        # 第二条工具栏：视频标准印章库一键加盖 & 客户Logo脱敏遮罩
        stamp_bar = QHBoxLayout()
        stamp_bar.addWidget(QLabel("企业印章库:"))
        self.cb_stamp_pick = QComboBox()
        self.cb_stamp_pick.setEditable(True)
        self.cb_stamp_pick.addItems(STANDARD_STAMPS)
        btn_add_stamp = QPushButton("+ 加盖红框印章")
        btn_add_stamp.setProperty("secondary", True)
        btn_add_stamp.clicked.connect(self._add_selected_stamp)
        btn_del_stamp = QPushButton("- 清除手工印章")
        btn_del_stamp.setProperty("secondary", True)
        btn_del_stamp.clicked.connect(self._clear_manual_stamps)
        btn_add_mask = QPushButton("一键脱敏客户Logo/版权栏")
        btn_add_mask.setProperty("secondary", True)
        btn_add_mask.clicked.connect(self._toggle_crane_redaction)
        stamp_bar.addWidget(self.cb_stamp_pick)
        stamp_bar.addWidget(btn_add_stamp)
        stamp_bar.addWidget(btn_del_stamp)
        stamp_bar.addStretch(1)
        stamp_bar.addWidget(btn_add_mask)
        mid_l.addLayout(stamp_bar)

        self.scene = QGraphicsScene(self)
        self.view = DrawingGraphicsView(self.scene)
        self.view.canvas_clicked.connect(self._on_canvas_clicked)
        mid_l.addWidget(self.view, 1)

        self.process_banner = QLabel("工艺摘要：未加载图纸")
        self.process_banner.setStyleSheet("background:#EFF6FF; color:#1E3A8A; padding:6px 10px; border-radius:4px; font-weight:600;")
        mid_l.addWidget(self.process_banner)
        splitter.addWidget(mid_w)

        # 右栏：工艺/报价参数精修 + 特征标注表
        right_scroll = QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setMinimumWidth(410)
        right_inner = QWidget()
        right_l = QVBoxLayout(right_inner)
        right_l.setSpacing(8)

        # 属性面板
        grp_prop = QGroupBox("图纸核心工艺与报价参数（实时重算）")
        form = QFormLayout(grp_prop)
        self.ed_dno = QLineEdit()
        self.ed_part = QLineEdit()
        self.cb_part_cat = QComboBox()
        self.cb_part_cat.addItems(PART_CATEGORY_OPTIONS)
        self.ed_unit = QLineEdit()
        self.cb_mat = QComboBox()
        self.cb_press = QComboBox()
        self.cb_press.addItems(PRESS_MODE_OPTIONS)
        self.chk_crane = QCheckBox("克兰规范(缩公差+抛光磨削余量)")
        self.sp_od = QDoubleSpinBox(); self.sp_od.setRange(0.5, 2500); self.sp_od.setDecimals(2)
        self.sp_id = QDoubleSpinBox(); self.sp_id.setRange(0.0, 2400); self.sp_id.setDecimals(2)
        self.sp_h = QDoubleSpinBox(); self.sp_h.setRange(0.2, 1500); self.sp_h.setDecimals(2)
        self.sp_shape = QDoubleSpinBox(); self.sp_shape.setRange(0.3, 1.5); self.sp_shape.setSingleStep(0.05); self.sp_shape.setDecimals(2)
        self.sp_qty = QSpinBox(); self.sp_qty.setRange(1, 1000000)

        self.sp_step = QSpinBox(); self.sp_step.setRange(0, 50)
        self.sp_groove = QSpinBox(); self.sp_groove.setRange(0, 50)
        self.sp_hole = QSpinBox(); self.sp_hole.setRange(0, 200)
        self.sp_slot = QSpinBox(); self.sp_slot.setRange(0, 200)
        self.sp_fslot = QSpinBox(); self.sp_fslot.setRange(0, 100)

        self.sp_dtol = QDoubleSpinBox(); self.sp_dtol.setRange(0.001, 5.0); self.sp_dtol.setDecimals(3); self.sp_dtol.setSingleStep(0.01)
        self.sp_gtol = QDoubleSpinBox(); self.sp_gtol.setRange(0.001, 5.0); self.sp_gtol.setDecimals(3); self.sp_gtol.setSingleStep(0.01)
        self.sp_ra = QDoubleSpinBox(); self.sp_ra.setRange(0.02, 25.0); self.sp_ra.setDecimals(2); self.sp_ra.setSingleStep(0.1)
        self.cb_polish = QComboBox(); self.cb_polish.addItems(SURFACE_POLISH_OPTIONS)

        self.chk_fg = QCheckBox("全磨单位")
        self.chk_dg = QCheckBox("双面磨")
        self.chk_gr = QCheckBox("撑石墨棒烧结")
        self.chk_mark = QCheckBox("打字/批号")
        self.chk_pack = QCheckBox("吸塑/特殊包装")
        self.chk_insp = QCheckBox("全尺寸检验")

        self.sp_std_c = QDoubleSpinBox(); self.sp_std_c.setRange(0.2, 5.0); self.sp_std_c.setDecimals(2); self.sp_std_c.setSingleStep(0.05)
        self.sp_adj_c = QDoubleSpinBox(); self.sp_adj_c.setRange(0.2, 5.0); self.sp_adj_c.setDecimals(2); self.sp_adj_c.setSingleStep(0.05)

        form.addRow("图号:", self.ed_dno)
        form.addRow("零件名称:", self.ed_part)
        form.addRow("零件分类:", self.cb_part_cat)
        form.addRow("客户单位:", self.ed_unit)
        form.addRow("材质:", self.cb_mat)
        form.addRow("压制方式:", self.cb_press)
        form.addRow("", self.chk_crane)

        dim_row = QHBoxLayout()
        dim_row.addWidget(QLabel("外径")); dim_row.addWidget(self.sp_od)
        dim_row.addWidget(QLabel("内径")); dim_row.addWidget(self.sp_id)
        dim_row.addWidget(QLabel("总高")); dim_row.addWidget(self.sp_h)
        form.addRow("成品规格(mm):", dim_row)

        q_row = QHBoxLayout()
        q_row.addWidget(QLabel("数量")); q_row.addWidget(self.sp_qty)
        q_row.addWidget(QLabel("形状系数")); q_row.addWidget(self.sp_shape)
        form.addRow("批量与体积系数:", q_row)

        cnt_row = QHBoxLayout()
        cnt_row.addWidget(QLabel("台阶")); cnt_row.addWidget(self.sp_step)
        cnt_row.addWidget(QLabel("环槽")); cnt_row.addWidget(self.sp_groove)
        cnt_row.addWidget(QLabel("孔")); cnt_row.addWidget(self.sp_hole)
        cnt_row.addWidget(QLabel("槽")); cnt_row.addWidget(self.sp_slot)
        cnt_row.addWidget(QLabel("小槽")); cnt_row.addWidget(self.sp_fslot)
        form.addRow("特征数量:", cnt_row)

        tol_row = QHBoxLayout()
        tol_row.addWidget(QLabel("尺寸±")); tol_row.addWidget(self.sp_dtol)
        tol_row.addWidget(QLabel("形位")); tol_row.addWidget(self.sp_gtol)
        tol_row.addWidget(QLabel("Ra")); tol_row.addWidget(self.sp_ra)
        form.addRow("精度与光洁度:", tol_row)

        form.addRow("抛光/光带:", self.cb_polish)

        chk_row1 = QHBoxLayout()
        chk_row1.addWidget(self.chk_fg); chk_row1.addWidget(self.chk_dg); chk_row1.addWidget(self.chk_gr)
        form.addRow("加工要求:", chk_row1)

        chk_row2 = QHBoxLayout()
        chk_row2.addWidget(self.chk_mark); chk_row2.addWidget(self.chk_pack); chk_row2.addWidget(self.chk_insp)
        form.addRow("交付标准:", chk_row2)

        coef_row = QHBoxLayout()
        coef_row.addWidget(QLabel("标准系数")); coef_row.addWidget(self.sp_std_c)
        coef_row.addWidget(QLabel("人工微调")); coef_row.addWidget(self.sp_adj_c)
        form.addRow("报价系数:", coef_row)

        self.price_preview = QLabel("不含税单价: ¥0.00 | 含税单价: ¥0.00 | 含税小计: ¥0.00")
        self.price_preview.setStyleSheet("background:#ECFDF5; color:#065F46; padding:6px 8px; border-radius:4px; font-weight:700;")
        form.addRow(self.price_preview)

        # 绑定全部输入控件信号
        for w in (self.ed_dno, self.ed_part, self.ed_unit):
            w.editingFinished.connect(self._on_prop_edited)
        for w in (self.cb_mat, self.cb_press, self.cb_polish, self.cb_part_cat):
            w.currentTextChanged.connect(self._on_prop_edited)
        for w in (self.sp_od, self.sp_id, self.sp_h, self.sp_shape, self.sp_qty,
                  self.sp_step, self.sp_groove, self.sp_hole, self.sp_slot, self.sp_fslot,
                  self.sp_dtol, self.sp_gtol, self.sp_ra, self.sp_std_c, self.sp_adj_c):
            w.valueChanged.connect(self._on_prop_edited)
        for w in (self.chk_fg, self.chk_dg, self.chk_gr, self.chk_mark, self.chk_pack, self.chk_insp, self.chk_crane):
            w.stateChanged.connect(self._on_prop_edited)

        right_l.addWidget(grp_prop)

        # 右下角改为 2 个清晰页签：特征明细表 / 图纸附带要求与白话规则核对
        self.right_sub_tabs = QTabWidget()

        # 页签A：特征标注明细表
        feat_w = QWidget()
        feat_l = QVBoxLayout(feat_w)
        f_btn_row = QHBoxLayout()
        btn_add_f = QPushButton("+ 新增特征")
        btn_add_f.setProperty("secondary", True)
        btn_add_f.clicked.connect(self._add_blank_feature)
        btn_del_f = QPushButton("- 删除选中特征")
        btn_del_f.setProperty("danger", True)
        btn_del_f.clicked.connect(self._delete_selected_feature)
        f_btn_row.addWidget(btn_add_f)
        f_btn_row.addWidget(btn_del_f)
        f_btn_row.addStretch(1)
        feat_l.addLayout(f_btn_row)

        self.feat_table = QTableWidget(0, 8)
        self.feat_table.setHorizontalHeaderLabels(["#", "原图尺寸", "特征类型", "名义值", "需磨", "车铣标注", "磨削/缩公差", "计算规则依据"])
        self.feat_table.setMinimumHeight(230)
        self.feat_table.cellChanged.connect(self._on_feat_cell_changed)
        feat_l.addWidget(self.feat_table)
        self.right_sub_tabs.addTab(feat_w, "特征尺寸与工艺标注")

        # 页签B：图纸附带技术要求 & 中文规则白话核对
        req_w = QWidget()
        req_l = QVBoxLayout(req_w)
        r_btn_row = QHBoxLayout()
        btn_add_r = QPushButton("+ 新增附带要求")
        btn_add_r.setProperty("secondary", True)
        btn_add_r.clicked.connect(self._add_blank_requirement)
        btn_del_r = QPushButton("- 删除选中要求")
        btn_del_r.setProperty("danger", True)
        btn_del_r.clicked.connect(self._delete_selected_requirement)
        r_btn_row.addWidget(btn_add_r)
        r_btn_row.addWidget(btn_del_r)
        r_btn_row.addStretch(1)
        req_l.addLayout(r_btn_row)

        self.req_table = QTableWidget(0, 4)
        self.req_table.setHorizontalHeaderLabels(["启用", "要求类别", "图上中文标注内容（可编辑）", "原图依据"])
        self.req_table.setMinimumHeight(140)
        self.req_table.cellChanged.connect(self._on_req_cell_changed)
        req_l.addWidget(self.req_table)

        req_l.addWidget(QLabel("工艺规则白话核对清单（不懂图纸可直接看这里）："))
        self.audit_text = QPlainTextEdit()
        self.audit_text.setReadOnly(True)
        self.audit_text.setMinimumHeight(140)
        req_l.addWidget(self.audit_text)
        self.right_sub_tabs.addTab(req_w, "附带要求与规则说明")

        right_l.addWidget(self.right_sub_tabs)

        # 单图导出按钮区
        exp_row = QHBoxLayout()
        btn_exp_proc = QPushButton("导出工艺标注图")
        btn_exp_proc.setProperty("success", True)
        btn_exp_proc.clicked.connect(self._export_single_process)
        btn_exp_bub = QPushButton("导出气泡图PDF")
        btn_exp_bub.setProperty("success", True)
        btn_exp_bub.clicked.connect(self._export_single_bubble)
        btn_exp_rep = QPushButton("导出全尺寸检验报告")
        btn_exp_rep.setProperty("success", True)
        btn_exp_rep.clicked.connect(self._export_single_report)
        exp_row.addWidget(btn_exp_proc)
        exp_row.addWidget(btn_exp_bub)
        exp_row.addWidget(btn_exp_rep)
        right_l.addLayout(exp_row)

        right_scroll.setWidget(right_inner)
        splitter.addWidget(right_scroll)
        splitter.setStretchFactor(1, 3)
        splitter.setStretchFactor(2, 2)

    def refresh_list(self, select_uid: str | None = None) -> None:
        cfg = self._get_config()
        self._loading = True
        cur_mat = self.cb_mat.currentText()
        self.cb_mat.clear()
        self.cb_mat.addItems([m.name for m in cfg.materials])
        if cur_mat:
            self.cb_mat.setCurrentText(cur_mat)

        items = self._get_items()
        target_uid = select_uid or (self._current_item.uid if self._current_item else None)
        self.drawing_list.clear()
        sel_row = 0 if items else -1
        for i, it in enumerate(items):
            li = QListWidgetItem(f"{it.drawing_no or it.file_name}  ({it.material})")
            li.setData(Qt.ItemDataRole.UserRole, it.uid)
            self.drawing_list.addItem(li)
            if it.uid == target_uid:
                sel_row = i
        self._loading = False
        if sel_row >= 0:
            self.drawing_list.setCurrentRow(sel_row)
            self.load_item(items[sel_row])
        else:
            self._current_item = None
            self.scene.clear()

    def select_item_by_uid(self, uid: str) -> None:
        self.refresh_list(select_uid=uid)

    def _on_list_row_changed(self, row: int) -> None:
        if self._loading or row < 0:
            return
        uid = self.drawing_list.item(row).data(Qt.ItemDataRole.UserRole)
        for it in self._get_items():
            if it.uid == uid:
                self.load_item(it)
                break

    def load_item(self, item: DrawingItem) -> None:
        self._current_item = item
        cfg = self._get_config()
        self._loading = True
        self.cb_mat.clear()
        self.cb_mat.addItems([m.name for m in cfg.materials])

        self.ed_dno.setText(item.drawing_no)
        self.ed_part.setText(item.part_name)
        self.cb_part_cat.setCurrentText(item.part_category)
        self.ed_unit.setText(item.customer_unit)
        self.cb_mat.setCurrentText(item.material)
        self.cb_press.setCurrentText(item.press_mode)
        self.chk_crane.setChecked(item.is_crane_customer)
        self.sp_od.setValue(item.od)
        self.sp_id.setValue(item.id_val)
        self.sp_h.setValue(item.height)
        self.sp_shape.setValue(item.shape_factor)
        self.sp_qty.setValue(item.quantity)
        self.sp_step.setValue(item.step_count)
        self.sp_groove.setValue(item.ring_groove_count)
        self.sp_hole.setValue(item.hole_count)
        self.sp_slot.setValue(item.slot_count)
        self.sp_fslot.setValue(item.fine_mill_slot_count)
        self.sp_dtol.setValue(item.tightest_dim_tol)
        self.sp_gtol.setValue(item.tightest_geom_tol)
        self.sp_ra.setValue(item.surface_ra)
        self.cb_polish.setCurrentText(item.polish_level)
        self.chk_fg.setChecked(item.is_full_grind)
        self.chk_dg.setChecked(item.is_double_grind)
        self.chk_gr.setChecked(item.use_graphite_rod)
        self.chk_mark.setChecked(item.has_marking)
        self.chk_pack.setChecked(item.has_special_pack)
        self.chk_insp.setChecked(item.has_full_inspect)
        self.sp_std_c.setValue(item.extra_std_coeff)
        self.sp_adj_c.setValue(item.manual_adj_coeff)
        self._loading = False

        self._update_summary_labels()
        self._load_feature_table()
        self._load_requirement_table()
        self._render_canvas(fit=True)

    def _update_summary_labels(self) -> None:
        item = self._current_item
        if not item:
            return
        self.process_banner.setText(item.process_summary or "工艺摘要")
        self.audit_text.setPlainText(item.rule_audit_log or "")
        q = item.quote
        self.price_preview.setText(
            f"不含税单价: ¥{q.unit_price_excl_tax:,.2f} | 含税单价: ¥{q.unit_price_incl_tax:,.2f} | 含税小计: ¥{q.subtotal_incl_tax:,.2f}"
        )

    def _render_canvas(self, fit: bool = False) -> None:
        self.scene.clear()
        item = self._current_item
        if not item or not Path(item.file_path).exists():
            return
        cfg = self._get_config()
        try:
            pil_img, _ = load_drawing_image(
                item.file_path, pdf_dpi=cfg.recognition.pdf_dpi, rotation_deg=item.rotation_deg
            )
            self._img_w, self._img_h = pil_img.size
            item.image_width, item.image_height = pil_img.size
            raw_bytes = pil_img.tobytes("raw", "RGB")
            qimg = QImage(raw_bytes, self._img_w, self._img_h, self._img_w * 3, QImage.Format.Format_RGB888)
            pix = QPixmap.fromImage(qimg.copy())
            bg = QGraphicsPixmapItem(pix)
            bg.setZValue(0)
            self.scene.addItem(bg)
            self.scene.setSceneRect(0, 0, self._img_w, self._img_h)
        except Exception as exc:
            self.scene.addText(f"图纸加载失败: {exc}")
            return

        self._draw_overlay_items()
        if fit:
            self._fit_view()

    def _redraw_overlays(self) -> None:
        # 仅保留背景图元，清理其余叠加项
        for gi in list(self.scene.items()):
            if not isinstance(gi, QGraphicsPixmapItem):
                self.scene.removeItem(gi)
        self._draw_overlay_items()

    def _draw_overlay_items(self) -> None:
        item = self._current_item
        if not item:
            return
        base = max(self._img_w, self._img_h, 800)
        radius = max(14.0, base * 0.012)
        font_px = max(12, int(base * 0.013))
        stamp_px = max(16, int(base * 0.018))

        show_grind = self.chk_show_grind.isChecked()

        if self.chk_show_mask.isChecked():
            for mask in item.redactions:
                m_item = DraggableMaskItem(mask, self._img_w, self._img_h, self._on_overlay_moved)
                self.scene.addItem(m_item)

        for idx, feat in enumerate(item.features, start=1):
            feat.bubble_no = idx
            ax = feat.anchor_x * self._img_w
            ay = feat.anchor_y * self._img_h

            if self.chk_show_proc.isChecked() and feat.show_process and (feat.process_text or (show_grind and feat.grind_text)):
                p_line = QGraphicsLineItem(ax, ay, feat.process_x * self._img_w, feat.process_y * self._img_h)
                p_line.setPen(QPen(QColor(220, 60, 60, 190), max(1.5, base * 0.001)))
                p_line.setZValue(10)
                self.scene.addItem(p_line)

                p_item = DraggableProcessItem(feat, self._img_w, self._img_h, font_px, show_grind, self._on_overlay_moved)
                p_item.leader = p_line
                self.scene.addItem(p_item)

            if self.chk_show_bubble.isChecked() and feat.show_bubble:
                b_line = QGraphicsLineItem(ax, ay, feat.bubble_x * self._img_w, feat.bubble_y * self._img_h)
                b_line.setPen(QPen(QColor(215, 24, 24), max(2.0, base * 0.0012)))
                b_line.setZValue(12)
                self.scene.addItem(b_line)

                b_item = DraggableBubbleItem(feat, self._img_w, self._img_h, radius, self._on_overlay_moved)
                b_item.leader = b_line
                self.scene.addItem(b_item)

        if self.chk_show_req.isChecked():
            for req in item.requirements:
                if req.enabled and req.annotation_text:
                    r_item = DraggableRequirementItem(req, self._img_w, self._img_h, font_px, self._on_overlay_moved)
                    self.scene.addItem(r_item)

        if self.chk_show_stamps.isChecked():
            for st in item.stamps:
                s_item = DraggableStampItem(st, self._img_w, self._img_h, stamp_px, self._on_overlay_moved)
                self.scene.addItem(s_item)

    def _on_overlay_moved(self) -> None:
        self.data_changed.emit()

    def _fit_view(self) -> None:
        if self.scene.sceneRect().width() > 0:
            self.view.fitInView(self.scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def _toggle_add_mode(self, checked: bool) -> None:
        self.view.set_add_mode(checked)
        self.btn_add_mode.setText("点击图纸加标注: 开(点图添加)" if checked else "点击图纸加标注: 关")

    def _on_canvas_clicked(self, sx: float, sy: float) -> None:
        item = self._current_item
        if not item:
            return
        nx = min(0.95, max(0.05, sx / max(1, self._img_w)))
        ny = min(0.95, max(0.05, sy / max(1, self._img_h)))
        feat = FeatureAnnotation(
            id=uuid.uuid4().hex[:8],
            bubble_no=len(item.features) + 1,
            raw_text="新标注",
            feature_type="外径",
            nominal=item.od,
            need_grind=True,
            anchor_x=nx,
            anchor_y=ny,
            bubble_x=min(0.96, nx + 0.04),
            bubble_y=max(0.04, ny - 0.04),
            process_x=min(0.96, nx + 0.05),
            process_y=min(0.96, ny + 0.03),
            source="manual",
        )
        item.features.append(feat)
        cfg = self._get_config()
        compute_drawing_process(item, cfg)
        self._load_feature_table()
        self._redraw_overlays()
        self.data_changed.emit()

    def _rotate_current(self, delta: int) -> None:
        item = self._current_item
        if not item:
            return
        item.rotation_deg = (item.rotation_deg + delta) % 360
        self._render_canvas(fit=True)
        self.data_changed.emit()

    def _re_recognize_current(self) -> None:
        item = self._current_item
        if not item:
            return
        try:
            recognize_drawing_item(item, self._get_config())
            self.load_item(item)
            self.data_changed.emit()
        except Exception as exc:
            QMessageBox.critical(self, "识别失败", f"图纸识别出错：\n{exc}")

    def _on_prop_edited(self) -> None:
        if self._loading or not self._current_item:
            return
        item = self._current_item
        item.drawing_no = self.ed_dno.text().strip()
        item.part_name = self.ed_part.text().strip()
        item.part_category = self.cb_part_cat.currentText()
        item.customer_unit = self.ed_unit.text().strip()
        item.material = self.cb_mat.currentText()
        item.press_mode = self.cb_press.currentText()
        item.is_crane_customer = self.chk_crane.isChecked()
        item.od = self.sp_od.value()
        item.id_val = self.sp_id.value()
        item.height = self.sp_h.value()
        item.shape_factor = self.sp_shape.value()
        item.quantity = self.sp_qty.value()
        item.step_count = self.sp_step.value()
        item.ring_groove_count = self.sp_groove.value()
        item.hole_count = self.sp_hole.value()
        item.slot_count = self.sp_slot.value()
        item.fine_mill_slot_count = self.sp_fslot.value()
        item.tightest_dim_tol = self.sp_dtol.value()
        item.tightest_geom_tol = self.sp_gtol.value()
        item.surface_ra = self.sp_ra.value()
        item.polish_level = self.cb_polish.currentText()
        item.is_full_grind = self.chk_fg.isChecked()
        item.is_double_grind = self.chk_dg.isChecked()
        item.use_graphite_rod = self.chk_gr.isChecked()
        item.has_marking = self.chk_mark.isChecked()
        item.has_special_pack = self.chk_pack.isChecked()
        item.has_full_inspect = self.chk_insp.isChecked()
        item.extra_std_coeff = self.sp_std_c.value()
        item.manual_adj_coeff = self.sp_adj_c.value()

        cfg = self._get_config()
        compute_drawing_process(item, cfg)
        calculate_quote(item, cfg)
        self._update_summary_labels()
        self._load_feature_table()
        self._load_requirement_table()
        self._redraw_overlays()
        self.data_changed.emit()

    def _load_feature_table(self) -> None:
        item = self._current_item
        if not item:
            self.feat_table.setRowCount(0)
            return
        self._loading = True
        self.feat_table.setRowCount(len(item.features))
        for r, feat in enumerate(item.features):
            it_no = QTableWidgetItem(str(feat.bubble_no or r + 1))
            it_no.setFlags(it_no.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.feat_table.setItem(r, 0, it_no)

            self.feat_table.setItem(r, 1, QTableWidgetItem(feat.raw_text))

            cb_type = QComboBox()
            cb_type.addItems(FEATURE_TYPE_OPTIONS)
            if feat.feature_type in FEATURE_TYPE_OPTIONS:
                cb_type.setCurrentText(feat.feature_type)
            cb_type.currentTextChanged.connect(lambda val, f=feat: self._on_feat_type_changed(f, val))
            self.feat_table.setCellWidget(r, 2, cb_type)

            self.feat_table.setItem(r, 3, QTableWidgetItem(f"{feat.nominal:g}"))

            chk = QCheckBox()
            chk.setChecked(feat.need_grind)
            chk.stateChanged.connect(lambda state, f=feat: self._on_feat_grind_changed(f, state))
            w_chk = QWidget()
            hl = QHBoxLayout(w_chk); hl.setContentsMargins(0, 0, 0, 0); hl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            hl.addWidget(chk)
            self.feat_table.setCellWidget(r, 4, w_chk)

            it_proc = QTableWidgetItem(feat.process_text)
            it_proc.setFlags(it_proc.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.feat_table.setItem(r, 5, it_proc)

            extra_txt = " ".join(x for x in (feat.grind_text, feat.shrunk_tol_text) if x)
            it_extra = QTableWidgetItem(extra_txt)
            it_extra.setFlags(it_extra.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.feat_table.setItem(r, 6, it_extra)

            it_basis = QTableWidgetItem(feat.rule_basis)
            it_basis.setFlags(it_basis.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.feat_table.setItem(r, 7, it_basis)

        self.feat_table.resizeColumnsToContents()
        self.feat_table.setColumnWidth(0, 34)
        self.feat_table.setColumnWidth(2, 108)
        self.feat_table.setColumnWidth(4, 42)
        self._loading = False

    def _load_requirement_table(self) -> None:
        item = self._current_item
        if not item:
            self.req_table.setRowCount(0)
            return
        self._loading = True
        self.req_table.setRowCount(len(item.requirements))
        for r, req in enumerate(item.requirements):
            chk = QCheckBox()
            chk.setChecked(req.enabled)
            chk.stateChanged.connect(lambda state, q=req: self._on_req_enabled_changed(q, state))
            w_chk = QWidget()
            hl = QHBoxLayout(w_chk); hl.setContentsMargins(0, 0, 0, 0); hl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            hl.addWidget(chk)
            self.req_table.setCellWidget(r, 0, w_chk)

            self.req_table.setItem(r, 1, QTableWidgetItem(req.category))
            self.req_table.setItem(r, 2, QTableWidgetItem(req.annotation_text))
            it_src = QTableWidgetItem(req.source_text)
            it_src.setFlags(it_src.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.req_table.setItem(r, 3, it_src)
        self.req_table.resizeColumnsToContents()
        self.req_table.setColumnWidth(0, 42)
        self._loading = False

    def _on_req_enabled_changed(self, req: DrawingNoteRequirement, state: int) -> None:
        if self._loading or not self._current_item:
            return
        req.enabled = state == Qt.CheckState.Checked.value
        compute_drawing_process(self._current_item, self._get_config())
        self._update_summary_labels()
        self._redraw_overlays()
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
        else:
            return
        compute_drawing_process(self._current_item, self._get_config())
        self._update_summary_labels()
        self._redraw_overlays()
        self.data_changed.emit()

    def _add_blank_requirement(self) -> None:
        if not self._current_item:
            return
        self._current_item.requirements.append(
            DrawingNoteRequirement(
                id=uuid.uuid4().hex[:8],
                category="工艺规范",
                source_text="人工补充",
                annotation_text="新增技术要求",
                enabled=True,
                x=0.50,
                y=0.18,
            )
        )
        compute_drawing_process(self._current_item, self._get_config())
        self._update_summary_labels()
        self._load_requirement_table()
        self._redraw_overlays()
        self.data_changed.emit()

    def _delete_selected_requirement(self) -> None:
        if not self._current_item:
            return
        row = self.req_table.currentRow()
        if 0 <= row < len(self._current_item.requirements):
            self._current_item.requirements.pop(row)
            compute_drawing_process(self._current_item, self._get_config())
            self._update_summary_labels()
            self._load_requirement_table()
            self._redraw_overlays()
            self.data_changed.emit()

    def _add_selected_stamp(self) -> None:
        if not self._current_item:
            return
        txt = self.cb_stamp_pick.currentText().strip()
        if not txt:
            return
        offset = (len([s for s in self._current_item.stamps if not s.auto]) % 5) * 0.05
        self._current_item.stamps.append(
            StampAnnotation(text=txt, x=0.18, y=0.35 + offset, framed=True, auto=False)
        )
        self._redraw_overlays()
        self.data_changed.emit()

    def _clear_manual_stamps(self) -> None:
        if not self._current_item:
            return
        self._current_item.stamps = [s for s in self._current_item.stamps if s.auto]
        self._redraw_overlays()
        self.data_changed.emit()

    def _toggle_crane_redaction(self) -> None:
        if not self._current_item:
            return
        if self._current_item.redactions:
            self._current_item.redactions.clear()
        else:
            self._current_item.redactions = [
                RedactionMask(id=uuid.uuid4().hex[:8], x=0.68, y=0.88, w=0.14, h=0.08),
                RedactionMask(id=uuid.uuid4().hex[:8], x=0.28, y=0.90, w=0.40, h=0.06),
            ]
        self._redraw_overlays()
        self.data_changed.emit()

    def _on_feat_type_changed(self, feat: FeatureAnnotation, val: str) -> None:
        if self._loading or not self._current_item:
            return
        feat.feature_type = val
        compute_drawing_process(self._current_item, self._get_config())
        self._load_feature_table()
        self._redraw_overlays()
        self.data_changed.emit()

    def _on_feat_grind_changed(self, feat: FeatureAnnotation, state: int) -> None:
        if self._loading or not self._current_item:
            return
        feat.need_grind = state == Qt.CheckState.Checked.value
        compute_drawing_process(self._current_item, self._get_config())
        self._load_feature_table()
        self._redraw_overlays()
        self.data_changed.emit()

    def _on_feat_cell_changed(self, row: int, col: int) -> None:
        if self._loading or not self._current_item or row >= len(self._current_item.features):
            return
        feat = self._current_item.features[row]
        txt = (self.feat_table.item(row, col).text() or "").strip()
        if col == 1:
            feat.raw_text = txt
        elif col == 3:
            try:
                feat.nominal = float(txt)
            except ValueError:
                self._load_feature_table()
                return
        else:
            return
        compute_drawing_process(self._current_item, self._get_config())
        self._load_feature_table()
        self._redraw_overlays()
        self.data_changed.emit()

    def _add_blank_feature(self) -> None:
        if not self._current_item:
            return
        idx = len(self._current_item.features) + 1
        self._current_item.features.append(
            FeatureAnnotation(
                id=uuid.uuid4().hex[:8],
                bubble_no=idx,
                raw_text="新特征",
                feature_type="外径",
                nominal=self._current_item.od,
                source="manual",
            )
        )
        compute_drawing_process(self._current_item, self._get_config())
        self._load_feature_table()
        self._redraw_overlays()
        self.data_changed.emit()

    def _delete_selected_feature(self) -> None:
        if not self._current_item:
            return
        row = self.feat_table.currentRow()
        if row < 0 or row >= len(self._current_item.features):
            return
        self._current_item.features.pop(row)
        compute_drawing_process(self._current_item, self._get_config())
        self._load_feature_table()
        self._redraw_overlays()
        self.data_changed.emit()

    def _export_single_process(self) -> None:
        if not self._current_item:
            return
        default_name = f"{self._current_item.drawing_no or 'drawing'}_工艺标注.jpg"
        path, _ = QFileDialog.getSaveFileName(self, "导出工艺标注图", default_name, "JPEG 图片 (*.jpg);;PDF 文档 (*.pdf)")
        if not path:
            return
        fmt = "pdf" if path.lower().endswith(".pdf") else "jpg"
        export_process_drawing(self._current_item, self._get_config(), path, fmt=fmt)
        QMessageBox.information(self, "导出成功", f"已导出工艺标注图至：\n{path}")

    def _export_single_bubble(self) -> None:
        if not self._current_item:
            return
        default_name = f"{self._current_item.drawing_no or 'drawing'}_气泡图.pdf"
        path, _ = QFileDialog.getSaveFileName(self, "导出气泡图", default_name, "PDF 文档 (*.pdf);;JPEG 图片 (*.jpg)")
        if not path:
            return
        fmt = "jpg" if path.lower().endswith(".jpg") else "pdf"
        export_bubble_drawing(self._current_item, self._get_config(), path, fmt=fmt)
        QMessageBox.information(self, "导出成功", f"已导出气泡图至：\n{path}")

    def _export_single_report(self) -> None:
        if not self._current_item:
            return
        default_name = f"全尺寸检验报告_{self._current_item.drawing_no or 'drawing'}.xlsx"
        path, _ = QFileDialog.getSaveFileName(self, "导出全尺寸检验报告", default_name, "Excel 文件 (*.xlsx)")
        if not path:
            return
        export_inspection_report(self._current_item, self._get_config(), path)
        QMessageBox.information(self, "导出成功", f"已导出全尺寸检验报告至：\n{path}")
