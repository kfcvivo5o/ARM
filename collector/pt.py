"""活动 PT 识别：ADB 连拍几帧 → 裁右上角数字区 → ALAS 自带数字模型 OCR。

为什么连拍：`Combat end.` 之后画面会经过奖励结算→关卡界面的过渡，
单张截图很容易拍到过场/黑屏，所以隔 0.8 秒拍 3 张，再逐张识别，取第一张可信的。
"""
import os
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
REF = (1286.0, 723.0)
CROP_REF = (1215, 105, 1280, 145)      # 只含数字（不含"累计:"和×）
WORKER = ROOT / "tools" / "ocr_worker.py"
TMP = ROOT / "sources"
TMP.mkdir(exist_ok=True)
DATA = ROOT / "data"
DATA.mkdir(exist_ok=True)
DEBUG_LOG = DATA / "pt_debug.log"

# Windows 下不弹出控制台窗口（adb.exe / python.exe 都是控制台程序）
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def _run(cmd, **kw):
    """统一封装：不弹黑框、不抢焦点。"""
    si = None
    if os.name == "nt":
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0          # SW_HIDE
    kw.setdefault("creationflags", _NO_WINDOW)
    if si is not None:
        kw.setdefault("startupinfo", si)
    return subprocess.run(cmd, **kw)


MIN_SEEN = 50          # 低于这个数基本是误识别（PT 至少是几十起步）
GOLD_MIN = 25          # 裁剪区内金色像素下限，低于它说明画面里没有 PT


def _log(msg: str) -> None:
    try:
        with DEBUG_LOG.open("a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")
    except Exception:
        pass


def _capture(adb: str, serial: str, out: Path, timeout: float = 15.0) -> bool:
    try:
        with out.open("wb") as f:
            _run([adb, "-s", serial, "exec-out", "screencap", "-p"],
                 stdout=f, stderr=subprocess.DEVNULL, check=True, timeout=timeout)
        return out.stat().st_size > 10_000
    except Exception as e:  # noqa: BLE001
        _log(f"截图失败: {e}")
        return False


def _crop_to(img_path: Path, out: Path) -> Tuple[bool, int]:
    """裁 PT 数字区并统计金色像素；返回 (是否有信号, 金色像素数)。"""
    import numpy as np
    img = Image.open(img_path).convert("RGB")
    w, h = img.size
    sx, sy = w / REF[0], h / REF[1]
    box = (int(CROP_REF[0] * sx), int(CROP_REF[1] * sy),
           int(CROP_REF[2] * sx), int(CROP_REF[3] * sy))
    crop = img.crop(box)
    crop.save(out)
    a = np.asarray(crop).astype("int16")
    r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    gold = int(((r > 150) & (g > 120) & (b < 140) & ((r - b) > 50)).sum())
    return gold >= GOLD_MIN, gold


def _ocr_many(crops: List[Path], out_dir: Path, alas_py: str, timeout: float = 180.0) -> List[Optional[int]]:
    """一次 worker 进程内识别多张（省掉反复冷启动）。"""
    outs = [out_dir / f"pt_ocr_{i}.txt" for i in range(len(crops))]
    for o in outs:
        if o.exists():
            o.unlink()
    payload = "".join(f"{Path(c).resolve()}\t{Path(o).resolve()}\n" for c, o in zip(crops, outs))
    try:
        _run([alas_py, str(WORKER)], input=payload, text=True, encoding="utf-8",
             timeout=timeout, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:  # noqa: BLE001
        _log(f"OCR 进程失败: {e}")
        return [None] * len(crops)
    results: List[Optional[int]] = []
    for o in outs:
        txt = o.read_text(encoding="utf-8").strip() if o.exists() else ""
        digits = "".join(ch for ch in txt if ch.isdigit())
        results.append(int(digits) if digits else None)
    return results


def read_pt(cfg: dict, delays: Tuple[float, ...] = (0.6, 1.4, 2.4, 3.4)) -> Optional[int]:
    """在 delays 秒后各拍一帧 → 识别；返回第一个可信值（失败 None）。"""
    adb, serial = cfg.get("adb"), cfg.get("serial")
    alas_py = cfg.get("alas_python")
    if not (adb and serial and alas_py and Path(adb).exists()):
        _log(f"配置不全: adb={adb} serial={serial} py={alas_py}")
        return None
    raw = TMP / "pt_raw.png"
    crops: List[Path] = []
    t0 = time.time()
    for i, d in enumerate(delays):
        wait = d - (time.time() - t0)
        if wait > 0:
            time.sleep(wait)
        if not _capture(adb, serial, raw):
            continue
        crop = TMP / f"pt_burst_{i}.png"
        ok, gold = _crop_to(raw, crop)
        _log(f"帧{i} delay={d:.1f}s gold={gold} signal={'Y' if ok else 'N'}")
        if ok:
            crops.append(crop)
    if not crops:
        _log("连拍结束：没有任何一帧含 PT 数字")
        return None
    vals = _ocr_many(crops, TMP, alas_py)
    _log(f"OCR 结果: {vals}")
    for v in vals:
        if v is not None and v >= MIN_SEEN:
            return v
    return None


# Event names identify the ALAS campaign, not its calendar date (reruns).
import re
from .live_state import stamp, classify

EVENT_NAME = re.compile(r"event_[0-9]{8}_[a-zA-Z0-9_]{1,24}")
CAMPAIGN = re.compile(r'Campaign run: event="([^"]+)"|Stage name .*? is from event ["\x27]?(\w+)')
TOTAL = re.compile(r"\|\s*INFO\s*\|\s*\[Event_PT\]\s*(\d{1,7})\s*$")
FRESH = 36 * 3600

def event_mode(cfg):
    if cfg.get("mode") in ("auto","manual","off"):
        return cfg["mode"]
    # Migrate the obsolete switch only for an expired event.
    if cfg.get("show_pt") is False:
        try:
            if datetime.strptime(cfg["end"], "%Y-%m-%d %H:%M") >= datetime.now():
                return "off"
        except (ValueError, KeyError, TypeError):
            return "off"
    return "auto"


class EventTracker:
    """Qt thread owns scope and lifetime. OCR threads only take snapshots."""
    def __init__(self):
        self.key = ("visual", 0)
        self.seen = 0.
        self.context = ""
        self.last_line = 0.

    def restore(self, row, samples):
        if not row:
            return
        try:
            name, epoch = row["event"]
            when = datetime.fromisoformat(row["t"]).timestamp()
            if not isinstance(name, str) or not (name=="visual" or EVENT_NAME.fullmatch(name)):
                return
            if type(epoch) is not int or not 0<=epoch<=when or not 0<=time.time()-when<FRESH:
                return
            self.key, self.seen = (name, epoch), when
            samples.event(self.key)
            samples.record("pt",row["v"],when,"history",save=False)
        except (KeyError,ValueError,TypeError,OverflowError,OSError):
            return

    def expire(self, samples, now):
        if self.seen and now-self.seen >= FRESH:
            self.key, self.seen, self.context = ("visual",int(now)), 0., ""
            samples.event(self.key)

    def feed(self,line,samples,bootstrap=False):
        m = CAMPAIGN.search(line) if "Campaign run:" in line or "Stage name " in line else None
        pt = TOTAL.search(line) if "[Event_PT]" in line else None
        if not m and not pt:
            if any(k in line for k in ("Scheduler:", "Continue task", "[alas]", "Wait until ", "GameStuckError")) and classify(line):
                self.context = ""
            return
        t = stamp(line)
        if not t or t < self.last_line or not -5<=time.time()-t<FRESH:
            return
        self.last_line = t
        if m:
            name = m[1] or m[2]
            self.context = name
            if not EVENT_NAME.fullmatch(name) or t<self.seen:
                return
            if self.key[0]!=name or t-self.seen>=FRESH:
                self.key = (name,int(t))
                samples.event(self.key)
                if not bootstrap:
                    _log(f"[event-pt] campaign={name} new baseline")
            self.seen=t
        elif self.on_map and t>=self.seen:
            self.seen=t
            result=samples.pt_log(int(pt[1]),t,bootstrap)
            if not bootstrap:
                _log(f"[event-pt] campaign={self.key[0]} log={pt[1]} {result} delay={time.time()-t:.2f}s")

    @property
    def on_map(self):
        return bool(self.context and self.context==self.key[0] and self.context!="visual")

