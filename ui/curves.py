"""曲线窗口：选资源 + 选时间段，画折线图（自绘，无第三方绘图库）。"""
from datetime import datetime
from typing import List, Tuple

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QComboBox, QDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from collector import history
from collector.state import LABELS

W, H = 720, 380
PAD_L, PAD_R, PAD_T, PAD_B = 64, 16, 30, 34


class Chart(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setMinimumSize(W, H)
        self.data: List[Tuple[datetime, int]] = []
        self.title = ""

    def set_data(self, data: List[Tuple[datetime, int]], title: str) -> None:
        # 三步清洗，都是为了不被 OCR 抖动带偏：
        # 1) 首尾 2% 分位以外的整行丢掉（10 倍尖刺会把图压扁）
        # 2) 3 点中值滤波（单帧跳变直接抹平）
        # 3) 中值后仍然与前后差 3 倍以上的孤立点丢掉
        clean = list(data)
        if len(clean) >= 20:
            vals = sorted(v for _, v in clean)
            lo = vals[max(0, int(len(vals) * 0.02))]
            hi = vals[min(len(vals) - 1, int(len(vals) * 0.98) - 1)]
            if lo < hi:
                clean = [(t, v) for t, v in clean if lo <= v <= hi]

        if len(clean) >= 5:
            med = [clean[0]]
            for i in range(1, len(clean) - 1):
                a, b, c = clean[i - 1][1], clean[i][1], clean[i + 1][1]
                med.append((clean[i][0], sorted((a, b, c))[1]))
            med.append(clean[-1])

            def isolated(i: int) -> bool:
                v = med[i][1]
                neigh = [med[j][1] for j in (i - 1, i + 1) if 0 <= j < len(med)]
                base = sum(neigh) / len(neigh) if neigh else 0
                if base <= 0:
                    return False
                r = v / base
                return r > 1.6 or r < 0.6

            clean = [med[i] for i in range(len(med)) if not isolated(i)]

        self.data = clean
        self.title = title
        self.update()

    def paintEvent(self, _ev) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.fillRect(self.rect(), QColor(24, 28, 38))
        w, h = self.width(), self.height()
        plot = QRect(PAD_L, PAD_T, max(10, w - PAD_L - PAD_R), max(10, h - PAD_T - PAD_B))
        p.setPen(QPen(QColor(255, 255, 255, 30), 1))
        p.drawRect(plot)

        f = QFont()
        f.setPointSizeF(8.5)
        p.setFont(f)
        p.setPen(QColor(150, 160, 175))
        p.drawText(QRect(PAD_L, 6, w - PAD_L - PAD_R, 16), Qt.AlignLeft | Qt.AlignVCenter, self.title)

        if not self.data:
            p.setPen(QColor(150, 160, 175))
            p.drawText(plot, Qt.AlignCenter, "暂无数据（先让它采集一会儿）")
            return

        vs = [v for _, v in self.data]
        t0, t1 = self.data[0][0].timestamp(), self.data[-1][0].timestamp()
        if t1 <= t0:
            t1 = t0 + 60
        vmin, vmax = min(vs), max(vs)
        if vmax == vmin:
            vmax = vmin + 1
        span = vmax - vmin
        vmin -= span * 0.08
        vmax += span * 0.08

        def xy(t: float, v: float) -> QPoint:
            x = plot.left() + (t - t0) / (t1 - t0) * plot.width()
            y = plot.bottom() - (v - vmin) / (vmax - vmin) * plot.height()
            return QPoint(int(x), int(y))

        # 网格 + 纵轴刻度
        p.setPen(QPen(QColor(255, 255, 255, 20), 1))
        for i in range(5):
            v = vmin + (vmax - vmin) * i / 4
            pt = xy(t0, v)
            p.drawLine(plot.left(), pt.y(), plot.right(), pt.y())
            p.setPen(QColor(150, 160, 175))
            p.drawText(QRect(4, pt.y() - 8, PAD_L - 8, 16), Qt.AlignRight | Qt.AlignVCenter, f"{int(v):,}")
            p.setPen(QPen(QColor(255, 255, 255, 20), 1))

        # 折线
        path = QPainterPath()
        for i, (t, v) in enumerate(self.data):
            pt = xy(t.timestamp(), v)
            if i == 0:
                path.moveTo(pt)
            else:
                path.lineTo(pt)
        p.setPen(QPen(QColor(120, 190, 255), 1.8))
        p.drawPath(path)

        # 横轴首末时间
        p.setPen(QColor(150, 160, 175))
        p.drawText(QRect(plot.left(), plot.bottom() + 6, 120, 14), Qt.AlignLeft,
                   self.data[0][0].strftime("%m-%d %H:%M"))
        p.drawText(QRect(plot.right() - 120, plot.bottom() + 6, 120, 14), Qt.AlignRight,
                   self.data[-1][0].strftime("%m-%d %H:%M"))
        p.drawText(QRect(plot.left(), plot.bottom() + 6, plot.width(), 14), Qt.AlignCenter,
                   f"最低 {min(vs):,} · 最高 {max(vs):,}")


class CurvesWindow(QDialog):
    def __init__(self, cfg: dict, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("资源曲线")
        self.resize(W, H + 60)
        self.cfg = cfg

        self.combo_key = QComboBox()
        for k, label in LABELS.items():
            self.combo_key.addItem(label, k)
        self.combo_range = QComboBox()
        for label, hours in (("最近 1 小时", 1), ("最近 6 小时", 6), ("最近 24 小时", 24),
                             ("最近 3 天", 72), ("最近 7 天", 168)):
            self.combo_range.addItem(label, hours)
        self.combo_range.setCurrentIndex(2)

        top = QHBoxLayout()
        top.addWidget(QLabel("资源"))
        top.addWidget(self.combo_key)
        top.addSpacing(12)
        top.addWidget(QLabel("时间段"))
        top.addWidget(self.combo_range)
        top.addStretch(1)
        self.info = QLabel("")
        top.addWidget(self.info)

        self.chart = Chart()
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.chart, 1)

        self.combo_key.currentIndexChanged.connect(self.reload)
        self.combo_range.currentIndexChanged.connect(self.reload)
        self.reload()

    def reload(self) -> None:
        key = self.combo_key.currentData()
        hours = self.combo_range.currentData()
        data = history.load(key, hours=hours)
        self.chart.set_data(data, f"{self.combo_key.currentText()} · {self.combo_range.currentText()}")
        self.info.setText(f"{len(data)} 个点" + (f"，最新 {data[-1][1]:,}" if data else ""))
