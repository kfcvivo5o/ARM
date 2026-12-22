"""资源历史：读数追加到 data/history.jsonl，供"显示曲线"使用。

行格式：{"t": "2026-10-28 00:01:02", "k": "oil", "v": 1583}
"""
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Tuple

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
DATA.mkdir(exist_ok=True)
HIST = DATA / "history.jsonl"

TS = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3}) \| ")


def append(ts: datetime, key: str, value: int, *, current_ap=None, event=None) -> None:
    row = {"t": ts.strftime("%Y-%m-%d %H:%M:%S"), "k": key, "v": int(value)}
    if key in ("pt","pt_hold") and event is not None:
        row["event"] = event
    if key == "ap_total" and current_ap is not None:
        row["current_ap"] = int(current_ap)
    with HIST.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _read_all() -> List[dict]:
    if not HIST.exists():
        return []
    out = []
    with HIST.open("r", encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                out.append(json.loads(line))
            except Exception:
                continue
    return out


def load(key: str, hours: float = 24.0, limit: int = 50000) -> List[Tuple[datetime, int]]:
    cutoff = datetime.now().timestamp() - hours * 3600
    out: List[Tuple[datetime, int]] = []
    for d in _read_all():
        if d.get("k") != key:
            continue
        try:
            t = datetime.strptime(d["t"], "%Y-%m-%d %H:%M:%S")
            v = int(d["v"])
        except Exception:
            continue
        if t.timestamp() >= cutoff:
            out.append((t, v))
    out.sort()
    return out[-limit:]


def backfill_from_log(log_dir: Path, days: int = 3) -> int:
    """把日志里已有的读数回填进 history（按 (时间, key) 去重，可重复执行）。"""
    from .log_tail import ApLogCheck

    files = sorted(Path(log_dir).glob("*_alas.txt"))[-max(1, days):]
    existing = {(d.get("t"), d.get("k")) for d in _read_all()}
    added = 0
    with HIST.open("a", encoding="utf-8") as out:
        for p in files:
            ap_check = ApLogCheck()
            ts = None
            buf: List[str] = []
            for raw in p.open("r", encoding="utf-8", errors="replace"):
                line = raw.rstrip("\n")
                m = TS.match(line)
                if m:
                    if ts and buf:
                        added += _emit(out, existing, ts, " ".join(buf), ap_check)
                    ts, buf = m.group(1)[:19], [line]
                elif ts:
                    buf.append(line.strip())
            if ts and buf:
                added += _emit(out, existing, ts, " ".join(buf), ap_check)
    return added


def _emit(out, existing: set, ts: str, text: str, ap_check) -> int:
    from .log_tail import parse_line
    from .live_state import stamp

    n = 0
    data = dict(parse_line(text))
    if "ap" in data and not ap_check.accept(data["ap"],data["ap_total"],stamp(text)):
        del data["ap"], data["ap_total"]
    for k, v in data.items():
        if (ts, k) in existing:
            continue
        existing.add((ts, k))
        row = {"t": ts, "k": k, "v": int(v)}
        if k == "ap_total":
            row["current_ap"] = data["ap"]
        out.write(json.dumps(row, ensure_ascii=False) + "\n")
        n += 1
    return n
