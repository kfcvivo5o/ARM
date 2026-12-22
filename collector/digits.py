"""数字识别：按界面（ctx）加载 assets/digits/<ctx>/*.png 字形模板做匹配。

模板命名：<digit>_<任意>.png，例如 9_1.png、0_6.png。
"""
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
DIGIT_DIR = ROOT / "assets" / "digits"
H = 16
SCORE_MIN = 0.62

_cache: Dict[str, Dict[str, List[np.ndarray]]] = {}


def load_templates(ctx: str = "os") -> Dict[str, List[np.ndarray]]:
    if ctx in _cache:
        return _cache[ctx]
    d = DIGIT_DIR / ctx
    tpl: Dict[str, List[np.ndarray]] = {}
    if d.exists():
        for p in sorted(d.glob("*.png")):
            digit = p.stem.split("_")[0]
            if digit not in "0123456789" or len(digit) != 1:
                continue
            arr = np.asarray(Image.open(p).convert("L")).astype(np.float32) / 255.0
            tpl.setdefault(digit, []).append(arr)
    _cache[ctx] = tpl
    return tpl


def mask_color(arr: np.ndarray, letter, threshold: int) -> np.ndarray:
    a = arr.astype(np.int16)
    r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    dr, dg, db = r - letter[0], g - letter[1], b - letter[2]
    pos = np.maximum(np.maximum(np.maximum(dr, dg), db), 0)
    neg = np.minimum(np.minimum(np.minimum(dr, dg), db), 0)
    return (pos - neg) <= threshold


def _segments(mask: np.ndarray) -> List[Tuple[int, int]]:
    cols = mask.any(axis=0)
    out, start = [], None
    for x, on in enumerate(cols):
        if on and start is None:
            start = x
        elif not on and start is not None:
            out.append((start, x))
            start = None
    if start is not None:
        out.append((start, len(cols)))
    return out


def _norm(mask: np.ndarray, seg) -> Optional[Tuple[np.ndarray, int]]:
    sub = mask[:, seg[0]:seg[1]]
    ys = np.where(sub.any(axis=1))[0]
    if len(ys) < 8:
        return None
    sub = sub[ys.min():ys.max() + 1, :]
    h = sub.shape[0]
    img = Image.fromarray((sub * 255).astype(np.uint8))
    w = max(1, round(img.width * H / h))
    return np.asarray(img.resize((w, H), Image.LANCZOS)).astype(np.float32) / 255.0, h


def _as_array(b):
    """模板可能是 (位图, 高) 或直接位图，统一成位图。"""
    if isinstance(b, tuple):
        b = b[0]
    return np.asarray(b, dtype=np.float32)


def _score_one(a: np.ndarray, b) -> float:
    b = _as_array(b)
    aa = Image.fromarray((a * 255).astype(np.uint8)).resize((b.shape[1], H), Image.LANCZOS)
    x = np.asarray(aa).astype(np.float32) / 255.0
    x = x - x.mean()
    y = b - b.mean()
    den = np.linalg.norm(x) * np.linalg.norm(y)
    if den == 0:
        return -1.0
    return float((x * y).sum() / den)


def _score(a: np.ndarray, b) -> float:
    """同一个字可能存了多个样本，取所有样本里的最高分。"""
    samples = b if isinstance(b, list) else [b]
    best = -1.0
    for s in samples:
        v = _score_one(a, s)
        if v > best:
            best = v
    return best


def read_number(img: Image.Image, box: Tuple[int, int, int, int], ctx: str = "os",
                letter=(255, 255, 255), threshold: int = 60) -> Optional[Tuple[str, float]]:
    """返回 (数字串, 平均置信度)；置信度不足返回 None。"""
    tpl = load_templates(ctx)
    if not tpl:
        return None
    arr = np.asarray(img.crop(box).convert("RGB"))
    mask = mask_color(arr, letter, threshold)
    glyphs = []
    for s in _segments(mask):
        if s[1] - s[0] < 1:
            continue
        g = _norm(mask, s)
        if g is not None:
            glyphs.append(g)
    if not glyphs:
        return None
    max_h = max(g[1] for g in glyphs)
    glyphs = [g for g in glyphs if g[1] >= max_h * 0.8]
    digits, scores = [], []
    for a, _h in glyphs:
        # 极窄字形直接判为 1（游戏里 "1" 就是一根竖线，模板匹配会失真）
        if a.shape[1] <= 3:
            digits.append("1")
            scores.append(0.60)
            continue
        best_d, best_s = "", -2.0
        for d, variants in tpl.items():
            for t in variants:
                sc = _score(a, t)
                if sc > best_s:
                    best_s, best_d = sc, d
        digits.append(best_d)
        scores.append(best_s)
    avg = sum(scores) / len(scores)
    if avg < SCORE_MIN or any(not d for d in digits):
        return None
    return "".join(digits), avg
