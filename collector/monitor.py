"""Bootstrap only task context. Old log entries never count as new events."""
from .live_state import Runtime,Follower,stamp,classify
import re
from collections import deque
KEY=re.compile(rb'\[AdbDevice\]|\[PackageName\]|\[alas\]|Scheduler:|Continue task|Wait until |Page switch:|Campaign run:|GameStuckError|\[MAP_NAME ')
def seed(path,offset,runtime,on_ap=None,on_event=None):
    if not path:return []
    latest={}
    runtime.path=path
    last=None
    recent_ap=deque(maxlen=8)
    try:
        with path.open('rb') as f:
            while f.tell()<offset:
                raw=f.readline()
                if not raw or not raw.endswith(b'\n') or f.tell()>offset:break
                if raw[:2]==b"20":last=raw
                if on_ap is not None and b"Action points: " in raw:
                    recent_ap.append(raw)
                if on_event is not None and any(tag in raw for tag in
                        (b"Campaign run:",b"Stage name ",b"[Event_PT]",b"Scheduler:",
                         b"Continue task",b"Wait until ",b"[alas]",b"GameStuckError")):
                    on_event(raw.decode("utf8","replace").strip())
                m=KEY.search(raw)
                if not m:continue
                line=raw.decode('utf8','replace').strip()
                if runtime.feed(line):
                    if m[0] == b'Campaign run:':
                        latest['stage'] = line
                    elif m[0] == b'Page switch:':
                        latest['page'] = line
                        if re.search(r'Page switch: page_(?:campaign|event|sp) -> (?!page_(?:campaign|event|sp)\b)', line):
                            latest.pop('stage',None)
                    elif m[0] == b'[MAP_NAME ':
                        latest['map'] = line
                    elif classify(line):
                        latest.clear()
                        latest['status'] = line
    except OSError:return []
    if last:runtime.feed(last.decode("utf8","replace").strip())
    for raw in recent_ap:
        on_ap(raw.decode("utf8","replace"))
    return sorted(latest.values(), key=lambda row: row[:23])

