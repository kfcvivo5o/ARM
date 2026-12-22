"""根据 ALAS 当前任务 + 日志行，决定这一刻该抓哪些资源。"""
import json
import re
import unicodedata
from pathlib import Path

try:
    ZONES = json.loads((Path(__file__).resolve().parents[1]/"data/os_zones.json").read_text("utf-8-sig"))
except (OSError, ValueError):
    ZONES = {}

OS_SCENES = {"OpsiDaily":"大世界每日", "OpsiMeowfficerFarming":"短猫",
             "OpsiExplore":"大世界开荒", "OpsiHazard1Leveling":"侵蚀一",
             "OpsiObscure":"隐藏海域", "OpsiAbyssal":"深渊海域",
             "OpsiStronghold":"塞壬要塞"}
_SUFFIX = re.compile(r"(安全|普通|深渊|隐秘|隐藏|隱秘|隱藏)海[域城址]?$|塞壬要塞?$|每月开荒$")


def zone_name(text):
    """画面和 MAP_NAME 共用同一张表。白名单允许无后缀且不含‘海’的普通地图。"""
    s = unicodedata.normalize("NFKC",text or "").upper()
    s = re.sub(r"[\s·,。.，:—_–−\-]+","",s).replace("海城","海域").replace("海址","海域")
    suffix = _SUFFIX.search(s)
    if not suffix:
        return s if s in ZONES else ""
    base = s[:suffix.start()]
    kind = suffix[0]
    if kind.startswith("塞壬"): kind="塞壬要塞"
    elif kind=="每月开荒": kind="普通海域"
    elif kind.startswith(("隐","隱")): kind="隐藏海域"
    else: kind=kind[:2]+"海域"
    if base and base not in ZONES:
        return ""
    return (base+"-" if base else "")+kind


def zone_status(zone, task):
    """只接受正在运行的任务。特殊海域优先，手动查看时不虚构任务。"""
    name = zone_name(zone)
    base, _, kind = name.partition("-")
    kind = kind or (name if name not in ZONES else "")
    if kind in ("深渊海域","隐藏海域","塞壬要塞"):
        return kind
    if not name:
        return OS_SCENES.get(task,"大世界")
    info = ZONES.get(base,{})
    if info.get("kind")=="港口":
        return "港口"
    if kind!="安全海域":
        return "大世界开荒"
    level = info.get("hazard")
    if task=="OpsiDaily":
        return "大世界每日"
    if level==1:
        return "侵蚀一"
    if level in (3,5) and task=="OpsiMeowfficerFarming":
        return "短猫"
    if level in (2,4,6) and task.startswith("Opsi"):
        return "大世界每日"
    if isinstance(level,int) and 1<=level<=7:
        return "侵蚀"+"一二三四五六七"[level-1]
    return OS_SCENES.get(task,"安全海域")

OS_TASKS = ("OpsiDaily", "OpsiExplore", "OpsiHazard1Leveling", "OpsiMeowfficerFarming", "OpsiObscure",
            "OpsiStronghold", "OpsiAbyssal", "OpsiAshBeacon")
EVENT_TASKS = ("Event", "EventSp", "EventA", "EventB", "EventC", "EventD")
HOME_TASKS = ("Commission", "Reward", "Daily", "Research", "Tactical", "Exercise",
              "Guild", "Dorm", "Meowfficer", "Freebies")


OS_ACTIONS = ("Combat end.", "[Solved_map_event]", "Auto search combat loading")


def decide(task: str, line: str, in_event_map: bool = False, in_os: bool = False) -> set:
    """返回这次日志行应该刷新哪些资源（空集合 = 不动）。

    in_event_map: 当前打的是活动关卡（比如 GemsFarming 跑 event stage t4），
    这时战斗结束也能看到活动 PT。
    """
    keys = set()

    # 回到主界面 / 任务结束：石油、物资（顶栏）
    if "Page switch:" in line and "-> page_main" in line:
        keys |= {"oil", "coin"}
    if "Scheduler: End task" in line:
        keys |= {"oil", "coin"}

    # 活动图（含活动图上的低耗/紧急委托）：战斗结束读 PT + 顶栏石油/物资
    if in_event_map and "Combat end." in line:
        keys |= {"pt", "oil", "coin"}

    # 活动任务：战斗结束 / 任务刚启动 / 切进活动关卡界面 都读 PT
    if task in EVENT_TASKS:
        if "Combat end." in line:
            keys |= {"pt", "oil", "coin"}
        if "Start task" in line or "Continue task" in line:
            keys |= {"pt"}
        if "Page switch:" in line and ("-> page_event" in line or "-> page_campaign" in line
                                       or "-> page_sp" in line):
            keys |= {"pt"}

    # 在大型作战界面里：每次行动（战斗结束 / 地图事件 / 自律加载）后读黄币
    if in_os and any(a in line for a in OS_ACTIONS):
        keys |= {"yellow"}

    # 大世界任务：同上（即使页面标记没跟上也兜底）
    if task in OS_TASKS:
        if any(a in line for a in OS_ACTIONS):
            keys |= {"yellow"}

    return keys


def task_kind(task: str) -> str:
    if task in EVENT_TASKS:
        return "event"
    if task in OS_TASKS:
        return "os"
    if task in HOME_TASKS:
        return "home"
    return "other"
