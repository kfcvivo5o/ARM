"""资源气泡：白底圆角 + 自适应小尾巴（指向人物），2 列（图标 / 数值），内容自适应大小。"""
from typing import List, Optional

from PySide6.QtCore import Signal, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QWidget

THEME = "light"
BG = QColor(252, 253, 255, 250)
BORDER = QColor(120, 130, 150, 90)
FG = QColor(32, 38, 48)
FG_DIM = QColor(140, 146, 160)
FG_WARN = QColor(214, 58, 48)
GOLD = QColor(198, 146, 24)        # 持有量：深金色，浅色/深色主题都看得清


def set_theme(mode: str) -> None:
    """浅色：白底深字；深色：黑底白字。"""
    global THEME, BG, BORDER, FG, FG_DIM, FG_WARN
    THEME = mode if mode in ("light", "dark") else "light"
    if THEME == "dark":
        BG = QColor(18, 20, 26, 245)
        BORDER = QColor(255, 255, 255, 50)
        FG = QColor(240, 244, 250)
        FG_DIM = QColor(140, 148, 162)
        FG_WARN = QColor(255, 108, 98)
    else:
        BG = QColor(252, 253, 255, 250)
        BORDER = QColor(120, 130, 150, 90)
        FG = QColor(32, 38, 48)
        FG_DIM = QColor(140, 146, 160)
        FG_WARN = QColor(214, 58, 48)
RADIUS = 12
PAD = 12
ROW_GAP = 7
ICON = 22
BGAP = 10
TAIL_W = 20
TAIL_H = 11
AUTO_HIDE_S = 0          # 0 = 关闭"鼠标离开自动收起"；>0 时按秒数收起


def bubble_layout(av: QRect, pet: QRect, content: QSize):
    """在显示器工作区内避开桌宠。坐标均为 Qt 逻辑像素，右、下边界不含在内。"""
    left, top = av.left() + 4, av.top() + 4
    right, bottom = av.right() - 3, av.bottom() - 3
    gap = 4
    # 每个方向可用的矩形。上下都放不下再试侧边，极小工作区按可用空间缩放。
    spaces = (
        ("above", left, top, right, pet.top() - gap),
        ("below", left, pet.bottom() + 1 + gap, right, bottom),
        ("right", pet.right() + 1 + gap, top, right, bottom),
        ("left", left, top, pet.left() - gap, bottom),
    )
    best = None
    for side, x0, y0, x1, y1 in spaces:
        lateral = side in ("left", "right")
        w = content.width() + (TAIL_H if lateral else 0)
        h = content.height() + (0 if lateral else TAIL_H)
        scale = min(1.0, (x1 - x0) / w, (y1 - y0) / h)
        if scale <= 0 or (best and scale <= best[2]):
            continue
        w, h = max(1, int(w * scale)), max(1, int(h * scale))
        x = min(max(x0, pet.center().x() - w // 2), x1 - w) if not lateral else (x1 - w if side == "left" else x0)
        y = min(max(y0, pet.center().y() - h // 2), y1 - h) if lateral else (y1 - h if side == "above" else y0)
        best = (QRect(x, y, w, h), side, scale)
        if scale == 1:
            break
    return best


class Bubble(QWidget):
    """点人物后弹出；再点一下收起。"""

    update_clicked = Signal()
    notice = ""

    def set_notice(self,label):
        if self.notice!=label:
            self.notice=label
            self.set_data(self.rows,self.footer)

    def mouseReleaseEvent(self,event):
        if self.notice and event.button()==Qt.LeftButton:
            x,y=event.position().x()/self._scale,event.position().y()/self._scale
            x-=TAIL_H if self._side=="right" else 0
            y-=TAIL_H if self._side=="below" else 0
            w,h=self._content.width(),self._content.height()
            if 6<=x<w-6 and h-34<=y<h-5:
                self.update_clicked.emit()
                return
        super().mouseReleaseEvent(event)

    def __init__(self) -> None:
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.rows: List[dict] = []
        self.footer = ""
        self._anchor: Optional[QRect] = None
        self._side = "above"
        self._tail = 40
        self._scale = 1.0
        self._content = self._calc()
        self._out = 0
        self._timer = QTimer(self)
        self._timer.setInterval(300)
        self._timer.timeout.connect(self._on_tick)

    # ---------------- 数据 ----------------
    def set_data(self, rows: List[dict], footer: str) -> None:
        self.rows = rows
        self.footer = footer
        self._content = self._calc()
        if self.isVisible():
            self._place()
            self.update()

    # ---------------- 尺寸 ----------------
    def _row_h(self) -> int:
        return max(ICON, 20)

    def _calc(self) -> QSize:
        f = QFont()
        f.setPointSizeF(9.5)
        fm = QFontMetrics(f)
        def row_width(r: dict) -> int:
            if r.get("segments"):
                return sum(fm.horizontalAdvance(t) for t, _ in r["segments"])
            return fm.horizontalAdvance(r.get("text", ""))

        val_w = max([row_width(r) for r in self.rows] or [40])
        val_w = max(val_w, 56)
        fsmall = QFont(f)
        fsmall.setPointSizeF(8.0)
        if isinstance(self.footer, tuple):
            foot_w = max(QFontMetrics(fsmall).horizontalAdvance(self.footer[0]),
                         QFontMetrics(fsmall).horizontalAdvance(self.footer[1].replace("|", "")) + 24)
            extra_h = 16
        else:
            foot_w = QFontMetrics(fsmall).horizontalAdvance(self.footer) if self.footer else 0
            extra_h = 0
        hints = [r["hint"] for r in self.rows if r.get("hint")]
        small_metrics = QFontMetrics(fsmall)
        hint_w = max((small_metrics.horizontalAdvance(hint) for hint in hints), default=0)
        extra_h += len(hints) * (small_metrics.height() + 2)
        w = max(PAD * 2 + ICON + BGAP + val_w, PAD * 2 + max(foot_w, hint_w + 2))
        h = PAD * 2 + len(self.rows) * self._row_h() + extra_h
        if len(self.rows) > 1:
            h += (len(self.rows) - 1) * ROW_GAP
        if self.footer:
            h += 6 + 14
        if self.notice:
            w=max(w,2*PAD+small_metrics.horizontalAdvance(self.notice)+21)
            h+=32
        return QSize(max(w, 120), h)

    def _place(self) -> None:
        pet = self._anchor if self._anchor is not None else QRect(QCursor.pos(), QSize(1, 1))
        scr = QGuiApplication.screenAt(pet.center()) or QGuiApplication.primaryScreen()
        result = bubble_layout(scr.availableGeometry(), pet, self._content)
        if result is None:  # 桌宠占满整个工作区时，仍保留点击入口
            self.setGeometry(pet.x(), pet.y(), 0, 0)
            return
        rect, self._side, self._scale = result
        lateral = self._side in ("left", "right")
        delta = pet.center() - rect.topLeft()
        pos = (delta.y() if lateral else delta.x()) / self._scale
        limit = self._content.height() if lateral else self._content.width()
        margin = min(limit // 2, RADIUS + TAIL_W // 2 + 2)
        self._tail = max(margin, min(int(pos), limit - margin))
        self.setGeometry(rect)

    def paintEvent(self, _ev) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.scale(self._scale, self._scale)
        w, h = self._content.width(), self._content.height()
        # 以气泡正文为原点，向人物一侧画尾巴。
        p.translate(TAIL_H if self._side == "right" else 0, TAIL_H if self._side == "below" else 0)
        body = QPainterPath()
        body.addRoundedRect(0.5, 0.5, w - 1, h - 1, RADIUS, RADIUS)
        tail = QPainterPath()
        mid, half = self._tail, TAIL_W // 2
        if self._side in ("above", "below"):
            base, tip = (h - 1, h + TAIL_H - 1) if self._side == "above" else (1, -TAIL_H)
            tail.moveTo(mid - half, base)
            tail.lineTo(mid + half, base)
            tail.lineTo(mid, tip)
        else:
            base, tip = (w - 1, w + TAIL_H - 1) if self._side == "left" else (1, -TAIL_H)
            tail.moveTo(base, mid - half)
            tail.lineTo(base, mid + half)
            tail.lineTo(tip, mid)
        tail.closeSubpath()
        path = body.united(tail)

        p.setPen(BORDER)
        p.setBrush(BG)
        p.drawPath(path)

        f = QFont()
        f.setPointSizeF(9.5)
        p.setFont(f)
        y = PAD
        rh = self._row_h()
        for r in self.rows:
            icon: Optional[QPixmap] = r.get("icon")
            if icon is not None and not icon.isNull():
                scaled = icon.scaled(ICON, ICON, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                p.drawPixmap(PAD, y + (rh - scaled.height()) // 2, scaled)
            segments = r.get("segments")
            if segments:
                # 多段文字：总量用正文色，持有量用金色，中间用 / 隔开
                fm = p.fontMetrics()
                widths = [fm.horizontalAdvance(t) for t, _ in segments]
                total = sum(widths)
                x = w - PAD - total
                for (txt, kind), tw in zip(segments, widths):
                    p.setPen(GOLD if kind == "gold" else (FG_WARN if r.get("warn") else FG))
                    p.drawText(QRect(x, y, tw + 2, rh), Qt.AlignVCenter | Qt.AlignLeft, txt)
                    x += tw
            else:
                p.setPen(FG_WARN if r.get("warn") else FG)
                p.drawText(QRect(PAD, y, w - PAD * 2, rh),
                           Qt.AlignVCenter | Qt.AlignRight, r["text"])
            y += rh
            if r.get("hint"):
                small = QFont(f)
                small.setPointSizeF(8.0)
                p.setFont(small)
                p.setPen(QColor(170, 191, 212) if THEME == "dark" else QColor(78, 97, 122))
                line_h = QFontMetrics(small).height() + 2
                p.drawText(QRect(PAD, y, w - PAD*2, line_h),
                           Qt.AlignVCenter | Qt.AlignRight, r["hint"])
                p.setFont(f)
                y += line_h
            y += ROW_GAP

        if self.footer:
            f2 = QFont(f)
            f2.setPointSizeF(8.0)
            p.setFont(f2)
            p.setPen(FG_DIM)
            if isinstance(self.footer, tuple):
                line1, rest = self.footer
                p.drawText(QRect(PAD, y + 2, w - PAD * 2, 14), Qt.AlignVCenter | Qt.AlignLeft, line1)
                y += 16
                left, _, right = rest.partition("|")
                p.drawText(QRect(PAD, y + 2, w - PAD * 2, 14), Qt.AlignVCenter | Qt.AlignLeft, left)
                p.drawText(QRect(PAD, y + 2, w - PAD * 2, 14), Qt.AlignVCenter | Qt.AlignRight, right)
            else:
                p.drawText(QRect(PAD, y + 2, w - PAD * 2, 14), Qt.AlignVCenter | Qt.AlignLeft, self.footer)
        if self.notice:
            dark=THEME=="dark"
            p.setBrush(QColor("#203556" if dark else "#e7f0ff"))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(QRect(6,h-31,w-12,25),7,7)
            p.setPen(QColor("#95c2ff" if dark else "#1559c3"))
            f.setPointSizeF(8.0)
            p.setFont(f)
            p.drawText(QRect(PAD,h-31,w-2*PAD-8,25),Qt.AlignVCenter|Qt.AlignLeft,self.notice)
            from PySide6.QtGui import QPen
            p.setPen(QPen(p.pen().color(),1.4))
            p.drawLine(w-17,h-22,w-14,h-19)
            p.drawLine(w-14,h-19,w-17,h-16)
        p.end()

    # ---------------- 显示 ----------------
    def popup(self, anchor: Optional[QRect] = None) -> None:
        self._anchor = anchor
        self._content = self._calc()
        self._place()
        self.show()
        self.raise_()
        self._out = 0
        if AUTO_HIDE_S > 0:
            self._timer.start()

    def follow(self, anchor: Optional[QRect]) -> None:
        """锚点变了（人物被拖动）时，气泡跟着走。"""
        if not self.isVisible():
            return
        self._anchor = anchor
        self._place()
        self.update()

    def toggle(self, anchor: Optional[QRect] = None) -> bool:
        """返回切换后是否可见。anchor 为人物窗口的全局矩形，None 时用鼠标位置。"""
        if self.isVisible():
            self.hide()
            self._timer.stop()
            return False
        self.popup(anchor)
        return True

    def _on_tick(self) -> None:
        inside = self.geometry().contains(QCursor.pos())
        if inside:
            self._out = 0
            return
        self._out += 1
        if self._out >= max(1, int(AUTO_HIDE_S / 0.3)):
            self.hide()
            self._timer.stop()
