"""桌面宠物窗：可拖动、置顶、静态两态图；支持"修改大小"编辑模式。"""
from pathlib import Path

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget

HANDLE = 10          # 顶点方块边长
CLOSE = 18           # 关闭按钮边长


class Pet(QWidget):
    update_available = False
    clicked = Signal()
    moved = Signal(int, int)          # 拖动结束
    dragging = Signal(int, int)       # 拖动过程中
    menu_requested = Signal(QPoint)
    resized = Signal(int)             # 编辑模式结束，参数是最终边长

    def __init__(self, normal: Path, active: Path, size: int = 128) -> None:
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setCursor(Qt.PointingHandCursor)
        self.set_images(normal,active)
        self._active_state = False
        self.size_px = size
        self.resize(size, size)
        self._press = None
        self._drag_off = None
        self._dragged = False
        self._edit = False
        self._corner = None
        self._start_size = 0
        self._start_geo = QRect()

    # ---------- 状态 ----------
    def set_images(self,normal,active):
        self._normal=QPixmap(str(normal))
        self._active=QPixmap(str(active))
        if self._normal.isNull():self._normal=QPixmap(str(Path(__file__).resolve().parents[1]/"assets/pet/pet_normal.png"))
        if self._active.isNull():self._active=QPixmap(str(Path(__file__).resolve().parents[1]/"assets/pet/pet_active.png"))
        self.update()

    def set_active(self, active: bool) -> None:
        if active != self._active_state:
            self._active_state = active
            self.update()

    def _pixmap(self) -> QPixmap:
        return self._active if self._active_state else self._normal

    # ---------- 编辑模式 ----------
    def enter_edit_mode(self) -> None:
        self._edit = True
        self.setCursor(Qt.SizeFDiagCursor)
        self.update()

    def exit_edit_mode(self, save: bool = True) -> None:
        self._edit = False
        self._corner = None
        self.setCursor(Qt.PointingHandCursor)
        self.update()
        if save:
            self.resized.emit(self.width())

    def _corner_rects(self) -> dict:
        w, h = self.width(), self.height()
        s = HANDLE
        return {
            "tl": QRect(0, 0, s, s),
            "tr": QRect(w - s, 0, s, s),
            "bl": QRect(0, h - s, s, s),
            "br": QRect(w - s, h - s, s, s),
        }

    def _close_rect(self) -> QRect:
        return QRect(self.width() - CLOSE - 2, 2, CLOSE, CLOSE)

    # ---------- 绘制 ----------
    def paintEvent(self, _ev) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        pm = self._pixmap()
        if not pm.isNull():
            ratio=self.devicePixelRatioF()
            scaled=pm.scaled(round(self.width()*ratio),round(self.height()*ratio),Qt.KeepAspectRatio,Qt.SmoothTransformation)
            scaled.setDevicePixelRatio(ratio)
            p.drawPixmap((self.width() - round(scaled.width()/ratio)) // 2,
                         (self.height() - round(scaled.height()/ratio)) // 2, scaled)
        if not self._edit:
            if self.update_available:
                from PySide6.QtCore import QPointF, QRectF
                d=max(15,min(24,round(self.width()*.232)))
                p.translate(self.width()-d-2,2)
                p.scale(d/18,d/18)
                p.setBrush(QColor('#2373ed'))
                p.setPen(QPen(QColor('#ffffff'),1.55))
                p.drawEllipse(QRectF(.8,.8,16.4,16.4))
                pen=QPen(QColor('#ffffff'),1.7)
                pen.setCapStyle(Qt.RoundCap)
                p.setPen(pen)
                for x,y in ((5.9,9.1),(12.1,9.1),(9,12.7)):
                    p.drawLine(QPointF(9,5.8),QPointF(x,y))
            p.end()
            return
        p.setPen(QPen(QColor(90, 170, 255), 1, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        p.drawRect(0, 0, self.width() - 1, self.height() - 1)
        p.setPen(QPen(QColor(90, 170, 255), 1))
        p.setBrush(QColor(255, 255, 255))
        for rect in self._corner_rects().values():
            p.drawRect(rect)
        r = self._close_rect()
        p.setBrush(QColor(240, 80, 80))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(r, 4, 4)
        p.setPen(QPen(QColor(255, 255, 255), 2))
        p.drawLine(r.left() + 5, r.top() + 5, r.right() - 5, r.bottom() - 5)
        p.drawLine(r.right() - 5, r.top() + 5, r.left() + 5, r.bottom() - 5)
        p.end()

    # ---------- 鼠标 ----------
    def mousePressEvent(self, ev) -> None:  # noqa: N802
        if ev.button() != Qt.LeftButton:
            return
        pos = ev.position().toPoint()
        if self._edit:
            if self._close_rect().contains(pos):
                self.exit_edit_mode(save=True)
                return
            for name, rect in self._corner_rects().items():
                if rect.contains(pos):
                    self._corner = name
                    self._press = ev.globalPosition().toPoint()
                    self._start_size = self.width()
                    self._start_geo = self.geometry()
                    return
            return

        self._press = ev.globalPosition().toPoint()
        self._drag_off = self._press - self.pos()
        self._dragged = False
        ev.accept()

    def mouseMoveEvent(self, ev) -> None:  # noqa: N802
        gp = ev.globalPosition().toPoint()
        if self._edit and self._corner is not None and self._press is not None:
            dx = gp.x() - self._press.x()
            dy = gp.y() - self._press.y()
            if abs(dx) >= abs(dy):
                delta = dx if self._corner in ("br", "tr") else -dx
            else:
                delta = dy if self._corner in ("br", "bl") else -dy
            size = max(64, min(512, self._start_size + delta))
            x, y = self._start_geo.x(), self._start_geo.y()
            if "l" in self._corner:
                x = self._start_geo.x() + self._start_geo.width() - size
            if "t" in self._corner:
                y = self._start_geo.y() + self._start_geo.height() - size
            self.setGeometry(x, y, size, size)
            self.size_px = size
            self.update()
            return

        if self._press is None:
            return
        if (gp - self._press).manhattanLength() > 4:
            self._dragged = True
        if self._drag_off is not None:
            self.move(gp - self._drag_off)
            self.dragging.emit(self.x(), self.y())
        ev.accept()

    def mouseReleaseEvent(self, ev) -> None:  # noqa: N802
        if ev.button() != Qt.LeftButton:
            return
        if self._edit:
            self._corner = None
            self._press = None
            return
        if not self._dragged:
            self.clicked.emit()
        else:
            self.moved.emit(self.x(), self.y())
        self._press = None
        self._drag_off = None
        ev.accept()

    def contextMenuEvent(self, ev) -> None:  # noqa: N802
        self.menu_requested.emit(ev.globalPos())
        ev.accept()
