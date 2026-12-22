"""颜色掩码 + 数字定位 + 走 OCR worker 识别。"""
import subprocess
import time
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
WORKER = ROOT / "tools" / "ocr_worker.py"
TMP = ROOT / "sources"
TMP.mkdir(exist_ok=True)
_NO_WINDOW = 0x08000000


def _run(cmd, **kw):
    import os
    si = None
    if os.name == "nt":
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0
        kw.setdefault("creationflags", _NO_WINDOW)
        kw.setdefault("startupinfo", si)
    return subprocess.run(cmd, **kw)


def color_mask(arr: np.ndarray, letter=(255, 255, 255), threshold: int = 100) -> np.ndarray:
    """Photoshop 式容差：max(正差) + max(负差) <= threshold。"""
    r = arr[:, :, 0].astype(np.int16)
    g = arr[:, :, 1].astype(np.int16)
    b = arr[:, :, 2].astype(np.int16)
    dr = r - letter[0]
    dg = g - letter[1]
    db = b - letter[2]
    pos = np.maximum(np.maximum(np.maximum(dr, dg), db), 0)
    neg = np.minimum(np.minimum(np.minimum(dr, dg), db), 0)
    return (pos - neg) <= threshold


def glyph_groups(mask: np.ndarray, min_px: int = 8) -> List[Tuple[int, int, int, int]]:
    """按列切分，返回若干文字块的 bbox（过滤太小的噪点）。"""
    cols = mask.any(axis=0)
    groups: List[Tuple[int, int, int, int]] = []
    start = None
    for x, on in enumerate(cols):
        if on and start is None:
            start = x
        elif not on and start is not None:
            if x - start >= 2:
                groups.append((start, x))
            start = None
    if start is not None:
        groups.append((start, len(cols)))
    out = []
    for x0, x1 in groups:
        sub = mask[:, x0:x1]
        ys = np.where(sub.any(axis=1))[0]
        if len(ys) == 0:
            continue
        y0, y1 = int(ys.min()), int(ys.max()) + 1
        if int(sub.sum()) < min_px:
            continue
        out.append((x0, y0, x1, y1))
    return out


class Ocr:
    """常驻 worker：一条请求约 20ms（首次 ~1.5s 加载模型）。"""

    def __init__(self, alas_python: str) -> None:
        import threading
        self.alas_python = alas_python
        self.proc = None
        self.n = 0
        self.lock = threading.Lock()

    def _ensure(self) -> bool:
        if self.proc is not None and self.proc.poll() is None:
            return True
        try:
            self.proc = subprocess.Popen(
                [self.alas_python, str(WORKER)],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                text=True, encoding="utf-8", bufsize=1,
                creationflags=_NO_WINDOW if hasattr(subprocess, "STARTUPINFO") else 0)
            return True
        except Exception:
            self.proc = None
            return False

    def read(self, crop_path: Path, letter=(255, 255, 255), timeout: float = 8.0) -> Optional[str]:
        with self.lock:
            return self._read_locked(crop_path, letter, timeout)

    def _read_locked(self, crop_path: Path, letter, timeout: float) -> Optional[str]:
        if not self._ensure() or self.proc is None:
            return None
        self.n += 1
        out = TMP / f"ocr_out_{self.n % 8}.txt"
        if out.exists():
            out.unlink()
        try:
            self.proc.stdin.write(
                f"{Path(crop_path).resolve()}\t{out.resolve()}\t{letter[0]},{letter[1]},{letter[2]}\n")
            self.proc.stdin.flush()
        except Exception:
            self.proc = None
            return None
        t0 = time.time()
        while time.time() - t0 < timeout:
            if out.exists():
                try:
                    return out.read_text(encoding="utf-8").strip()
                except Exception:
                    return None
            time.sleep(0.02)
        return None

    def close(self) -> None:
        if self.proc is not None:
            try:
                self.proc.stdin.close()
                self.proc.terminate()
            except Exception:
                pass
            self.proc = None


def read_digits(ocr: Ocr, img: Image.Image, region: Tuple[int, int, int, int],
                letter=(255, 255, 255), threshold: int = 100,
                pick: str = "right") -> Optional[int]:
    """从 img 的 region 里找数字块并识别。pick='right' 取最右一组。"""
    arr = np.asarray(img.crop(region).convert("RGB"))
    mask = color_mask(arr, letter, threshold)
    groups = glyph_groups(mask)
    if not groups:
        return None
    # 合并间距很小的组（数字之间可能有 1-2 像素缝隙）
    groups.sort()
    merged: List[Tuple[int, int, int, int]] = []
    for g in groups:
        if merged and g[0] - merged[-1][2] <= 8:
            x0, y0, x1, y1 = merged[-1]
            merged[-1] = (x0, min(y0, g[1]), g[2], max(y1, g[3]))
        else:
            merged.append(g)
    # 数字块是里面最宽的一组（避开右边的 "+" 按钮、左边的图标）
    merged = [g for g in merged if g[3] - g[1] >= 10]
    if not merged:
        return None
    target = max(merged, key=lambda g: g[2] - g[0])
    x0, y0, x1, y1 = target
    if x1 - x0 < 8 or y1 - y0 < 8:
        return None
    pad = 2
    box = (region[0] + x0 - pad, region[1] + y0 - pad,
           region[0] + x1 + pad, region[1] + y1 + pad)
    crop = img.crop(box)
    path = TMP / "ocr_last.png"
    crop.save(path)
    text = ocr.read(path, letter)
    if not text:
        return None
    digits = "".join(ch for ch in text if ch.isdigit())
    if not digits or len(digits) > 9:
        return None
    return int(digits)
