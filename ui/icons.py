"""资源图标：优先用 assets/icons/<key>.png，缺失时用占位图形（带缩写字母）。"""
from pathlib import Path
from typing import Dict

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPixmap
from PySide6.QtGui import QImage
import base64
import json
import os
import tempfile

# 占位图配色（按资源区分）
PLACEHOLDER = {
    "oil": ("油", QColor(60, 60, 66)),
    "coin": ("资", QColor(196, 148, 40)),
    "ap": ("行", QColor(58, 120, 200)),
    "yellow": ("凭", QColor(176, 60, 60)),
    "purple": ("紫", QColor(126, 84, 180)),
    "pt": ("PT", QColor(200, 160, 40)),
}


def load_icons(icon_dir: Path) -> Dict[str, QPixmap]:
    out: Dict[str, QPixmap] = {}
    icon_dir.mkdir(parents=True, exist_ok=True)
    for key, (glyph, color) in PLACEHOLDER.items():
        for ext in (".png", ".ico"):
            p = icon_dir / f"{key}{ext}"
            if p.exists():
                pm = QPixmap(str(p))
                if not pm.isNull():
                    out[key] = pm
                    break
        else:
            out[key] = _placeholder(glyph, color)
    return out


def _placeholder(glyph: str, color: QColor) -> QPixmap:
    size = 64
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    path = QPainterPath()
    path.addRoundedRect(1, 1, size - 2, size - 2, 14, 14)
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.drawPath(path)
    f = QFont()
    f.setPointSizeF(20 if len(glyph) < 2 else 15)
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor(255, 255, 255, 235))
    p.drawText(pm.rect(), Qt.AlignCenter, glyph)
    p.end()
    return pm


# 从累计标签左侧取原始徽章。仅缓存这 45×45 像素，不保存游戏全屏。


def badge_pixels(img):
    if img.size == (1286, 723):
        img = img.resize((1280, 720))
    if img.size != (1280, 720):
        return None
    from collector.screen import _pt_box
    x,y,_,_=_pt_box
    box=(x-46,y-11,x-1,y+34)
    return img.crop(box).convert("RGB").tobytes()


class EventBadge:
    """Qt 主线程持有。只用已确认的累计栏更新，不向数值识别反馈。"""
    def __init__(self, path, icons):
        self.path, self.icons = path, icons
        self.default_pt = icons.get("pt")
        self.key = self.current = self.pending = None

    @staticmethod
    def valid(pixels):
        if not isinstance(pixels, bytes) or len(pixels) != 45*45*3:
            return False
        import numpy as np
        lum = np.frombuffer(pixels, dtype=np.uint8).reshape(45,45,3).mean(axis=2)
        return lum[5:40, 6:39].std() >= 24

    @staticmethod
    def difference(a, b):
        import numpy as np
        aa, bb = (np.frombuffer(p, dtype=np.uint8).reshape(45,45,3)[5:40,6:39] for p in (a,b))
        return float(np.abs(aa.astype(np.int16)-bb).mean())

    def show(self, raw):
        self.current = raw
        img = QImage(raw, 45, 45, 135, QImage.Format_RGB888).copy()
        self.icons["pt"] = QPixmap.fromImage(img)

    def select(self, key):
        if self.key == key:
            return
        self.key, self.pending, self.current = key, None, None
        self.icons["pt"] = self.default_pt or _placeholder(*PLACEHOLDER["pt"])
        try:
            obj = json.loads(self.path.read_text("utf-8"))
            if tuple(obj["event"]) == key:
                raw = base64.b64decode(obj["rgb"], validate=True)
                if self.valid(raw):
                    self.show(raw)
        except (ValueError, TypeError, KeyError, OSError):
            pass

    def observe(self, key, t, pixels, accepted):
        self.select(key)
        if not self.valid(pixels):
            self.pending = None
            return False
        if self.current is not None and self.difference(pixels, self.current) < 15:
            self.pending = None
            return False
        old = self.pending
        self.pending = (t, pixels)
        if not accepted or not old or not 0 < t-old[0] <= 8 or self.difference(pixels,old[1]) > 8:
            return False
        self.pending = None
        self.show(pixels)
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", delete=False,
                    prefix="pt_badge_", dir=self.path.parent) as file:
                tmp = Path(file.name)
                json.dump(dict(event=key,rgb=base64.b64encode(pixels).decode("ascii")),file)
            os.replace(tmp,self.path)
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
        return True
