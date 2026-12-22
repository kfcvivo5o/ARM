"""实时读屏：ADB 截图 → 按区域找数字 → OCR（约 20ms/次）。

覆盖几种常见界面：
- 大世界地图：右上角黄币（作战补给凭证）
- 战役关卡界面：顶栏石油/物资、右上角活动 PT
"""
import subprocess
import re
from pathlib import Path
from typing import Dict, Optional, Tuple

from PIL import Image

from . import digits as digit_reader
from . import ppocr
from .log_tail import AP_MAX
from .schedule import zone_name
from .ocr import Ocr, read_digits

ROOT = Path(__file__).resolve().parent.parent
TMP = ROOT / "sources"
REF_W, REF_H = 1280.0, 720.0
_NO_WINDOW = 0x08000000

# key -> (参考分辨率下的宽松区域, 文字颜色)
REGIONS: Dict[str, Tuple[Tuple[int, int, int, int], Tuple[int, int, int]]] = {
    "yellow": ((1040, 10, 1140, 58), (255, 255, 255)),
    "oil": ((555, 28, 632, 64), (255, 255, 255)),
    "coin": ((718, 28, 796, 64), (255, 255, 255)),
    "pt": ((1180, 95, 1286, 155), (255, 210, 74)),
    # 活动商店"活动"面板右上角的 PT 持有量
    "pt_hold": ((970, 155, 1060, 205), (255, 255, 255)),
    "ap": ((878, 28, 928, 46), (239, 239, 239)),
}


def capture(adb: str, serial: str, out: Path, timeout: float = 15.0) -> bool:
    si = None
    kw = {}
    import os
    if os.name == "nt":
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0
        kw["creationflags"] = _NO_WINDOW
        kw["startupinfo"] = si
    try:
        with out.open("wb") as f:
            subprocess.run([adb, "-s", serial, "exec-out", "screencap", "-p"],
                           stdout=f, stderr=subprocess.DEVNULL, check=True, timeout=timeout, **kw)
        return out.stat().st_size > 10_000
    except Exception:
        return False


def capture_raw(adb: str, serial: str, timeout: float = 15.0):
    """用 screencap 原始格式抓一帧（比 PNG 快，省掉解码）。"""
    import os
    import numpy as np
    from PIL import Image

    si = None
    kw = {}
    if os.name == "nt":
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0
        kw["creationflags"] = _NO_WINDOW
        kw["startupinfo"] = si
    try:
        proc = subprocess.run([adb, "-s", serial, "exec-out", "screencap"],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=timeout, **kw)
        data = proc.stdout
        if len(data) < 16:
            return None
        w, h, _fmt = int.from_bytes(data[0:4], "little"), int.from_bytes(data[4:8], "little"), \
            int.from_bytes(data[8:12], "little")
        header = len(data) - w * h * 4
        if w <= 0 or h <= 0 or header not in (12, 16) or _fmt not in (1, 2):
            return None
        arr = np.frombuffer(data[header:], dtype=np.uint8).reshape((h, w, 4))
        return Image.fromarray(arr[:, :, :3], "RGB")
    except Exception:
        return None


def frame_hash(img) -> "object":
    """32x18 灰度缩略图，用来比较帧差。"""
    import numpy as np

    small = img.convert("L").resize((32, 18))
    return np.asarray(small, dtype=np.int16)


def frame_diff(a, b) -> float:
    import numpy as np

    if a is None or b is None:
        return 999.0
    return float(np.abs(a - b).mean())


AP_POPUP_BOX = (889, 211, 962, 252)
AP_BOX_REGIONS = [(x-48, 361, x+12, 394) for x in (600, 773, 946)]
AP_BOX = (650, 30, 745, 62)
AP_PITCH = 19
AP_DIR = ROOT / "assets" / "digits" / "ap"


def _ap_templates():
    from PIL import Image
    import numpy as np
    tpl = {}
    if AP_DIR.exists():
        for p in AP_DIR.glob("*.png"):
            name = p.stem
            ch = "/" if name == "slash" else name
            tpl[ch] = np.asarray(Image.open(p).convert("L")).astype(np.float32) / 255.0
    return tpl


def read_ap(img, cfg: dict) -> Optional[int]:
    """读大世界顶栏的 cur/max，返回当前行动力（无法可靠识别时 None）。"""
    import numpy as np
    from PIL import Image

    tpl = _ap_templates()
    if not tpl:
        return None
    arr = np.asarray(img.crop(AP_BOX).convert("RGB"))
    lum = arr.astype(np.int16).mean(axis=2)
    hist, _ = np.histogram(lum, bins=256, range=(0, 256))
    best_t, best_var = 0, -1.0
    for t in range(1, 255):
        w0, w1 = hist[:t].sum(), hist[t:].sum()
        if w0 == 0 or w1 == 0:
            continue
        m0 = (hist[:t] * np.arange(t)).sum() / w0
        m1 = (hist[t:] * np.arange(t, 256)).sum() / w1
        var = w0 * w1 * (m0 - m1) ** 2
        if var > best_var:
            best_var, best_t = var, t
    mask = lum > best_t
    cols = np.where(mask.any(axis=0))[0]
    if len(cols) == 0:
        return None
    x0, x1 = int(cols.min()), int(cols.max()) + 1
    cells, x = [], x1
    while x - AP_PITCH >= x0 - 2:
        cells.append((x - AP_PITCH, x))
        x -= AP_PITCH
    cells.reverse()
    if len(cells) < 4:
        return None

    def norm(cell):
        sub = mask[:, cell[0]:cell[1]]
        ys = np.where(sub.any(axis=1))[0]
        if len(ys) == 0:
            return None
        sub = sub[ys.min():ys.max() + 1, :]
        im2 = Image.fromarray((sub * 255).astype(np.uint8))
        w = max(1, round(im2.width * 16 / sub.shape[0]))
        return np.asarray(im2.resize((w, 16), Image.LANCZOS)).astype(np.float32) / 255.0

    def score(a, b):
        aa = Image.fromarray((a * 255).astype(np.uint8)).resize((b.shape[1], 16), Image.LANCZOS)
        x_ = np.asarray(aa).astype(np.float32) / 255.0
        x_ = x_ - x_.mean()
        y_ = b - b.mean()
        d = np.linalg.norm(x_) * np.linalg.norm(y_)
        return float((x_ * y_).sum() / d) if d else -1.0

    chars, confs = [], []
    for cell in cells:
        g = norm(cell)
        if g is None:
            return None
        best_ch, best_sc = "", -2.0
        for ch, tp in tpl.items():
            sc = score(g, tp)
            if sc > best_sc:
                best_sc, best_ch = sc, ch
        chars.append(best_ch)
        confs.append(best_sc)
    text = "".join(chars)
    if not text.endswith("/200") or min(confs) < 0.60:
        return None
    cur = text[:-4]
    if not cur.isdigit():
        return None
    return int(cur)


def is_ap_popup(img):
    """Identify the AP panel even when its backdrop hides the OS zone name."""
    if img is None or img.size != (1280, 720):
        return False
    import numpy as np

    def rgb(rect):
        return np.asarray(img.crop(rect).convert("RGB"), dtype=np.int16).reshape(-1, 3).T

    # Tight independent anchors: red close button, gold AP icon, blue/purple/gold boxes.
    r, g, b = rgb((934, 133, 988, 166))
    if np.mean((r > 155) & (r - g > 55) & (r - b > 55)) < .45:
        return False
    r, g, b = rgb((830, 203, 873, 256))
    if np.count_nonzero((r > 190) & (g > 105) & (r - b > 105)) < 130:
        return False
    for x, channel in ((531, "blue"), (704, "purple"), (877, "gold")):
        r, g, b = rgb((x, 279, x + 32, 289))
        if channel == "blue":
            match = (b - r > 50) & (g - r > 25)
        elif channel == "purple":
            match = (b - r > 22) & (b - g > 25) & (g - r < 18)
        else:
            match = (r - b > 60) & (g - b > 25)
        if np.mean(match) < .38:
            return False
    return True


def _ap_number(img, area, gold=False):
    """Find the full digit run, including thin 1s. Reject partial and conflicting reads."""
    import numpy as np
    import re
    rgb = np.asarray(img.crop(area).convert("RGB"), dtype=np.int16)
    r, g, b = rgb.transpose(2, 0, 1)
    if gold:
        mask = (r > 210) & (g > 165) & (b < 145)
    else:
        mask = (rgb.min(axis=2) > 200) & (rgb.max(axis=2) - rgb.min(axis=2) < 45)
    cols = np.flatnonzero(mask.sum(axis=0) > 3)
    if not len(cols):
        return None
    parts = np.split(cols, np.where(np.diff(cols) > 6)[0] + 1)
    part = parts[-1]
    if len(part) < 3:
        return None
    rows = np.flatnonzero(mask[:, part].sum(axis=1) >= 2)
    if not len(rows) or not 12 <= rows[-1] - rows[0] + 1 <= 22:
        return None
    left, right = int(part[0]), int(part[-1]) + 1
    if left < 2 or not 3 <= mask.shape[1] - right <= 19:
        return None
    x1, x2 = area[0] + left, area[0] + right
    y1, y2 = area[1] + int(rows[0]), area[1] + int(rows[-1]) + 1
    readings = []
    for pad in (3, 5):
        text, confidence = ppocr.get().read(img.crop((x1-pad, y1-pad, x2+pad, y2+pad)))
        text = text.strip()
        if confidence < .85 or not re.fullmatch(r"0|[1-9][0-9]{0,3}", text):
            return None
        # A single guessed trailing digit cannot explain a two-digit ink span.
        if not 10 * len(text) - 8 <= right-left <= 12 * len(text) + 1:
            return None
        readings.append((int(text), confidence))
    if readings[0][0] != readings[1][0]:
        return None
    return readings[0][0], min(c for _, c in readings)


def read_ap_popup(ocr: Ocr, img) -> Optional[tuple]:
    if not is_ap_popup(img):
        return None
    current = _ap_number(img, AP_POPUP_BOX, gold=True)
    if current is None or current[0] > AP_MAX:
        return None
    boxes = [_ap_number(img, box) for box in AP_BOX_REGIONS]
    if any(item is None for item in boxes):
        return (*current, None)
    reserve = sum(item[0]*factor for item, factor in zip(boxes, (20, 50, 100)))
    return (current[0], min(item[1] for item in [current, *boxes]), reserve)



# ---------------- 储物舱（仓库）界面：靠图标定位，读物品数量 ----------------
TILE_COLS = [135, 300, 460, 620, 775, 935, 1095]
TILE_ROWS = [78, 255]          # 两行图标的顶部 y
TILE_W, TILE_H = 118, 90
COUNT_DY = 100                 # 数字相对图标顶部的偏移
COUNT_H = 44
ICON_DIR = ROOT / "assets" / "icons"
_tile_tpl = None


def _tile_templates():
    global _tile_tpl
    if _tile_tpl is not None:
        return _tile_tpl
    from PIL import Image
    import numpy as np
    tpl = {}
    for name in ("yellow", "purple"):
        p = ICON_DIR / f"tile_{name}.png"
        if p.exists():
            tpl[name] = np.asarray(Image.open(p).convert("L").resize((24, 20))).astype(np.int16)
    _tile_tpl = tpl
    return tpl


def read_warehouse(ocr: Ocr, img) -> Dict[str, tuple]:
    """在储物舱界面按图标找格子，读下面的数量。返回 {key: (值, 置信度)}。"""
    import numpy as np
    from PIL import Image

    tpl = _tile_templates()
    if not tpl:
        return {}
    out: Dict[str, tuple] = {}
    for y in TILE_ROWS:
        for x in TILE_COLS:
            icon = img.crop((x + 8, y + 2, x + 112, y + 88)).convert("L").resize((24, 20))
            arr = np.asarray(icon).astype(np.int16)
            best, score = None, 1e9
            for name, t in tpl.items():
                d = float(np.abs(arr - t).mean())
                if d < score:
                    best, score = name, d
            if best is None or score > 22:
                continue
            box = (x + 2, y + COUNT_DY, x + 122, y + COUNT_DY + COUNT_H)
            v = read_digits(ocr, img, box, (255, 255, 255), 100)
            if v is not None and v >= 1:
                out[best] = (v, round(max(0.0, 1.0 - score / 120.0), 3))
    return out


# 活动商店「活动 Event」标题模板：命中才说明在活动商店
SHOP_TITLE = (598, 92, 722, 128)
_shop_tpl = None


# 主界面顶栏物资金币图标的锚点：命中才说明是主界面顶栏
MAIN_ICON_BOX = (674, 20, 700, 50)
# 活动关/战役地图顶栏的金币图标锚点（布局和主界面不同）
EVENT_ICON_BOX = (764, 22, 818, 64)
_main_icon = None


def is_main_bar(img) -> bool:
    """画面里有没有主界面顶栏的金币图标，用来确认顶栏真的存在。"""
    global _main_icon
    import numpy as np
    from PIL import Image
    if _main_icon is None:
        p = ROOT / "assets" / "templates" / "main_coin_icon.png"
        if not p.exists():
            return False
        _main_icon = np.asarray(Image.open(p).convert("L")).astype(np.int16)
    a = np.asarray(img.crop(MAIN_ICON_BOX).convert("L")).astype(np.int16)
    if a.shape != _main_icon.shape:
        return False
    return float(np.abs(a - _main_icon).mean()) < 30.0


# 大世界地图左上角的海域名（含海域类型）
OS_ZONE_BOX = (100, 14, 427, 64)


def os_zone(img):
    """读大世界左上角的海域名，读不到说明不在大世界地图。"""
    try:
        # A sea-area title has many bright character edges, even in the dim
        # panel layout. Reject only low-detail crops before invoking ONNX.
        import numpy as np
        crop = img.crop(OS_ZONE_BOX)
        a = np.asarray(crop.convert("L"),dtype=np.int16)
        left,right = a[:,:-2],a[:,2:]
        edges = (np.abs(left-right)>32) & (np.maximum(left,right)>118)
        if np.count_nonzero(edges)<120:
            return None
        reader = ppocr.get()
        txt, conf = reader.read(crop)
        zone = zone_name(txt) if conf >= .75 else ""
        if zone:
            return zone
        # 海域选择面板的标题比关卡内右移，左侧有重置倒计时。
        if any(k in txt for k in ("海","安全","深渊","隐秘","隐藏","塞壬")):
            txt, conf = reader.read(img.crop((153,30,405,63)))
            if conf >= .80:
                return zone_name(txt) or None
    except Exception:
        return None
    return None


def is_os(img) -> bool:
    return os_zone(img) is not None


_event_icon = None


def is_event_bar(img) -> bool:
    """活动关/战役地图的顶栏：金币图标位置和主界面不同。"""
    global _event_icon
    import numpy as np
    from PIL import Image
    if _event_icon is None:
        p = ROOT / "assets" / "templates" / "event_coin_icon.png"
        if not p.exists():
            return False
        _event_icon = np.asarray(Image.open(p).convert("RGB")).astype(np.int16)
    a = np.asarray(img.crop(EVENT_ICON_BOX).convert("RGB")).astype(np.int16)
    if a.shape != _event_icon.shape:
        return False
    return float(np.abs(a - _event_icon).mean()) < 30.0


# 战斗中左上角「停止自律 / CANCEL」按钮
BATTLE_BOX = (14, 20, 205, 78)
_battle_icon = None


def is_battle(img) -> bool:
    """是不是战斗画面（左上角有「停止自律」按钮）。"""
    global _battle_icon
    import numpy as np
    from PIL import Image
    if _battle_icon is None:
        p = ROOT / "assets" / "templates" / "battle_cancel.png"
        if not p.exists():
            return False
        _battle_icon = np.asarray(Image.open(p).convert("L")).astype(np.int16)
    a = np.asarray(img.crop(BATTLE_BOX).convert("L")).astype(np.int16)
    if a.shape != _battle_icon.shape:
        return False
    return float(np.abs(a - _battle_icon).mean()) < 28.0


def _bright_ratio(img, box, thr: int = 200) -> float:
    import numpy as np
    arr = np.asarray(img.crop(box).convert("L"), dtype=np.int16)
    return float((arr >= thr).mean()) if arr.size else 0.0


# 顶栏整条（石油 / 物资 / 钻石）——整条读比单格读稳得多
BAR_BOX = (400, 15, 1100, 70)


def read_bar(img):
    """整条顶栏 OCR，按顺序返回 (石油, 物资, 钻石)，读不到的位为 None。"""
    import re
    try:
        txt, conf = ppocr.get("").read(img.crop(BAR_BOX))
    except Exception:
        return None, None, None
    import re
    match=re.fullmatch(r"\s*(\d{1,5})\s*\+\s*(\d{1,7})\s*\+\s*(\d{1,6})\s*\+?\s*",txt or "")
    if not match or conf<.8:return None,None,None
    return tuple(map(int,match.groups()))

LOBBY_BOX = (20, 668, 400, 716)
_lobby_tpl = None
MAP_MODES_BOX = (25, 655, 420, 710)
_map_tpl = None


def is_lobby(img) -> bool:
    """主界面（底部有 商店/船坞/仓库 菜单）。"""
    global _lobby_tpl
    import numpy as np
    from PIL import Image
    if _lobby_tpl is None:
        p = ROOT / "assets" / "templates" / "lobby_menu.png"
        if not p.exists():
            return False
        _lobby_tpl = np.asarray(Image.open(p).convert("L")).astype(np.int16)
    a = np.asarray(img.crop(LOBBY_BOX).convert("L")).astype(np.int16)
    if a.shape != _lobby_tpl.shape:
        return False
    return float(np.abs(a - _lobby_tpl).mean()) < 28.0


def is_stage_map(img) -> bool:
    """关卡地图（左下角有 作战模式 / 剧情模式 切换）。"""
    global _map_tpl
    import numpy as np
    from PIL import Image
    if _map_tpl is None:
        p = ROOT / "assets" / "templates" / "stage_map_modes.png"
        if not p.exists():
            return False
        _map_tpl = np.asarray(Image.open(p).convert("L")).astype(np.int16)
    a = np.asarray(img.crop(MAP_MODES_BOX).convert("L")).astype(np.int16)
    if a.shape != _map_tpl.shape:
        return False
    return float(np.abs(a - _map_tpl).mean()) < 30.0


def is_defeat_screen(img):
    from .defeat_guard import is_defeat
    return is_defeat(img)

def page_type(img) -> str:
    """只用画面判断当前在哪一类界面。"""
    # 先判有明确锚点的界面；结算界面只有亮块特征，放最后避免误判
    if is_ap_popup(img):
        return "行动力补给"
    if is_battle(img):
        return "战斗中"
    # Both UI anchors are required. A single coin icon also occurs on build screens.
    if is_stage_map(img) and is_event_bar(img):
        return "关卡地图"
    zone = os_zone(img)
    if zone:
        return f"大世界 {zone}"
    if is_shop(img):
        return "活动商店"
    if is_stage_map(img):
        return "关卡地图"
    if is_lobby(img):
        return "主界面"
    if is_event_bar(img):
        return "关卡地图"
    if is_main_bar(img):
        return "主界面"
    if is_defeat_screen(img):
        return "战斗结算"
    return ""


def is_shop(img) -> bool:
    """单标签商店沿用原模板。双标签只允许选中的左页及黄金 PT 栏。"""
    global _shop_tpl
    import numpy as np
    from PIL import Image
    if img.size != (1280,720):
        return False
    left = np.asarray(img.crop((371,98,395,124)).convert("L")).mean()
    if left < 205:
        return False
    right = np.asarray(img.crop((850,98,872,124)).convert("L")).mean()
    if right < 195:
        # 本期另有粉色兑换券。只认右侧金色活动图标，不能借用其他页的余额。
        r,g,b = np.asarray(img.crop((948,163,972,189)).convert("RGB"),dtype=np.int16).transpose(2,0,1)
        if ((r-b>55)&(r>150)&(g>120)).sum() < 45:
            return False
        try:
            for box, expected in [((370,93,470,133),"活动"),((19,530,135,560),"活动商店")]:
                text, conf = ppocr.get().read(img.crop(box))
                if "".join(text.split()) != expected or conf < .92:
                    return False
            return True
        except Exception:
            return False
    if _shop_tpl is None:
        p = ROOT / "assets" / "templates" / "shop_activity.png"
        if not p.exists():
            return False
        _shop_tpl = np.asarray(Image.open(p).convert("L")).astype(np.int16)
    a = np.asarray(img.crop(SHOP_TITLE).convert("L")).astype(np.int16)
    if a.shape != _shop_tpl.shape:
        return False
    return float(np.abs(a - _shop_tpl).mean()) < 12.0


def _ocr_digits(img, region, conf_min: float = 0.80, size: str = ""):
    """用 PP-OCRv6 读一个区域的数字。

    PP-OCR 经常吞掉窄字形的「1」（首位是 1 时只读出后几位），
    所以再往左扩 22 像素读一次，两次结果取位数多的那个（要求是后缀关系）。
    """
    def read(box):
        try:
            txt, conf = ppocr.get(size).read(img.crop(box))
        except Exception:
            return None
        digits = "".join(ch for ch in txt if ch.isdigit())
        return int(digits) if digits and conf >= conf_min else None

    v = read(region)
    wide = (max(0, region[0] - 40), region[1], region[2], region[3])
    v2 = read(wide)
    if v is None:
        return v2
    if v2 is None:
        return v
    a, b = str(v), str(v2)
    if len(b) > len(a) and b.endswith(a):
        return v2                      # 宽区域多读出了首位
    if len(a) > len(b) and a.endswith(b):
        return v
    # 模板交叉校验：只有能干净切分、且字数与 OCR 结果一致时才比对
    tpl = _template_check(img, region)
    if tpl is not None and tpl != a:
        return None                    # 两边不一致，宁可读不到
    return v


def _template_check(img, region):
    """用模板库回读一遍；切不开或字数对不上就返回 None（表示无法校验）。"""
    try:
        from .digits import mask_color, _segments, _norm, load_templates, _score
        import numpy as np
        arr = np.asarray(img.crop(region).convert("RGB"))
        tpl = load_templates("main")
        if not tpl:
            return None
        m = mask_color(arr, (255, 255, 255), 70)
        segs = [s for s in _segments(m) if s[1] - s[0] >= 1]
        glyphs = [g for g in (_norm(m, s) for s in segs) if g]
        if not glyphs:
            return None
        out = []
        for g, h in glyphs:
            best, score = None, -1.0
            for ch, t in tpl.items():
                sc = _score(g, t)
                if sc > score:
                    best, score = ch, sc
            # 只有字字都对到 0.95 以上才允许否决 PP-OCR 的结果。
            # 模板是从不同区域/字体抠的，认不全就闭嘴（返回 None = 不做校验）。
            if score < 0.95:
                return None
            out.append(best)
        return "".join(out)
    except Exception:
        return None


from .updates import DEFAULT as _pt_box

def set_pt_box(box):
    global _pt_box
    _pt_box=tuple(box)

def pt_marker(img):
    """A change hint only, never a number or an additional confirmation."""
    if img.size != (1280,720):
        return None
    import numpy as np
    x,y,right,bottom=_pt_box
    r,g,b=np.asarray(img.crop((x+58,y+2,right,bottom-2)),dtype=np.int16).transpose(2,0,1)
    yellow=(r>175)&(g>145)&(b<135)&(r-b>75)
    return np.packbits(yellow).tobytes() if yellow.sum()>=20 else None

def read_event_pt(img):
    """Require the cumulative label, multiplier and digits in the same HUD line."""
    import numpy as np
    if img.size not in ((1280,720),(1286,723)):
        return None,0.
    if img.size!=(1280,720):
        img=img.resize((1280,720))
    crop=img.crop(_pt_box).convert("RGB")
    r,g,b=np.asarray(crop,dtype=np.int16).transpose(2,0,1)
    if ((r>150)&(g>120)&(b<150)&(r-b>50)).sum()<20:
        return None,0.
    text,score=ppocr.get().read(crop)
    match=re.fullmatch(r"累计[:：]?[xX×](\d{1,7})", "".join(text.split()))
    if not match or score<.94:
        return None,0.
    return int(match[1]),score


def read_from_image(ocr: Ocr, img, cfg: dict, keys=None) -> Dict[str, tuple]:
    """从已有的一帧里读资源（不重新截图）。"""
    if img.size==(1286,723) and (keys is None or "pt" in keys):
        v,score=read_event_pt(img)
        return {"pt":(v,score)} if v is not None else {}
    if img.size!=(1280,720):return {}
    if is_ap_popup(img):
        ap = read_ap_popup(ocr, img) if keys is None or "ap" in keys else None
        return {"ap": ap} if ap else {}
    sx, sy = img.width / REF_W, img.height / REF_H
    out: Dict[str, tuple] = {}
    try:
        wh = read_warehouse(ocr, img) if keys is None or not {"yellow","purple"}.isdisjoint(keys) else {}
        if wh and (keys is None or any(k in keys for k in wh)):
            for k, v in wh.items():
                if keys is None or k in keys:
                    out[k] = v
    except Exception:
        pass
    bar=None
    event_layout = bool((keys is None or not {"oil","coin"}.isdisjoint(keys)) and is_event_bar(img) and not is_main_bar(img))
    for key, (box, color) in REGIONS.items():
        if keys is not None and key not in keys:
            continue
        region = (int(box[0] * sx), int(box[1] * sy), int(box[2] * sx), int(box[3] * sy))
        try:
            if key == "ap":
                r = None
                if "yellow" in out:
                    v = _ocr_digits(img, (878, 28, 928, 46))
                    if v is not None and 0 <= v <= AP_MAX:
                        r = (v, 0.90)
                if r is None:
                    continue
                out["ap"] = r
                continue
            if key == "yellow":
                v = _ocr_digits(img, region)
                if v is not None and v >= 10000:   # 大型作战凭证不可能小于 1 万
                    out[key] = (v, 0.95)
                continue
            if key in ("oil", "coin"):
                if event_layout:
                    # Full-width OCR often includes MAX values and icons on this layout.
                    box = (858,22,932,64) if key=="coin" else (630,18,735,58)
                    v = _ocr_digits(img, box)
                    if v is not None and v >= 100:
                        out[key]=(v,0.95)
                    else:
                        if bar is None:bar=read_bar(img)
                        fallback=bar[int(key=="coin")]
                        if fallback is not None and fallback>=100:out[key]=(fallback,.90)
                    continue
                # 先用整条顶栏读（最稳）；失败再退回按区域读
                if not (is_main_bar(img) or is_event_bar(img) or is_lobby(img) or is_stage_map(img)):continue
                if bar is None:bar=read_bar(img)
                bar_oil, bar_coin, _g = bar
                fast = {"oil": bar_oil, "coin": bar_coin}.get(key)
                if fast is not None:
                    out[key] = (fast, 0.90)
                    continue
                if not is_main_bar(img):
                    continue
                v = _ocr_digits(img, region, size="")
                if v is not None and v >= 100:
                    out[key] = (v, 0.95)
                continue
            if key == "pt_hold":
                if not is_shop(img):
                    continue                    # 不在活动商店，这个坐标上是别的数字
                # 两种边距均需完整读出同一数字，保留真实的 0，拒绝商品价格与混合文本。
                readings = [ppocr.get().read(img.crop(box)) for box in
                            ((976,162,1056,190),(974,162,1060,192))]
                if any(not re.fullmatch(r"[0-9]{1,7}",text.strip()) or score<.94
                       for text,score in readings):
                    continue
                v = int(readings[0][0])
                if v != int(readings[1][0]):
                    continue
                total = out["pt"][0] if "pt" in out else None
                # 持有量可以是任意值（兑换完剩 0 也正常），只要求不超过总数
                if v is not None and v >= 0 and (total is None or v <= total):
                    out[key] = (v, round(min(score for _,score in readings),3))
                continue
            conf = 0.0
            if key == "yellow":
                r = digit_reader.read_number(img, region, ctx="os", letter=color, threshold=60)
                v = int(r[0]) if r else None
                conf = r[1] if r else 0.0
            elif key == "pt":
                v,conf = read_event_pt(img)
            elif key in ("oil", "coin"):
                r = digit_reader.read_number(img, region, ctx="main", letter=color, threshold=100)
                v = int(r[0]) if r else None
                conf = r[1] if r else 0.0
            else:
                v = read_digits(ocr, img, region, color)
                conf = 0.6 if v is not None else 0.0
        except Exception:
            v, conf = None, 0.0
        if v is not None and v >= 0:
            out[key] = (v, round(float(conf), 3))
    return out


def read_screen(ocr: Ocr, cfg: dict, keys=None) -> Dict[str, tuple]:
    adb, serial = cfg.get("adb"), cfg.get("serial")
    if not (adb and serial):
        return {}
    shot = TMP / "screen_shot.png"
    if not capture(adb, serial, shot):
        return {}
    img = Image.open(shot).convert("RGB")
    return read_from_image(ocr, img, cfg, keys=keys)
