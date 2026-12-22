"""大世界活动时间线窗口：把 ALAS 日志里的任务、黄币、行动力按时间对齐显示。

完全本地计算，不联网、不调用任何 API。
"""
import re
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QComboBox, QDialog, QHBoxLayout, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QTextEdit, QVBoxLayout,
)

from collector.labels import TASKS, campaign_code, history_label

# 黄币/行动力收益只看这几类任务
WATCH = {"OpsiHazard1Leveling", "OpsiMeowfficerFarming", "OpsiAshBeacon",
         "OpsiAbyssal", "OpsiStronghold", "OpsiObscure"}


def parse(log_dir: Path, since: datetime):
    """从 ALAS 日志里解析任务段和资源读数。"""
    logs = sorted(Path(log_dir).glob("*_alas.txt"), key=lambda p: p.stat().st_mtime)[-3:]
    lines = []
    for p in logs:
        lines += p.read_text(encoding="utf-8", errors="replace").splitlines()

    spans, yellow, ap, oil, coin = [], [], [], [], []
    stages = []          # (时间, 关卡名)  来自 Campaign run
    cur = None
    for ln in lines:
        m = re.match(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{1,6})", ln)
        if not m:
            continue
        t = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S.%f")
        if t < since:
            continue
        mm = re.search(r"Start task (.)([A-Za-z][A-Za-z0-9_]*)", ln)
        if mm:
            if cur:
                spans.append((cur[0], t, cur[1]))
            cur = (t, mm.group(2))
        mm2 = re.search(r"End task (.)([A-Za-z][A-Za-z0-9_]*)", ln)
        if mm2 and cur:
            spans.append((cur[0], t, cur[1]))
            cur = None
        mm = re.search(r"\[SHOP_YELLOW_COINS [\d.]+s\] (\d+)", ln)
        if mm:
            yellow.append((t, int(mm.group(1))))
        if "Campaign run:" in ln and (code := campaign_code(ln)):
            stages.append((t, code))
        mm = re.search(r"\[OCR_OIL [\d.]+s\] (\d+)", ln)
        if mm:
            oil.append((t, int(mm.group(1))))
        mm = re.search(r"\[OCR_COIN [\d.]+s\] (\d+)", ln)
        if mm:
            coin.append((t, int(mm.group(1))))
        mm = re.search(r"Action points: (\d+)\((\d+)\)", ln)
        if mm:
            ap.append((t, int(mm.group(1)), int(mm.group(2))))
    if cur:
        spans.append((cur[0], datetime.now(), cur[1]))
    return spans, yellow, ap, oil, coin, stages


def _near(seq, t):
    cand = [x for x in seq if x[0] <= t]
    return cand[-1] if cand else None


class TimelineDialog(QDialog):
    def __init__(self, log_dir: str, parent=None):
        super().__init__(parent)
        self.log_dir = log_dir
        self.setWindowTitle("大世界活动日志")
        self.resize(1080, 720)
        # 整体深色主题：表格、文本框、表头、下拉框都跟着走，避免浅色字落在白底上
        self.setStyleSheet("""
            QDialog { background: #23262E; }
            QLabel { color: #C8CDD8; }
            QTableWidget {
                background: #1B1E26;
                alternate-background-color: #23262E;
                color: #E8ECF4;
                gridline-color: #333844;
                selection-background-color: #2F5D8A;
                selection-color: #FFFFFF;
                border: 1px solid #333844;
            }
            QTableWidget::item { padding: 2px 6px; }
            QHeaderView::section {
                background: #2C3038;
                color: #A8B0C0;
                border: none;
                border-right: 1px solid #333844;
                border-bottom: 1px solid #333844;
                padding: 5px 6px;
            }
            QTextEdit {
                background: #1B1E26;
                color: #D8DEE9;
                border: 1px solid #333844;
            }
            QComboBox {
                background: #2C3038;
                color: #E8ECF4;
                border: 1px solid #3A3F4B;
                border-radius: 4px;
                padding: 3px 8px;
            }
            QComboBox QAbstractItemView {
                background: #2C3038;
                color: #E8ECF4;
                selection-background-color: #2F5D8A;
            }
            QPushButton {
                background: #2C3038;
                color: #E8ECF4;
                border: 1px solid #3A3F4B;
                border-radius: 4px;
                padding: 4px 14px;
            }
            QPushButton:hover { background: #363B45; }
        """)

        mono = QFont("Consolas", 10)

        # 顶部：时间范围
        bar = QHBoxLayout()
        bar.addWidget(QLabel("时间范围："))
        self.range_box = QComboBox()
        self.range_box.addItems(["最近 8 小时", "最近 12 小时", "最近 24 小时", "最近 3 天"])
        self.range_box.setCurrentIndex(1)
        self.range_box.currentIndexChanged.connect(self.reload)
        bar.addWidget(self.range_box)
        bar.addStretch(1)
        btn = QPushButton("刷新")
        btn.clicked.connect(self.reload)
        bar.addWidget(btn)

        # 表格
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            ["开始", "结束", "时长", "任务", "石油", "物资", "黄币", "行动力(总)"])
        self.table.setFont(mono)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        for i, w in enumerate([78, 60, 52, 92, 118, 122, 128, 118]):
            self.table.setColumnWidth(i, w)

        # 汇总
        self.summary = QTextEdit()
        self.summary.setReadOnly(True)
        self.summary.setFont(mono)
        self.summary.setMaximumHeight(150)

        layout = QVBoxLayout(self)
        layout.addLayout(bar)
        layout.addWidget(self.table, 1)
        layout.addWidget(QLabel("汇总"))
        layout.addWidget(self.summary, 0)

        self.reload()

    def reload(self):
        hours = [8, 12, 24, 72][self.range_box.currentIndex()]
        since = datetime.now().replace(microsecond=0)
        from datetime import timedelta
        since = since - timedelta(hours=hours)
        try:
            spans, yellow, ap, oil, coin, stages = parse(Path(self.log_dir), since)
        except Exception as exc:
            self.summary.setPlainText(f"读取日志失败: {exc}")
            return

        rows = []
        for s, e, name in spans:
            secs = (e - s).total_seconds()
            if secs < 60:
                continue
            y1, y2 = _near(yellow, s), _near(yellow, e)
            a1, a2 = _near(ap, s), _near(ap, e)
            o1, o2 = _near(oil, s), _near(oil, e)
            c1, c2 = _near(coin, s), _near(coin, e)
            dy = (y2[1] - y1[1]) if (y1 and y2) else None
            da = (a2[2] - a1[2]) if (a1 and a2) else None
            do = (o2[1] - o1[1]) if (o1 and o2) else None
            dc = (c2[1] - c1[1]) if (c1 and c2) else None
            rows.append((s, e, secs, name, dy, da, do, dc))

        self.table.setRowCount(len(rows))
        def cell(d):
            return f"{d:+,}" if d is not None else "-"

        for i, (s, e, secs, name, dy, da, do, dc) in enumerate(rows):
            label = history_label(name, stages, s, e)
            cells = [
                s.strftime("%m-%d %H:%M"),
                e.strftime("%H:%M"),
                f"{secs/60:.0f}分",
                label,
                cell(do),
                cell(dc),
                cell(dy),
                cell(da),
            ]
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setFlags(Qt.ItemIsEnabled)
                if name in WATCH:
                    item.setForeground(QColor("#5AC8FA"))
                elif name in ("GemsFarming", "Main"):
                    item.setForeground(QColor("#9AA0AC"))
                self.table.setItem(i, c, item)

        # 汇总
        out = []
        if yellow:
            out.append(f"黄币：首 {yellow[0][0]:%m-%d %H:%M} {yellow[0][1]:,}"
                       f"   末 {yellow[-1][0]:%m-%d %H:%M} {yellow[-1][1]:,}")
            mx = max(yellow, key=lambda x: x[1])
            mn = min(yellow, key=lambda x: x[1])
            out.append(f"      最高 {mx[1]:,} @ {mx[0]:%m-%d %H:%M}   "
                       f"最低 {mn[1]:,} @ {mn[0]:%m-%d %H:%M}")
        if ap:
            out.append(f"行动力(总量)：首 {ap[0][0]:%m-%d %H:%M} {ap[0][2]:,}"
                       f"   末 {ap[-1][0]:%m-%d %H:%M} {ap[-1][2]:,}")
            mx = max(ap, key=lambda x: x[2])
            mn = min(ap, key=lambda x: x[2])
            out.append(f"      最高 {mx[2]:,} @ {mx[0]:%m-%d %H:%M}   "
                       f"最低 {mn[2]:,} @ {mn[0]:%m-%d %H:%M}")

        # 各任务收益率
        yields = {}
        for s, e, secs, name, dy, da, do, dc in rows:
            if name not in WATCH or dy is None or da is None:
                continue
            if da <= 0 or dy <= 0:
                continue
            if not (0 < dy / da < 500):
                continue
            acc = yields.setdefault(name, [0, 0, 0])
            acc[0] += dy
            acc[1] += da
            acc[2] += 1
        if yields:
            out.append("")
            out.append("收益率（黄币/行动力，已剔除异常段）：")
            for name, (ty, ta, n) in sorted(yields.items(), key=lambda x: -x[1][0]):
                if ta:
                    out.append(f"      {TASKS.get(name, "其他任务"):10s} {ty/ta:>6.1f}"
                               f"   ({n} 段, 黄币 {ty:+,}, 行动力 -{ta:,})")
        self.summary.setPlainText("\n".join(out))
