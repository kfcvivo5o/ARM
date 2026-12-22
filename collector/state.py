"""资源状态：只保存"最新已知值 + 时间戳"，并判断是否过期。"""
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, Optional

KEYS = ("oil", "coin", "ap", "ap_total", "yellow", "purple", "pt", "pt_hold")

# 中文名 + 显示顺序
LABELS = {
    "oil": "石油",
    "coin": "物资",
    "ap": "行动力",
    "ap_total": "总行动力",
    "yellow": "黄币",
    "purple": "紫币",
    "pt": "活动PT",
}
ORDER = ["oil", "coin", "ap", "yellow", "purple", "pt"]   # ap_total 并进 ap 那一行，不单独占行


@dataclass
class Value:
    value: Optional[int] = None
    ts: Optional[datetime] = None
    source: str = ""

    def age(self) -> Optional[float]:
        if self.ts is None:
            return None
        return (datetime.now() - self.ts).total_seconds()

    def stale(self, max_age: float) -> bool:
        a = self.age()
        return a is None or a > max_age


class State:
    def __init__(self) -> None:
        self.items: Dict[str, Value] = {k: Value() for k in KEYS}
        self.alas_last_seen: Optional[datetime] = None

    def set(self, key: str, value: int, source: str = "log") -> None:
        if key not in self.items:
            return
        self.items[key].value = int(value)
        self.items[key].ts = datetime.now()
        self.items[key].source = source

    def touch_alas(self) -> None:
        self.alas_last_seen = datetime.now()

    def alas_running(self, timeout: float = 90.0) -> bool:
        if self.alas_last_seen is None:
            return False
        return (datetime.now() - self.alas_last_seen).total_seconds() <= timeout

    def get(self, key: str) -> Optional[int]:
        return self.items[key].value

    def fmt(self, key: str) -> str:
        v = self.items[key]
        if v.value is None:
            return "--"
        return f"{v.value:,}"
