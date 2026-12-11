"""可复用的高清图纸交互画布（缩放/拖动/旋转/加注释/拖拽标注）与并排对比视图。"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsLineItem,
    QGraphicsPixmapItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMenu,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from app.models import (
    AppConfig,
    CanvasNote,
    DrawingItem,
    DrawingNoteRequirement,
    FeatureAnnotation,
    RedactionMask,
    StampAnnotation,
)
from app.ocr_recognizer import load_drawing_image


class _BubbleItem(QGraphicsEllipseItem):
    def __init__(
        self,
        feat: FeatureAnnotation,
        img_w: int,
        img_h: int,
        radius: float,
        editable: bool,
        on_moved: Callable[[], None],
        off_x: float = 0.0,
        off_y: float = 0.0,
    ):
        super().__init__(-radius, -radius, radius * 2, radius * 2)
        self.feat = feat
        self.img_w = max(1, img_w)
        self.img_h = max(1, img_h)
        self.off_x = off_x
        self.off_y = off_y
        self.on_moved = on_moved
        self.setPos(self.off_x + feat.bubble_x * self.img_w, self.off_y + feat.bubble_y * self.img_h)
        self.setBrush(QBrush(QColor(255, 255, 255, 240)))
        self.setPen(QPen(QColor(215, 24, 24), max(2.0, radius * 0.14)))
        if editable:
            self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
            self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setZValue(20)
        txt = QGraphicsSimpleTextItem(str(feat.bubble_no), self)
        txt.setFont(QFont("Microsoft YaHei", max(10, int(radius * 0.85)), QFont.Weight.Bold))
        txt.setBrush(QBrush(QColor(215, 24, 24)))
        br = txt.boundingRect()
        txt.setPos(-br.width() / 2.0, -br.height() / 2.0)
        self.leader: Optional[QGraphicsLineItem] = None
        tip_lines = [f"气泡 #{feat.bubble_no}  [{feat.feature_type}]", f"原图标注：{feat.raw_text}"]
        if feat.std_annotation and feat.std_annotation != feat.raw_text:
            tip_lines.append(f"成品/标准标注：{feat.std_annotation}")
        if feat.process_text or feat.grind_text:
            tip_lines.append(f"车铣/磨削工艺：{' / '.join(x for x in (feat.process_text, feat.grind_text) if x)}")
        if feat.transform_note or feat.rule_basis:
            tip_lines.append(f"处理过程：{feat.transform_note or feat.rule_basis}")
        self.setToolTip("\n".join(tip_lines))

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged and self.leader is not None:
            pos = self.pos()
            self.leader.setLine(
                self.off_x + self.feat.anchor_x * self.img_w,
                self.off_y + self.feat.anchor_y * self.img_h,
                pos.x(),
                pos.y(),
            )
        return super().itemChange(change, value)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        pos = self.pos()
        self.feat.bubble_x = min(1.06, max(-0.06, (pos.x() - self.off_x) / self.img_w))
        self.feat.bubble_y = min(1.05, max(-0.05, (pos.y() - self.off_y) / self.img_h))
        self.on_moved()


class _ProcessTextItem(QGraphicsRectItem):
    def __init__(self, feat: FeatureAnnotation, img_w: int, img_h: int, font_px: int, editable: bool, on_moved: Callable[[], None]):
        super().__init__()
        self.feat = feat
        self.img_w = max(1, img_w)
        self.img_h = max(1, img_h)
        self.on_moved = on_moved
        lines = [x for x in (feat.process_text, feat.grind_text, f"[内控:{feat.shrunk_tol_text}]" if feat.shrunk_tol_text else "") if x]
        txt = QGraphicsSimpleTextItem("\n".join(lines), self)
        txt.setFont(QFont("Microsoft YaHei", max(10, font_px), QFont.Weight.Bold))
        txt.setBrush(QBrush(QColor(210, 20, 20)))
        br = txt.boundingRect()
        pad = 4.0
        self.setRect(-br.width() / 2.0 - pad, -br.height() / 2.0 - pad, br.width() + pad * 2, br.height() + pad * 2)
        txt.setPos(-br.width() / 2.0, -br.height() / 2.0)
        self.setPos(feat.process_x * self.img_w, feat.process_y * self.img_h)
        self.setBrush(QBrush(QColor(255, 250, 250, 230)))
        self.setPen(QPen(QColor(240, 140, 140, 180), 1.0))
        if editable:
            self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
            self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setZValue(15)
        self.leader: Optional[QGraphicsLineItem] = None

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged and self.leader is not None:
            pos = self.pos()
            self.leader.setLine(self.feat.anchor_x * self.img_w, self.feat.anchor_y * self.img_h, pos.x(), pos.y())
        return super().itemChange(change, value)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        pos = self.pos()
        self.feat.process_x = min(0.99, max(0.01, pos.x() / self.img_w))
        self.feat.process_y = min(0.99, max(0.01, pos.y() / self.img_h))
        self.on_moved()


class _StampItem(QGraphicsRectItem):
    def __init__(self, stamp: StampAnnotation, img_w: int, img_h: int, font_px: int, editable: bool, on_moved: Callable[[], None]):
        super().__init__()
        self.stamp = stamp
        self.img_w = max(1, img_w)
        self.img_h = max(1, img_h)
        self.on_moved = on_moved
        txt = QGraphicsSimpleTextItem(stamp.text, self)
        txt.setFont(QFont("Microsoft YaHei", max(12, font_px), QFont.Weight.Bold))
        txt.setBrush(QBrush(QColor(210, 20, 20)))
        br = txt.boundingRect()
        px, py = (10.0, 5.0) if stamp.framed else (4.0, 2.0)
        self.setRect(-br.width() / 2.0 - px, -br.height() / 2.0 - py, br.width() + px * 2, br.height() + py * 2)
        txt.setPos(-br.width() / 2.0, -br.height() / 2.0)
        self.setPos(stamp.x * self.img_w, stamp.y * self.img_h)
        self.setBrush(QBrush(QColor(255, 255, 255, 235)))
        self.setPen(QPen(QColor(210, 20, 20), 3.0) if stamp.framed else QPen(Qt.PenStyle.NoPen))
        if editable:
            self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setZValue(25)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        pos = self.pos()
        self.stamp.x = min(0.98, max(0.02, pos.x() / self.img_w))
        self.stamp.y = min(0.98, max(0.02, pos.y() / self.img_h))
        self.stamp.auto = False
        self.on_moved()


class _ReqItem(QGraphicsRectItem):
    def __init__(self, req: DrawingNoteRequirement, img_w: int, img_h: int, font_px: int, editable: bool, on_moved: Callable[[], None]):
        super().__init__()
        self.req = req
        self.img_w = max(1, img_w)
        self.img_h = max(1, img_h)
        self.on_moved = on_moved
        txt = QGraphicsSimpleTextItem(req.annotation_text, self)
        txt.setFont(QFont("Microsoft YaHei", max(10, font_px), QFont.Weight.Bold))
        color = QColor(210, 20, 20) if req.category in ("打字标记", "未注倒角", "抛光光带") else QColor(25, 85, 190)
        txt.setBrush(QBrush(color))
        br = txt.boundingRect()
        self.setRect(-br.width() / 2.0 - 6, -br.height() / 2.0 - 3, br.width() + 12, br.height() + 6)
        txt.setPos(-br.width() / 2.0, -br.height() / 2.0)
        self.setPos(req.x * self.img_w, req.y * self.img_h)
        self.setBrush(QBrush(QColor(255, 252, 245, 235)))
        self.setPen(QPen(color, 1.4 if req.framed else 0.8))
        if editable:
            self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setZValue(22)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        pos = self.pos()
        self.req.x = min(0.98, max(0.02, pos.x() / self.img_w))
        self.req.y = min(0.98, max(0.02, pos.y() / self.img_h))
        self.on_moved()


class _MaskItem(QGraphicsRectItem):
    def __init__(self, mask: RedactionMask, img_w: int, img_h: int, editable: bool, on_moved: Callable[[], None], on_delete: Callable[[RedactionMask], None]):
        super().__init__(0, 0, mask.w * max(1, img_w), mask.h * max(1, img_h))
        self.mask = mask
        self.img_w = max(1, img_w)
        self.img_h = max(1, img_h)
        self.on_moved = on_moved
        self.on_delete = on_delete
        self.setPos(mask.x * self.img_w, mask.y * self.img_h)
        self.setBrush(QBrush(QColor(255, 255, 255, 245)))
        self.setPen(QPen(QColor(148, 163, 184), 1.5, Qt.PenStyle.DashLine))
        lbl = QGraphicsSimpleTextItem("已脱敏 / 删除客户信息", self)
        lbl.setFont(QFont("Microsoft YaHei", max(8, int(mask.h * self.img_h * 0.28))))
        lbl.setBrush(QBrush(QColor(100, 116, 139, 180)))
        br = lbl.boundingRect()
        if br.width() < mask.w * self.img_w * 0.95:
            lbl.setPos((mask.w * self.img_w - br.width()) * 0.5, (mask.h * self.img_h - br.height()) * 0.5)
        else:
            lbl.setVisible(False)
        if editable:
            self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setZValue(8)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        pos = self.pos()
        self.mask.x = min(0.95, max(0.0, pos.x() / self.img_w))
        self.mask.y = min(0.95, max(0.0, pos.y() / self.img_h))
        self.on_moved()

    def contextMenuEvent(self, event):
        menu = QMenu()
        act_del = menu.addAction("删除此脱敏遮罩")
        if menu.exec(event.screenPos()) == act_del:
            self.on_delete(self.mask)


class _CanvasNoteItem(QGraphicsRectItem):
    """审核过程中添加到图上的人工注释（支持拖动、双击改字、右键删除）。"""

    def __init__(
        self,
        note: CanvasNote,
        img_w: int,
        img_h: int,
        font_px: int,
        on_moved: Callable[[], None],
        on_delete: Callable[[CanvasNote], None],
    ):
        super().__init__()
        self.note = note
        self.img_w = max(1, img_w)
        self.img_h = max(1, img_h)
        self.on_moved = on_moved
        self.on_delete = on_delete
        self._font_px = font_px
        self._txt = QGraphicsSimpleTextItem(note.text, self)
        self._txt.setFont(QFont("Microsoft YaHei", max(10, font_px), QFont.Weight.Bold))
        self._txt.setBrush(QBrush(QColor(note.color)))
        self._refresh_box()
        self.setPos(note.x * self.img_w, note.y * self.img_h)
        self.setBrush(QBrush(QColor(254, 249, 195, 235)))
        self.setPen(QPen(QColor(note.color), 1.5))
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setZValue(30)

    def _refresh_box(self) -> None:
        self._txt.setText(self.note.text)
        br = self._txt.boundingRect()
        self.setRect(-br.width() / 2.0 - 8, -br.height() / 2.0 - 4, br.width() + 16, br.height() + 8)
        self._txt.setPos(-br.width() / 2.0, -br.height() / 2.0)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        pos = self.pos()
        self.note.x = min(0.98, max(0.02, pos.x() / self.img_w))
        self.note.y = min(0.98, max(0.02, pos.y() / self.img_h))
        self.on_moved()

    def mouseDoubleClickEvent(self, event):
        new_txt, ok = QInputDialog.getText(None, "编辑注释", "注释内容：", text=self.note.text)
        if ok and new_txt.strip():
            self.note.text = new_txt.strip()
            self._refresh_box()
            self.on_moved()

    def contextMenuEvent(self, event):
        menu = QMenu()
        act_edit = menu.addAction("修改注释文字")
        act_del = menu.addAction("删除此注释")
        chosen = menu.exec(event.screenPos())
        if chosen == act_edit:
            self.mouseDoubleClickEvent(event)
        elif chosen == act_del:
            self.on_delete(self.note)


class _InteractiveView(QGraphicsView):
    point_clicked = Signal(float, float)
    view_changed = Signal()

    def __init__(self, scene: QGraphicsScene, parent=None):
        super().__init__(scene, parent)
        self.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.click_mode = ""  # "", "add_note", "add_bubble", "add_mask"
        self._syncing = False

    def set_click_mode(self, mode: str) -> None:
        self.click_mode = mode
        if mode:
            self.setDragMode(QGraphicsView.DragMode.NoDrag)
            self.viewport().setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
            self.viewport().setCursor(Qt.CursorShape.ArrowCursor)

    def wheelEvent(self, event):
        factor = 1.15 if event.angleDelta().y() > 0 else (1.0 / 1.15)
        self.scale(factor, factor)
        if not self._syncing:
            self.view_changed.emit()

    def mousePressEvent(self, event):
        if self.click_mode and event.button() == Qt.MouseButton.LeftButton:
            pt = self.mapToScene(event.pos())
            self.point_clicked.emit(pt.x(), pt.y())
            return
        super().mousePressEvent(event)

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        if not self._syncing:
            self.view_changed.emit()


class DrawingCanvasWidget(QWidget):
    """通用交互式图纸画布组件，支持 original / recognize / bubble / process_ref / drawing 模式。"""

    modified = Signal()
    bubble_added = Signal(float, float)  # norm_x, norm_y

    def __init__(self, mode: str = "drawing", stage_key: str = "drawing", editable: bool = True, parent=None):
        super().__init__(parent)
        self.mode = mode
        self.stage_key = stage_key
        self.editable = editable
        self._item: Optional[DrawingItem] = None
        self._config: Optional[AppConfig] = None
        self._img_w = 1
        self._img_h = 1
        self._off_x = 0.0
        self._off_y = 0.0
        self._rendered_synthesized = False
        self._init_ui()

    def _init_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        tb = QHBoxLayout()
        tb.setSpacing(4)
        btn_zi = QPushButton("放大(+)")
        btn_zi.setProperty("secondary", True)
        btn_zi.clicked.connect(lambda: self.zoom(1.2))
        btn_zo = QPushButton("缩小(-)")
        btn_zo.setProperty("secondary", True)
        btn_zo.clicked.connect(lambda: self.zoom(1.0 / 1.2))
        btn_fit = QPushButton("适应窗口")
        btn_fit.setProperty("secondary", True)
        btn_fit.clicked.connect(self.fit_view)
        btn_rl = QPushButton("左旋90°")
        btn_rl.setProperty("secondary", True)
        btn_rl.clicked.connect(lambda: self._rotate(-90))
        btn_rr = QPushButton("右旋90°")
        btn_rr.setProperty("secondary", True)
        btn_rr.clicked.connect(lambda: self._rotate(90))

        tb.addWidget(btn_zi)
        tb.addWidget(btn_zo)
        tb.addWidget(btn_fit)
        tb.addWidget(btn_rl)
        tb.addWidget(btn_rr)

        self.btn_note = QPushButton("+ 增加注释")
        self.btn_note.setCheckable(True)
        self.btn_note.setProperty("secondary", True)
        self.btn_note.toggled.connect(lambda c: self._toggle_click_mode("add_note" if c else ""))
        if self.mode != "original":
            tb.addWidget(self.btn_note)

        self.btn_add_bub = QPushButton("+ 点图加气泡")
        self.btn_add_bub.setCheckable(True)
        self.btn_add_bub.setProperty("secondary", True)
        self.btn_add_bub.toggled.connect(lambda c: self._toggle_click_mode("add_bubble" if c else ""))
        if self.mode == "bubble" and self.editable:
            tb.addWidget(self.btn_add_bub)

        self.chk_show_transform = QCheckBox("显示图外转换标注")
        self.chk_show_transform.setChecked(True)
        self.chk_show_transform.toggled.connect(lambda _c: self.redraw_overlays())
        if self.mode == "recognize":
            tb.addWidget(self.chk_show_transform)

        tb.addStretch(1)
        lay.addLayout(tb)

        self.scene = QGraphicsScene(self)
        self.scene.setBackgroundBrush(QBrush(QColor(255, 255, 255)))
        self.view = _InteractiveView(self.scene, self)
        self.view.point_clicked.connect(self._on_canvas_clicked)
        lay.addWidget(self.view, 1)

    def _toggle_click_mode(self, mode: str) -> None:
        if mode != "add_note" and self.btn_note.isChecked():
            self.btn_note.setChecked(False)
        if mode != "add_bubble" and self.btn_add_bub.isChecked():
            self.btn_add_bub.setChecked(False)
        self.view.set_click_mode(mode)

    def zoom(self, factor: float) -> None:
        self.view.scale(factor, factor)
        self.view.view_changed.emit()

    def fit_view(self) -> None:
        if self.scene.sceneRect().width() > 0:
            self.view.fitInView(self.scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def _rotate(self, delta: int) -> None:
        if not self._item:
            return
        self._item.rotation_deg = (self._item.rotation_deg + delta) % 360
        self.set_drawing(self._item, self._config, fit=True)
        self.modified.emit()

    def set_drawing(self, item: Optional[DrawingItem], config: Optional[AppConfig], fit: bool = True) -> None:
        self._item = item
        self._config = config
        self._rendered_synthesized = False
        self.scene.clear()
        if not item or not item.file_path or not Path(item.file_path).exists():
            self.scene.addText("请选择或加载图纸")
            return
        dpi = config.recognition.pdf_dpi if config else 220
        try:
            pil_img, _ = load_drawing_image(item.file_path, pdf_dpi=dpi, rotation_deg=item.rotation_deg)
            self._img_w, self._img_h = pil_img.size
            item.image_width, item.image_height = pil_img.size
            if self.mode == "recognize":
                self._off_x = float(int(self._img_w * 0.25))
                self._off_y = 0.0
                scene_w = self._img_w + self._off_x * 2.0
                scene_h = self._img_h + float(int(self._img_h * 0.14))
            elif self.mode in ("bubble", "process_ref"):
                self._off_x = float(int(self._img_w * 0.065))
                self._off_y = float(int(self._img_h * 0.055))
                scene_w = self._img_w + self._off_x * 2.0
                scene_h = self._img_h + self._off_y * 2.0
            else:
                self._off_x = 0.0
                self._off_y = 0.0
                scene_w = float(self._img_w)
                scene_h = float(self._img_h)
            raw_bytes = pil_img.tobytes("raw", "RGB")
            qimg = QImage(raw_bytes, self._img_w, self._img_h, self._img_w * 3, QImage.Format.Format_RGB888)
            bg = QGraphicsPixmapItem(QPixmap.fromImage(qimg.copy()))
            bg.setPos(self._off_x, self._off_y)
            bg.setZValue(0)
            self.scene.addItem(bg)
            self.scene.setSceneRect(0, 0, scene_w, scene_h)
        except Exception as exc:
            self.scene.addText(f"图纸加载失败: {exc}")
            return
        self.redraw_overlays()
        if fit:
            self.fit_view()

    def set_rendered_image(self, pil_img, item: Optional[DrawingItem], config: Optional[AppConfig], fit: bool = True) -> None:
        """第⑤步专用：直接显示自动重绘的标准加工图纸，仅保留可交互注释层（不重复叠红字）。"""
        self._item = item
        self._config = config
        self._rendered_synthesized = True
        self.scene.clear()
        if pil_img is None:
            self.scene.addText("暂无生成图纸")
            return
        rgb = pil_img.convert("RGB")
        self._img_w, self._img_h = rgb.size
        self._off_x = 0.0
        self._off_y = 0.0
        raw_bytes = rgb.tobytes("raw", "RGB")
        qimg = QImage(raw_bytes, self._img_w, self._img_h, self._img_w * 3, QImage.Format.Format_RGB888)
        bg = QGraphicsPixmapItem(QPixmap.fromImage(qimg.copy()))
        bg.setZValue(0)
        self.scene.addItem(bg)
        self.scene.setSceneRect(0, 0, self._img_w, self._img_h)
        self.redraw_overlays()
        if fit:
            self.fit_view()

    def redraw_overlays(self) -> None:
        for gi in list(self.scene.items()):
            if not isinstance(gi, QGraphicsPixmapItem):
                self.scene.removeItem(gi)
        item = self._item
        if not item or self.mode == "original":
            return

        base = max(self._img_w, self._img_h, 800)
        radius = max(14.0, base * 0.012)
        font_px = max(12, int(base * 0.013))
        stamp_px = max(16, int(base * 0.018))
        ox, oy = self._off_x, self._off_y

        show_trans = getattr(self, "chk_show_transform", None)
        show_tx = show_trans.isChecked() if show_trans else True

        if self.mode == "recognize":
            # 族表匹配空心轮廓框（零填充遮挡）
            if len(item.series_table_bbox) >= 4:
                tx0, ty0, tx1, ty1 = item.series_table_bbox[:4]
                tbl_box = QGraphicsRectItem(ox + tx0 * self._img_w, oy + ty0 * self._img_h, (tx1 - tx0) * self._img_w, (ty1 - ty0) * self._img_h)
                tbl_box.setPen(QPen(QColor(22, 163, 74, 210), 2.0, Qt.PenStyle.DashLine))
                tbl_box.setBrush(QBrush(Qt.BrushStyle.NoBrush))
                tbl_box.setZValue(9)
                self.scene.addItem(tbl_box)
                if len(item.series_table_bbox) >= 6 and item.series_table_bbox[5] > item.series_table_bbox[4]:
                    my0, my1 = item.series_table_bbox[4], item.series_table_bbox[5]
                    row_box = QGraphicsRectItem(ox + tx0 * self._img_w, oy + my0 * self._img_h, (tx1 - tx0) * self._img_w, (my1 - my0) * self._img_h)
                    row_box.setPen(QPen(QColor(21, 128, 61), 2.5))
                    row_box.setBrush(QBrush(Qt.BrushStyle.NoBrush))
                    row_box.setZValue(11)
                    self.scene.addItem(row_box)
                    tag_t = QGraphicsSimpleTextItem(f"族表匹配 {item.series_code} → {item.od:g}×{item.id_val:g}×{item.height:g}")
                    tag_t.setFont(QFont("Microsoft YaHei", max(10, int(font_px * 0.85)), QFont.Weight.Bold))
                    tag_t.setBrush(QBrush(QColor(21, 128, 61)))
                    tag_t.setPos(ox + self._img_w + 16, oy + max(10.0, my0 * self._img_h))
                    tag_t.setZValue(18)
                    self.scene.addItem(tag_t)

            # 第②步零遮挡识别标注：图内仅画极细空心蓝框，所有文字标签经引线排在图外左/右侧及底部空白区
            left_feats = []
            right_feats = []
            for idx, feat in enumerate(item.features, start=1):
                ax = ox + feat.anchor_x * self._img_w
                ay = oy + feat.anchor_y * self._img_h
                box = QGraphicsRectItem(ax - 18, ay - 10, 36, 20)
                box.setPen(QPen(QColor(37, 99, 235, 195), 1.6))
                box.setBrush(QBrush(Qt.BrushStyle.NoBrush))
                box.setZValue(10)
                self.scene.addItem(box)
                if feat.anchor_x < 0.50:
                    left_feats.append((idx, feat, ax, ay))
                else:
                    right_feats.append((idx, feat, ax, ay))

            if show_tx:
                lbl_font = QFont("Microsoft YaHei", max(9, int(font_px * 0.72)), QFont.Weight.Bold)
                min_gap = max(24.0, font_px * 1.9)
                for is_left, grp in ((True, left_feats), (False, right_feats)):
                    grp.sort(key=lambda t: t[3])
                    cur_y = 14.0
                    for idx, feat, ax, ay in grp:
                        ty = max(cur_y, ay)
                        ty = min(ty, float(self._img_h) - 16.0)
                        cur_y = ty + min_gap
                        parts = [f"#{idx}"]
                        if feat.std_annotation and feat.std_annotation != feat.raw_text:
                            parts.append(feat.std_annotation)
                        if feat.grind_text:
                            parts.append(feat.grind_text)
                        if feat.process_text:
                            parts.append(feat.process_text)
                        if len(parts) == 1:
                            parts.append(feat.raw_text[:22])
                        lbl_str = " ".join(parts)
                        t_item = QGraphicsSimpleTextItem(lbl_str)
                        t_item.setFont(lbl_font)
                        t_item.setBrush(QBrush(QColor(30, 58, 138)))
                        br = t_item.boundingRect()
                        if is_left:
                            edge_x = ox - 14.0
                            box_x = max(8.0, edge_x - br.width() - 10.0)
                            anchor_edge_x = ax - 18.0
                        else:
                            edge_x = ox + self._img_w + 14.0
                            box_x = edge_x
                            anchor_edge_x = ax + 18.0
                        bg_r = QGraphicsRectItem(box_x, ty - br.height() / 2.0 - 2, br.width() + 8, br.height() + 4)
                        bg_r.setBrush(QBrush(QColor(239, 246, 255, 240)))
                        bg_r.setPen(QPen(QColor(59, 130, 246, 185), 1.0))
                        bg_r.setZValue(14)
                        t_item.setPos(box_x + 4, ty - br.height() / 2.0)
                        t_item.setZValue(15)
                        l1 = QGraphicsLineItem(anchor_edge_x, ay, edge_x, ty)
                        l1.setPen(QPen(QColor(59, 130, 246, 135), 1.2, Qt.PenStyle.DashLine))
                        l1.setZValue(12)
                        self.scene.addItem(l1)
                        self.scene.addItem(bg_r)
                        self.scene.addItem(t_item)

                # 图外底部空白区列出提取到的技术要求（零遮挡原图）
                enabled_reqs = [r for r in item.requirements if r.enabled and r.annotation_text]
                if enabled_reqs:
                    by_start = self._img_h + 14.0
                    col_w = self._img_w * 0.48
                    for r_i, req in enumerate(enabled_reqs):
                        col = r_i % 2
                        row = r_i // 2
                        rx = ox + 12.0 + col * col_w
                        ry = by_start + row * max(26.0, font_px * 2.0)
                        rt = QGraphicsSimpleTextItem(f"· [{req.category}] {req.annotation_text}")
                        rt.setFont(lbl_font)
                        col_c = QColor(185, 28, 28) if req.category in ("打字标记", "未注倒角", "抛光光带") else QColor(25, 85, 190)
                        rt.setBrush(QBrush(col_c))
                        rt.setPos(rx, ry)
                        rt.setZValue(16)
                        self.scene.addItem(rt)

        elif self.mode in ("bubble", "process_ref"):
            can_move = (self.mode == "bubble" and self.editable)
            for idx, feat in enumerate(item.features, start=1):
                if not feat.show_bubble:
                    continue
                feat.bubble_no = idx
                ax = ox + feat.anchor_x * self._img_w
                ay = oy + feat.anchor_y * self._img_h
                bx = ox + feat.bubble_x * self._img_w
                by = oy + feat.bubble_y * self._img_h
                line = QGraphicsLineItem(ax, ay, bx, by)
                line.setPen(QPen(QColor(215, 24, 24, 210), max(1.8, base * 0.0012)))
                line.setZValue(12)
                self.scene.addItem(line)
                b_item = _BubbleItem(feat, self._img_w, self._img_h, radius, can_move, self._emit_mod, off_x=ox, off_y=oy)
                b_item.leader = line
                self.scene.addItem(b_item)

        elif self.mode == "drawing" and not self._rendered_synthesized:
            for feat in item.features:
                if not feat.show_process:
                    continue
                if not (feat.process_text or feat.grind_text):
                    continue
                ax, ay = feat.anchor_x * self._img_w, feat.anchor_y * self._img_h
                line = QGraphicsLineItem(ax, ay, feat.process_x * self._img_w, feat.process_y * self._img_h)
                line.setPen(QPen(QColor(220, 60, 60, 190), max(1.5, base * 0.001)))
                line.setZValue(10)
                self.scene.addItem(line)
                p_item = _ProcessTextItem(feat, self._img_w, self._img_h, font_px, self.editable, self._emit_mod)
                p_item.leader = line
                self.scene.addItem(p_item)

            for req in item.requirements:
                if req.enabled and req.annotation_text:
                    self.scene.addItem(_ReqItem(req, self._img_w, self._img_h, font_px, self.editable, self._emit_mod))

            for st in item.stamps:
                self.scene.addItem(_StampItem(st, self._img_w, self._img_h, stamp_px, self.editable, self._emit_mod))

        # 本环节及关联人工附加注释（synthesized 模式下注记已直接绘制于底图，仍可交互拖拽新增的 drawing 注释）
        if not (self.mode == "drawing" and self._rendered_synthesized):
            visible_stages = {self.stage_key}
            if self.mode == "drawing":
                visible_stages.add("process")
            for note in item.canvas_notes:
                if note.stage in visible_stages and note.text.strip():
                    self.scene.addItem(_CanvasNoteItem(note, self._img_w, self._img_h, font_px, self._emit_mod, self._delete_note))

    def _emit_mod(self) -> None:
        self.modified.emit()

    def _delete_mask(self, mask: RedactionMask) -> None:
        if self._item and mask in self._item.redactions:
            self._item.redactions.remove(mask)
            self.redraw_overlays()
            self.modified.emit()

    def _delete_note(self, note: CanvasNote) -> None:
        if self._item and note in self._item.canvas_notes:
            self._item.canvas_notes.remove(note)
            self.redraw_overlays()
            self.modified.emit()

    def _on_canvas_clicked(self, sx: float, sy: float) -> None:
        item = self._item
        if not item:
            return
        nx = min(1.04, max(-0.04, (sx - self._off_x) / max(1, self._img_w)))
        ny = min(1.04, max(-0.04, (sy - self._off_y) / max(1, self._img_h)))
        cm = self.view.click_mode
        if cm == "add_note":
            text, ok = QInputDialog.getText(self, "添加图纸注释", "请输入人工审核/工艺注释：")
            self.btn_note.setChecked(False)
            if ok and text.strip():
                item.canvas_notes.append(
                    CanvasNote(id=uuid.uuid4().hex[:8], stage=self.stage_key, text=text.strip(), x=nx, y=ny)
                )
                self.redraw_overlays()
                self.modified.emit()
        elif cm == "add_bubble":
            self.btn_add_bub.setChecked(False)
            self.bubble_added.emit(nx, ny)


class DualCompareCanvasWidget(QWidget):
    """第③步专用的「原始图纸 vs 气泡标注图」并排对比画布（支持同步缩放与拖动）。"""

    modified = Signal()
    bubble_added = Signal(float, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._syncing = False
        self._init_ui()

    def _init_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        top = QHBoxLayout()
        self.chk_sync = QCheckBox("同步双图缩放与拖动")
        self.chk_sync.setChecked(True)
        top.addWidget(QLabel("左：原始图纸（对照参考）  |  右：气泡标注图（可拖拽微调/增删气泡/加注释）"))
        top.addStretch(1)
        top.addWidget(self.chk_sync)
        lay.addLayout(top)

        split = QSplitter(Qt.Orientation.Horizontal)
        self.left_canvas = DrawingCanvasWidget(mode="original", stage_key="original", editable=False)
        self.right_canvas = DrawingCanvasWidget(mode="bubble", stage_key="bubble", editable=True)
        self.right_canvas.modified.connect(self.modified.emit)
        self.right_canvas.bubble_added.connect(self.bubble_added.emit)

        self.left_canvas.view.view_changed.connect(lambda: self._sync_views(self.left_canvas.view, self.right_canvas.view))
        self.right_canvas.view.view_changed.connect(lambda: self._sync_views(self.right_canvas.view, self.left_canvas.view))

        split.addWidget(self.left_canvas)
        split.addWidget(self.right_canvas)
        split.setSizes([500, 500])
        lay.addWidget(split, 1)

    def _sync_views(self, src: _InteractiveView, dst: _InteractiveView) -> None:
        if self._syncing or not self.chk_sync.isChecked():
            return
        self._syncing = True
        dst._syncing = True
        try:
            dst.setTransform(src.transform())
            dst.horizontalScrollBar().setValue(src.horizontalScrollBar().value())
            dst.verticalScrollBar().setValue(src.verticalScrollBar().value())
        finally:
            dst._syncing = False
            self._syncing = False

    def set_drawing(self, item: Optional[DrawingItem], config: Optional[AppConfig]) -> None:
        self.left_canvas.set_drawing(item, config, fit=True)
        self.right_canvas.set_drawing(item, config, fit=True)

    def redraw_overlays(self) -> None:
        self.right_canvas.redraw_overlays()
