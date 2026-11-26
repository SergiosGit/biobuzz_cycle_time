"""Image-space ROI editor; window scaling never changes stored coordinates."""
import cv2
from PySide6.QtCore import Qt, QRectF, QPointF, Signal
from PySide6.QtGui import QColor, QImage, QPen, QPixmap
from PySide6.QtWidgets import QGraphicsView, QGraphicsScene, QGraphicsRectItem


class Canvas(QGraphicsView):
    changed = Signal(object)

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.image = self.scene().addPixmap(QPixmap())
        self.boxes = {}
        self.rois = {}
        self.width_px = self.height_px = 0
        self.draw_side = None
        self.editable = True
        self.drag = None
        self.setMinimumSize(480, 270)
        self.setStyleSheet("background: #17202b; border: 1px solid #465464;")

    def set_frame(self, frame):
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w = rgb.shape[:2]
        changed = (w, h) != (self.width_px, self.height_px)
        self.width_px, self.height_px = w, h
        qimage = QImage(rgb.data, w, h, rgb.strides[0], QImage.Format.Format_RGB888).copy()
        self.image.setPixmap(QPixmap.fromImage(qimage))
        self.scene().setSceneRect(0, 0, w, h)
        if changed:
            self.fitInView(self.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
        self.render_boxes()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.width_px:
            self.fitInView(self.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def set_rois(self, rois):
        self.rois = {k: list(v) for k, v in rois.items()}
        self.render_boxes()

    def render_boxes(self):
        for side in ("left", "right"):
            if side not in self.rois:
                if side in self.boxes:
                    self.scene().removeItem(self.boxes.pop(side))
                continue
            if side not in self.boxes:
                box = QGraphicsRectItem()
                pen = QPen(QColor("#39e6ba" if side == "left" else "#ffc45e"), 2)
                pen.setCosmetic(True)
                box.setPen(pen)
                box.setZValue(1)
                self.scene().addItem(box)
                self.boxes[side] = box
            x, y, w, h = self.rois[side]
            self.boxes[side].setRect(x*self.width_px, y*self.height_px, w*self.width_px, h*self.height_px)

    def point(self, event):
        p = self.mapToScene(event.position().toPoint())
        return QPointF(max(0, min(self.width_px, p.x())), max(0, min(self.height_px, p.y())))

    def mousePressEvent(self, event):
        if not self.editable or not self.width_px or event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        p = self.point(event)
        if self.draw_side:
            self.drag = (self.draw_side, "draw", p, QRectF(p, p))
            return
        # Drag inside to move; drag near the bottom-right corner to resize.
        for side, box in self.boxes.items():
            rect = box.rect()
            tolerance = 12 / max(self.transform().m11(), 0.001)
            if abs(p.x()-rect.right()) < tolerance and abs(p.y()-rect.bottom()) < tolerance:
                self.drag = (side, "resize", p, QRectF(rect))
                return
            if rect.contains(p):
                self.drag = (side, "move", p, QRectF(rect))
                return

    def mouseMoveEvent(self, event):
        if not self.drag:
            return super().mouseMoveEvent(event)
        side, mode, start, original = self.drag
        p = self.point(event)
        if mode == "draw":
            rect = QRectF(start, p).normalized()
        elif mode == "resize":
            rect = QRectF(original.topLeft(), QPointF(max(original.left()+4, p.x()), max(original.top()+4, p.y())))
        else:
            rect = QRectF(original)
            rect.moveTo(max(0, min(self.width_px-rect.width(), original.x()+p.x()-start.x())),
                        max(0, min(self.height_px-rect.height(), original.y()+p.y()-start.y())))
        rect = rect.intersected(self.sceneRect())
        self.rois[side] = [rect.x()/self.width_px, rect.y()/self.height_px,
                           rect.width()/self.width_px, rect.height()/self.height_px]
        self.render_boxes()

    def mouseReleaseEvent(self, event):
        if self.drag:
            side = self.drag[0]
            self.drag = None
            self.draw_side = None
            roi = self.rois.get(side)
            if roi and (roi[2]*self.width_px < 4 or roi[3]*self.height_px < 4):
                self.rois.pop(side)
            self.render_boxes()
            self.changed.emit(self.rois.copy())
            return
        super().mouseReleaseEvent(event)
