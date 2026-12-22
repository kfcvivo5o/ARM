"""从 ALAS 日志实时提取资源读数。

已确认的日志格式（2026-10 实测）：
  [OCR_OIL 0.05s] 11456                        → 石油
  [OCR_COIN 0.04s] 2111                        → 物资
  Action points: 156(1746), oil: 4870          → 行动力(当前,总) + 石油
  [SHOP_YELLOW_COINS 0.06s] 110712             → 黄币（作战补给凭证）
  [SHOP_PURPLE_COINS 0.06s] 5331               → 紫币
"""
import re
from datetime import datetime
from pathlib import Path
from typing import Iterator, List, Optional, Tuple

TS = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3}) \| ")
RE_OIL = re.compile(r"\[OCR_OIL [\d.]+s\] (\d+)")
RE_COIN = re.compile(r"\[OCR_COIN [\d.]+s\] (\d+)")
RE_AP = re.compile(r"Action points: (\d+)\((\d+)\)")
AP_MAX = 999  # Three-digit recognition range, not the natural regen cap.


class ApLogCheck:
    """ALAS retries values above 600. Require the same pair on two distinct reads."""
    def __init__(self):
        self.previous = None

    def accept(self, current, total, t):
        if (not t or not 0 <= current <= AP_MAX or not current <= total <= 1000000
                or (total - current) % 10):
            self.previous = None
            return False
        prior = self.previous
        self.previous = (current, total, t)
        return current <= 600 or bool(prior and prior[:2] == (current, total)
                                      and 0 < t - prior[2] <= 3)

RE_YELLOW = re.compile(r"\[SHOP_YELLOW_COINS [\d.]+s\] (\d+)")
RE_PURPLE = re.compile(r"\[SHOP_PURPLE_COINS [\d.]+s\] (\d+)")


def parse_line(line: str) -> List[Tuple[str, int]]:
    """一行日志 → [(资源键, 数值), ...]"""
    out: List[Tuple[str, int]] = []
    if m := RE_OIL.search(line):
        out.append(("oil", int(m.group(1))))
    if m := RE_AP.search(line):
        cur,total=map(int,m.groups())
        if 0<=cur<=AP_MAX and cur<=total<=1000000:
            out.extend([("ap",cur),("ap_total",total)])
        if oil:=re.match(r", oil: (\d{1,5})\b",line[m.end():]):
            out.append(("oil",int(oil[1])))
    if m := RE_COIN.search(line):
        out.append(("coin", int(m.group(1))))
    if m := RE_YELLOW.search(line):
        out.append(("yellow", int(m.group(1))))
    if m := RE_PURPLE.search(line):
        out.append(("purple", int(m.group(1))))
    return out


from .live_state import Follower as LogTailer
