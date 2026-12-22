"""ARM · 入口

两种入口，任选其一：
1. **桌面宠物**（默认开启）：可拖动的置顶小人，左键点一下 → 头上弹出资源气泡；
   右键 → 显示曲线 / 设置 / 刷新 / 退出；拖动后位置会被记住。
2. **系统托盘**：右键菜单与桌宠共用。通知区不可用时，改用任务栏恢复。

数据：ALAS 日志（石油/物资/行动力/黄币/紫币）+ 活动 PT 画面识别。
"""
import json
import re
import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QThread, QTimer, Signal, Qt
from PySide6.QtWidgets import QApplication, QMenu

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from collector import history                             # noqa: E402
from collector import pt as pt_reader                     # noqa: E402
from collector import schedule                            # noqa: E402
from collector import screen as screen_reader              # noqa: E402
import time                                                # noqa: E402
from collector.ocr import Ocr                             # noqa: E402
from collector.log_tail import LogTailer, parse_line       # noqa: E402
from collector.state import ORDER, State                   # noqa: E402
from ui.bubble import Bubble                              # noqa: E402
from ui.curves import CurvesWindow                        # noqa: E402
from ui import fullscreen                                 # noqa: E402
from ui.icons import load_icons, EventBadge, badge_pixels  # noqa: E402
from ui.pet import Pet                                    # noqa: E402
from ui.settings_dialog import SettingsDialog
from ui.appearance import selected, resolve, atomic_save
from ui.timeline_dialog import TimelineDialog             # noqa: E402
from ui.tray import Tray, custom_image                    # noqa: E402

CFG_PATH = ROOT / "config.json"

import threading,queue
from collector.live_state import Runtime,stamp,classify
from collector.monitor import seed
from collector.event_stage import EventStage
from collector import labels
from collector.samples import Samples, AP_CAP, RESTING

VALIDATED = {"pt", "pt_hold", "yellow", "oil", "coin", "ap"}   # 已经验证过、可以写进界面的键
STATE_PATH = ROOT / "data" / "ui_state.json"
ICON_DIR = STATE_PATH.parent / "tray-icons"
COIN_ICON = ICON_DIR / "gold.png"


def load_cfg() -> dict:
    if not CFG_PATH.exists():
        from shutil import copyfile
        copyfile(ROOT/"config.example.json", CFG_PATH)
    return json.loads(CFG_PATH.read_text(encoding="utf-8-sig"))


def load_ui_state() -> dict:
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_ui_state(d: dict) -> None:
    atomic_save(STATE_PATH, json.dumps(d, ensure_ascii=False, indent=2).encode("utf-8"))


def icon_path(key):
    # Existing installations may still point to the original absolute path.
    return str(ROOT / key) if isinstance(key, str) and key else ""


class PtSignals(QObject):
    done = Signal(object)


class PtWorker:
    """在普通线程里跑 PT 识别；无论成功失败都会回调，避免状态卡死。"""

    def __init__(self) -> None:
        self.signals = PtSignals()

    def run(self, cfg: dict) -> None:
        try:
            value = pt_reader.read_pt(cfg.get("pt_ocr", {}))
        except Exception as e:  # noqa: BLE001
            print("PT 识别异常:", e, flush=True)
            value = None
        self.signals.done.emit(value)


class App(QObject):
    def __init__(self) -> None:
        super().__init__()
        self.cfg = load_cfg()
        # First run needs no third-party art or game files.
        from ui.icons import _placeholder
        from PySide6.QtGui import QColor
        for key, label, color in (("normal", "航", "#17617D"), ("active", "航", "#B06925")):
            target = ROOT / "assets" / "pet" / ("pet_" + key + ".png")
            if not target.exists():
                target.parent.mkdir(parents=True,exist_ok=True)
                _placeholder(label, QColor(color)).save(str(target))
        self.ui_state = load_ui_state()
        self.state = State()
        self.runtime=Runtime(self.cfg["log_dir"])
        self.samples=Samples(self.state,history.append)
        self.inbox=queue.SimpleQueue()
        self.requested=set()
        self.screen_lock=threading.Lock()
        self.pt_scope=pt_reader.EventTracker()
        self.last_pt_agreement=None
        self.pt_mode=pt_reader.event_mode(self.cfg.get("event",{}))
        self.warm_from_history()
        self.status="未知"
        self.tail = LogTailer(Path(self.cfg["log_dir"]))
        self.icons = load_icons(ROOT / "assets" / "icons")
        self.pt_badge = EventBadge(ROOT / "data" / "pt_badge.json", self.icons)
        self.pt_badge.select(self.event_key())
        if self.pt_badge.current is not None:
            pt_reader._log(f"[event-pt] campaign={self.event_key()[0]} badge loaded")
        from ui.bubble import set_theme as _set_theme
        _set_theme(self.cfg.get("theme", "light"))
        self.bubble = Bubble()
        self.curves_win = None
        self.timeline_win = None
        self.settings_win = None
        self.pt_busy = False
        self.last_pt_try = 0.0
        self.event_task = False
        self.current_task = ""
        self.in_event_map = False
        self.current_page = ""
        self.current_stage = ""
        self.in_os = False
        self._yellow_at_combat = None    # 战斗前的黄币，用来算单场收益
        self._os_zone = None             # 大世界当前海域名（画面读出来的）
        self._last_bg_read = 0.0         # 上次后台抓帧时间（ALAS 在跑时降频用）
        self._os_zone_ts = 0.0           # 上次读到海域名的时刻
        self._page_kind = ""             # 仅凭画面判断的界面类型
        self._page_pending = ""          # 待确认的界面类型
        self._stage_reader = EventStage()
        self._log_zone = None
        self._gain_log = ROOT / "data" / "opsi_gain.log"
        # 箱子折算只认弹窗读到箱子数量或日志里当前值比持有量大两种情况，
        # 启动时一律从 0 开始，避免把历史上的错误差值当成箱子
        self.ocr = None
        self.last_screen_try = 0.0
        self.screen_busy = False

        # ---- 菜单（托盘与宠物共用）----
        self.menu = QMenu()
        self.menu.addAction("查看日志", self.on_timeline)
        self.menu.addAction("显示曲线", self.on_curves)
        self.action_size = self.menu.addAction("修改大小", self.on_edit_size)
        self.menu.addSeparator()
        self.menu.addAction("重启程序", self.on_restart)
        self.menu.addAction("设置", self.on_settings)
        self.menu.addSeparator()
        self.menu.addAction("刷新", self.on_refresh)
        self.menu.addSeparator()
        self.action_restore = self.menu.addAction("找回悬浮窗", self.show_pet)
        self.action_pet = self.menu.addAction("最小化", self.toggle_pet_visible)
        self.menu.addSeparator()
        self.menu.addAction("退出", QApplication.instance().quit)

        self.appearance=selected(self.cfg,self.ui_state.get("tray_icon"))
        self.tray = Tray(self.menu, resolve("tray_icon",self.appearance["tray_icon"]))
        self.tray.toggled.connect(self.on_tray_click)
        self.tray.recovery.restore.connect(self.show_pet)
        self.tray.availability.connect(self.sync_entry)
        self.tray.availability.connect(self.log_tray_status)
        self.log_tray_status()

        # ---- 桌面宠物（主入口）----
        self.pet = None
        self.pet_hidden = False
        pet_cfg = self.cfg.get("pet", {})
        if pet_cfg.get("enabled", True):
            size = int(self.ui_state.get("pet_size") or pet_cfg.get("size", 128))
            size = max(64, min(512, size))
            self.pet = Pet(*self.pet_images(),size=size)
            pos = self.ui_state.get("pet")
            if pos:
                self.pet.move(int(pos[0]), int(pos[1]))
            else:
                scr = QApplication.primaryScreen().availableGeometry()
                self.pet.move(scr.right() - size - 40, scr.bottom() - size - 40)
            self.pet.clicked.connect(self.on_pet_click)
            self.pet.resized.connect(self.on_pet_resized)
            self.pet.moved.connect(self.on_pet_moved)
            self.pet.dragging.connect(lambda _x, _y: self.bubble.follow(self._anchor()))
            self.pet.menu_requested.connect(lambda p: self.menu.popup(p))
            self.pet_hidden = bool(self.ui_state.get("pet_hidden", False))
            if self.pet_hidden:
                # 最小化到托盘时，托盘图标用"唤醒后"的图
                self.action_pet.setText("显示宠物")
                self.tray.set_active(True)
        for overlay in (self.pet,self.bubble):
            if overlay is not None:
                overlay.setWindowFlag(Qt.WindowDoesNotAcceptFocus, True)
        if self.pet is not None and not self.pet_hidden:
            self.pet.show()

        from ui.update_control import UpdateControl
        self.updates=UpdateControl(self,ROOT)
        self._stop_watch = False
        import threading as _threading
        self.watch_thread = _threading.Thread(target=self.watch_loop, daemon=True)
        self.poll_log()
        self.watch_thread.start()
        # 气泡跟随宠物：定时检查宠物位置，变了就把气泡挪过去（比依赖拖动事件更稳）
        self._last_anchor = None
        self.follow_timer = QTimer(self)
        self.follow_timer.timeout.connect(self.follow_pet)
        self.follow_timer.start(150)

        self._fs_active = False
        self.ensure_on_screen()
        self.sync_entry()
        self.fs_timer = QTimer(self)
        self.fs_timer.timeout.connect(self.check_fullscreen)
        self.fs_timer.start(1000)

        self.restore_timer = QTimer(self)
        self.restore_timer.timeout.connect(self.poll_restore)
        self.restore_timer.start(600)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(max(150,min(350,int(self.cfg.get("poll_ms", 1500)))))

        self.slow = QTimer(self)
        self.slow.timeout.connect(self.slow_tick)
        self.slow.start(60000)

        # 活动任务期间/ALAS 停跑时：每 8 秒试一次 PT（单帧+金色预检，很便宜）
        self.pt_timer = QTimer(self)
        self.pt_timer.timeout.connect(self.pt_tick)
        self.pt_timer.start(8000)

        # 每 15 秒读一次大世界货币（黄币），不受任务限制
        self.yellow_timer = QTimer(self)
        self.yellow_timer.timeout.connect(self.screen_tick)
        self.yellow_timer.start(15000)

        self.refresh()

    # ---------------- 采集 ----------------
    def poll_log(self):
        lines=self.tail.poll()
        if self.tail.changed:
            self._log_zone=None
            self.current_task=self.current_page=self.current_stage=""
            self.in_os=self.event_task=self.in_event_map=False
            self.pt_scope.context=""
            self.runtime.reset()
            self.runtime.path=self.tail.path
            if self.tail.initial:
                self.drain(seed(self.tail.path,self.tail.offset,self.runtime,on_ap=self.samples.seed_ap,
                                on_event=lambda row:self.update_event(row,True)),bootstrap=True)
        self.drain(lines)
        self.status=self.runtime.state()

    def update_event(self,line,bootstrap=False):
        if self.pt_enabled():
            self.pt_scope.feed(line,self.samples,bootstrap)

    def drain(self,lines,bootstrap=False):
        for line in lines:
            if not bootstrap:
                if not self.runtime.feed(line):continue
                self.update_event(line)
                self.samples.log(dict(parse_line(line)),stamp(line))
            if classify(line) in ("idle","paused","wait","stopped"):
                self._log_zone=None
                self.current_page=self.current_task=self.current_stage=""
                self.in_os=False
                self.event_task=self.in_event_map=False
            # 深渊/信标战斗：记录每场黄币收益
            if "Combat end." in line and self.current_task in ("OpsiAshBeacon", "OpsiAbyssal"):
                now_y = self.state.get("yellow")
                if now_y is not None and self._yellow_at_combat is not None:
                    gain = now_y - self._yellow_at_combat
                    with self._gain_log.open("a", encoding="utf-8") as f:
                        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}\t{self.current_task}\t{gain}\n")
                    pt_reader._log(f"[gain] {self.current_task} 本场黄币 {gain:+d}")
                self._yellow_at_combat = now_y
            if bootstrap and self.runtime.kind!="run":continue
            # 当前任务（ALAS 日志里的 `TaskName`）
            if "Scheduler: Start task" in line or "Continue task" in line:
                m = re.search(r"(?:Start task|Continue task) `([A-Za-z][A-Za-z0-9_]*)", line)
                if m:
                    self._log_zone=None
                    if "Scheduler: Start task" in line or self.current_task != m.group(1):
                        self.current_page = ""
                        self.in_os = False
                    self.current_stage = ""
                    self.current_task = m.group(1)
                self.event_task = self.current_task in schedule.EVENT_TASKS
            if "[MAP_NAME " in line and self.current_task.startswith("Opsi"):
                match=re.search(r"\[MAP_NAME [^\]]+\]\s*(.+)$",line)
                if match:
                    name=schedule.zone_name(match[1])
                    self._log_zone=(stamp(line),name) if name else None
            # 当前页面
            if "Page switch:" in line:
                parts = line.split("Page switch:")
                if len(parts) > 1:
                    arrow = parts[1].split("->")
                    if len(arrow) > 1:
                        target = arrow[-1].strip().split()
                        page = target[0] if target else ""
                        # A run may be announced before navigation via home. Clear it on exit.
                        if self.current_page in labels.MAP_PAGES and page not in labels.MAP_PAGES:
                            self.current_stage = ""
                        self.current_page = page
            if "Campaign run:" in line:
                self.current_stage = labels.campaign_code(line)
                if self.current_stage and self.current_page not in labels.MAP_PAGES:
                    self.current_page = ""
                    self.in_os = False
            # 是否在大型作战界面
            if "Page switch:" in line:
                if "-> page_os" in line:
                    self.in_os = True
                elif "-> page_" in line and "-> page_os" not in line:
                    self.in_os = False
                    self._log_zone=None
            # 当前打的是不是活动关卡（GemsFarming/Event 跑在 event_* 上）
            if "Campaign run:" in line:
                self.in_event_map = self.pt_scope.on_map
            if "Page switch:" in line and "-> page_" in line:
                page = line.split("->")[-1].strip()
                if not (page.startswith("page_campaign") or page.startswith("page_event")
                        or page.startswith("page_sp")):
                    self.in_event_map = False
            if "Stage name" in line and " is from event " in line:
                self.in_event_map = self.pt_scope.on_map
            # 按任务类型决定这一刻要不要读屏
            keys = schedule.decide(self.current_task, line, self.in_event_map, self.in_os)
            if not bootstrap and self.pt_scope.on_map and ("Campaign run:" in line or
                    "Stage name " in line or "[Event_PT]" in line or "Combat end." in line):
                keys.add("pt")
            if keys and not bootstrap and time.time()-self.runtime.last<5:
                self.trigger_screen(keys)

    def trigger_pt(self):
        self.trigger_screen({"pt"})

    def trigger_screen(self,keys):
        # Coalesce requests with the single frame consumer. Never race OCR temp files.
        keys=set(keys)
        if not self.pt_enabled():keys-={"pt","pt_hold"}
        if keys:
            with self.screen_lock:self.requested.update(keys)

    def watch_loop(self):
        """画面一变化就抓一次（主界面除外，那里舰娘动画一直在动）。"""
        prev = None
        popup_key, popup_count, popup_read = None, 0, 0.
        ap_followups = 0
        pt_followups = 0
        last_pt = None
        last_shop_bar = None
        last_pt_marker = None
        last_ap = None
        last_read = 0.0
        cfg = self.cfg.get("pt_ocr", {})
        adb, serial = cfg.get("adb"), cfg.get("serial")
        if not (adb and serial):
            return
        while not self._stop_watch:
            try:
                # 任务运行时降低常规采集频率。请求、投票、短时补采跳过限频。
                with self.screen_lock:requested=bool(self.requested)
                retry=requested or self.samples.confirming() or ap_followups > 0 or pt_followups > 0 or self._stage_reader.need_more
                throttled = not retry and self.status=="运行中" and not self._os_zone
                if throttled and (time.time() - self._last_bg_read < 3.0):
                    time.sleep(1.0)
                    continue
                captured=time.time()
                event=self.event_key()
                img = screen_reader.capture_raw(adb, serial)
                if img is None:
                    time.sleep(1.0)
                    continue
                # Check before the static-frame throttle or any background resource reads.
                if screen_reader.is_ap_popup(img):
                    last_pt_marker = None
                    self._stage_reader.clear()
                    pt_followups, last_pt = 0, None
                    ap_followups = 0
                    last_ap = None
                    # Always check a fresh frame. After the voting window, spare the OCR
                    # worker on unchanged digits. A changed count forces immediate re-read.
                    key = tuple(img.crop(b).tobytes() for b in
                                [screen_reader.AP_POPUP_BOX, *screen_reader.AP_BOX_REGIONS])
                    if key != popup_key:
                        popup_count = 0
                    if popup_count >= 3 and captured - popup_read < 15:
                        time.sleep(.5)
                        continue
                    values = screen_reader.read_from_image(self.ocr, img, cfg, keys={"ap"})
                    popup_key, popup_read = key, captured
                    if values.get("ap", (None, None, None))[2] is not None:
                        popup_count += 1
                    else:
                        popup_count = 0
                    if popup_count == 2 and not self._stop_watch:
                        pt_reader._log(f"[ap-popup] 当前 {values['ap'][0]}，箱子折算 {values['ap'][2]}")
                    self.inbox.put((captured, values, {"ap"}, "行动力补给", event))
                    self._page_pending = self._page_kind = "行动力补给"
                    prev = None
                    self._last_bg_read = 0
                    time.sleep(.25 if popup_count in (1,2) else .6)
                    continue
                if self._page_kind == "行动力补给":
                    self._page_pending = self._page_kind = ""
                    popup_key, popup_count = None, 0
                h = screen_reader.frame_hash(img)
                d = screen_reader.frame_diff(prev, h)
                # 只有持有量的几位数字变化时，全屏差值可能低于静止阈值。
                shop_changed = (last_shop_bar is not None and
                                img.crop((974,162,1060,192)).tobytes()!=last_shop_bar)
                marker = screen_reader.pt_marker(img) if self.pt_enabled() else None
                pt_changed = marker is not None and marker != last_pt_marker
                last_pt_marker = marker
                # 画面完全没变化时不必重新识别，直接等下一轮（省 CPU）
                if not retry and not shop_changed and not pt_changed and prev is not None and d < 1.0 and (time.time() - last_read) < 5.0:
                    prev = h
                    time.sleep(1.0)
                    continue

                # 顶栏资源（石油/物资/黄币/PT持有量）只在画面基本静止时读。
                # 战斗中山呼海啸的动画会把顶栏盖住，读到的就是别的数字。
                still = prev is None or d < 6.0
                if True:   # 每轮都读，靠多数表决筛错
                    if self.ocr is None:
                        self.ocr = Ocr(cfg.get("alas_python", ""))
                    with self.screen_lock:
                        wanted=self.requested
                        self.requested=set()
                    keys=set()
                    kind=""
                    # 大世界判断改成看画面左上角的海域名，不再依赖 ALAS 日志页面
                    # 读到就更新，读不到（离开大世界）就清空
                    try:
                        kind = screen_reader.page_type(img)
                        # 连续两帧一致才切换，避免结算/战斗瞬间闪烁导致状态乱跳
                        confirmed = bool(kind and kind == self._page_pending)
                        if confirmed and kind != self._page_kind:
                            self._page_kind = kind
                            pt_reader._log(f"[page] 画面判断: {kind}")
                        if confirmed and kind in ("主界面","活动商店","关卡地图"):
                            self._os_zone = self._log_zone = None
                        self._page_pending = kind or ""
                    except Exception as exc:
                        pt_reader._log(f"[page] 判断异常 {exc}")
                    # Even with ALAS stopped, allow a labelled stage screenshot to start a session.
                    if (self.pt_enabled() and not self.pt_scope.context.startswith("war_archives")
                            and (kind=="关卡地图" or self.pt_scope.on_map or self.event_task
                                 or pt_followups or "pt" in wanted or self.pt_mode=="manual")):
                        keys.add("pt")
                    # 石油/物资：靠画面判断，不再依赖 ALAS 日志的页面名
                    if still and kind in ("主界面", "关卡地图"):
                        keys.update({"oil", "coin"})
                    zone = kind[4:] if kind and kind.startswith("大世界 ") else None
                    if zone and kind == self._page_kind:
                        self._os_zone = zone
                        self._os_zone_ts = captured
                    elif self._os_zone and (time.time() - self._os_zone_ts) > 90:
                        self._os_zone = None    # 90 秒都读不到，才算真的离开大世界
                    # 地图动画改变整帧差值，但顶栏可读。海域锚点与多帧投票仍须通过。
                    if zone:
                        keys.update({"yellow", "ap"})
                    # 只有活动商店能更新本期持有量。
                    last_shop_bar = None
                    if kind=="活动商店" and self.pt_visible():
                        keys.add("pt_hold")
                        last_shop_bar = img.crop((974,162,1060,192)).tobytes()
                    if still and wanted & {"oil","coin"}:keys.update({"oil","coin"})

                    vals = screen_reader.read_from_image(self.ocr, img, cfg, keys=keys)
                    # Bound the retry burst on transitions. No separate capture loop.
                    if "pt" in vals or "pt_hold" in vals:
                        field="pt_hold" if "pt_hold" in vals else "pt"
                        candidate=(event,field,vals[field][0])
                        pt_followups=2 if candidate!=last_pt else max(0,pt_followups-1)
                        last_pt=candidate
                    else:
                        last_pt=None
                        pt_followups=2 if "pt" in wanted else max(0,pt_followups-1)
                    if zone and "ap" in vals:
                        ap_value = vals["ap"][0]
                        if ap_value != last_ap:
                            ap_followups = 2
                        else:
                            ap_followups = max(0, ap_followups - 1)
                        last_ap = ap_value
                    else:
                        last_ap = None
                        ap_followups = 0
                    last_read = time.time()
                    self._last_bg_read = last_read
                    badge = badge_pixels(img) if kind=="关卡地图" and "pt" in vals else None
                    self.inbox.put((captured,vals,keys,kind,event,badge))
                    # Read only the existing frame after queuing resource updates.
                    try:
                        old_scene=self._stage_reader.scene
                        self._stage_reader.watch(img,kind,captured,"pt" in vals,
                            self.pt_scope.context.startswith("war_archives") and self.alas_alive())
                        scene=self._stage_reader.scene
                        if scene and scene!=old_scene:
                            pt_reader._log(f"[stage] {scene}")
                    except Exception as exc:
                        self._stage_reader.clear()
                        pt_reader._log(f"[stage] error {type(exc).__name__}")
                    if vals and set(vals)!={"pt"}:
                        pt_reader._log(f"[watch] d={d:.1f} page={self.current_page} -> {vals}")

                prev = h
                time.sleep(.18 if ap_followups or pt_followups or self._stage_reader.need_more else 1.0)
            except Exception as e:  # noqa: BLE001
                pt_reader._log(f"[watch] 异常 {e}")
                time.sleep(1.0)

    def screen_tick(self):
        # 物资、石油、黄币、PT持有量都要按页面判断，统一交给 watch 决定
        if self.in_os or self._os_zone:self.trigger_screen({"yellow","ap"})

    def pt_tick(self):
        if self.pt_visible() and (self.pt_scope.on_map or self.event_task or not self.alas_alive()):
            self.trigger_screen({"pt"})

    def slow_tick(self):
        if self.pt_busy and datetime.now().timestamp() - self.last_pt_try > 120:
            self.pt_busy = False          # 看门狗
        # ALAS 停跑 → 自己抓；Event 任务进行中 → 也定期抓（关卡界面随时可能露出来）
        if self.pt_visible() and ((not self.alas_alive()) or self.event_task):
            self.trigger_pt()

    # ---------------- UI ----------------
    def pt_enabled(self):
        if self.pt_mode!="manual":
            return self.pt_mode=="auto"
        end=self.cfg.get("event",{}).get("end")
        if not end:return True
        try:return datetime.now()<=datetime.strptime(end,"%Y-%m-%d %H:%M")
        except (TypeError,ValueError):return False

    def pt_visible(self):
        return self.pt_enabled() and (self.pt_mode=="manual" or bool(self.pt_scope.seen))

    def event_key(self):
        return self.pt_scope.key

    def warm_from_history(self):
        self.samples.warm(ROOT/"data"/"history.jsonl")
        if self.pt_enabled():
            self.pt_scope.restore(self.samples.pt_history,self.samples)
        self.samples.event(self.event_key())

    @staticmethod
    def _recovery_hint(ap, now):
        if ap.current is None:
            return ""
        if ap.current >= AP_CAP:
            if ap.projected:
                return "预计已回满"
            return "已达恢复上限" if ap.current == AP_CAP else "超过恢复上限"
        if ap.full_at is None:
            return ""
        full = datetime.fromtimestamp(ap.full_at)
        days = (full.date() - datetime.fromtimestamp(now).date()).days
        day = {0:"", 1:"明天 ", 2:"后天 "}.get(days, full.strftime("%m/%d "))
        return f"预计{day}{full:%H:%M} 回满"

    def build_rows(self):
        th = self.cfg.get("thresholds", {})
        rows = []
        for key in ORDER:
            if key == "pt" and not self.pt_visible():
                continue
            v = self.state.items[key]
            if key == "ap":
                now = time.time()
                ap = self.samples.ap_projection(now, self.status)
                hint = self._recovery_hint(ap, now) if self.status in RESTING else ""
                if ap.current is None:
                    segs, text, warn = None, "—", False
                else:
                    left = f"{ap.current:,}"
                    right = f"{ap.total:,}" if ap.total is not None and ap.total >= ap.current else "—"
                    warn = (ap.total is not None and not ap.total_estimated
                            and not ap.projected and ap.total < th.get("ap_total_low",250))
                    text = left + "/" + right
                    segs = [(left, "gold"), ("/" + right, "dark")]
                rows.append({"key": key, "icon": self.icons.get(key), "text": text,
                             "segments": segs, "warn": warn, "hint": hint,
                             "projected": ap.projected})
                continue
            if key == "pt" and v.value is not None:
                hold = self.state.get("pt_hold")
                if hold is not None and (hold>v.value or self.state.items["pt_hold"].stale(180)):hold=None
                segs = [(f"{v.value:,}", "dark")]
                text = f"{v.value:,}"
                if hold is not None:
                    # 持有量（金色）/ 总数（黑色）
                    segs = [(f"{hold:,}", "gold"), ("/", "dark"), (f"{v.value:,}", "dark")]
                    text = f"{hold:,}/{v.value:,}"
                rows.append({"key": key, "icon": self.icons.get(key), "text": text,
                             "segments": segs, "warn": False})
                continue
            elif v.value is None:
                text, warn = "—", False
            else:
                text = f"{v.value:,}"
                warn = ((key == "yellow" and v.value < th.get("yellow_low", 105000))
                        or (key == "oil" and v.value < th.get("oil_low", 2000)))
            rows.append({"key": key, "icon": self.icons.get(key), "text": text,
                         "segments": None, "warn": warn})
        return rows

    def alas_alive(self):
        return self.status=="运行中"

    def activity(self):
        """返回 (场景, 模式) 两段文字。"""
        p = self.current_page
        live = self.alas_alive()
        t = (self.current_task or "") if live else ""
        auto = "自动" if t else ("手动" if live else "")
        kind = self._page_kind or ""
        # A running campaign identifies one stage, even for GemsFarming and PT disabled.
        if live and self.current_stage and (not p or p in labels.MAP_PAGES):
            code = self.current_stage
            return (("主线 " + code if "-" in code else code), "自动")
        if kind == "行动力补给":
            return (kind, auto)
        now=time.time()
        zone = self._os_zone if 0 <= now-self._os_zone_ts <= 90 else None
        if not zone and kind.startswith("大世界 ") and not self._os_zone_ts:
            zone=kind[4:]
        log_zone = self._log_zone if t.startswith("Opsi") else None
        if (log_zone and log_zone[0] and 0<=now-log_zone[0]<=90
                and (not zone or log_zone[0]>self._os_zone_ts)):
            zone=log_zone[1]
        if zone or t.startswith("Opsi") or (live and (self.in_os or p=="page_os")):
            return (schedule.zone_status(zone,t),auto)
        reader=getattr(self,"_stage_reader",None)
        scene=reader.display(now) if reader else ""
        if live and p and p not in labels.MAP_PAGES and p != "page_unknown":
            scene = ""
        if scene:
            return (labels.visual_label(scene, reader.selected),auto)
        if not live:
            return ("大世界" if kind.startswith("大世界 ") else (kind or self.status), "")
        if p == "page_archives":
            return ("作战档案", auto)
        if p == "page_shop":
            return ("商店", "手动")
        if p in ("page_main", "page_main_white"):
            return ("主界面", "待机")
        return (labels.page_label(p, t), auto)

    def footer(self):
        line1=f"ALAS {self.status} · {datetime.now():%H:%M:%S}"
        scene, mode = self.activity()
        return (line1, f"{scene}|{mode}")

    def refresh(self):
        self.pt_badge.select(self.event_key())
        self.bubble.set_data(self.build_rows(), self.footer())

    def consume_frames(self):
        self.pt_scope.expire(self.samples,time.time())
        self.samples.event(self.event_key())
        while not self.inbox.empty():
            t,vals,keys,kind,event,*extra=self.inbox.get()
            if event!=self.event_key() or not self.pt_enabled() or self.pt_scope.context.startswith("war_archives"):
                keys=keys-{"pt","pt_hold"}
            prev=self.state.get("pt")
            if ("pt" in keys and "pt" in vals and prev==vals["pt"][0]
                    and self.state.items["pt"].source=="log" and 0<=t-self.samples.last["pt"]<=30
                    and 0<=time.time()-t<=8 and self.last_pt_agreement!=event):
                self.last_pt_agreement=event
                pt_reader._log(f"[event-pt] campaign={event[0]} first match log=screen={prev} gap={t-self.samples.last['pt']:.2f}s")
            self.samples.frame(t,vals,keys,kind,self.event_key())
            if (extra and extra[0] and "pt" in keys and "pt" in vals and kind=="关卡地图"
                    and 0 <= time.time()-t <= 8 and vals["pt"][1] >= .94):
                accepted = self.state.get("pt")==vals["pt"][0] and not self.samples.pending("pt")
                try:
                    if self.pt_badge.observe(event,t,extra[0],accepted):
                        pt_reader._log(f"[event-pt] campaign={event[0]} badge updated")
                except OSError as exc:
                    pt_reader._log(f"[event-pt] badge cache error: {exc}")
            if "pt" in keys and self.samples.last.get("pt")==t:
                self.pt_scope.seen=max(t,self.pt_scope.seen)
                if prev!=self.state.get("pt"):
                    pt_reader._log(f"[event-pt] campaign={event[0]} screen={self.state.get('pt')} accepted delay={time.time()-t:.2f}s")

    def tick(self):
        self.poll_log()
        self.consume_frames()
        self.refresh()

    def follow_pet(self):
        if self.pet is None or not self.bubble.isVisible():
            self._last_anchor = None
            return
        a = self._anchor()
        if a is None:
            return
        if self._last_anchor is None or a != self._last_anchor:
            self._last_anchor = a
            self.bubble.follow(a)

    def _anchor(self):
        """气泡定位要避开整个宠物窗口（没有宠物时用鼠标位置）。"""
        if self.pet is not None:
            return self.pet.frameGeometry()
        return None

    def on_toggle(self):
        visible = self.bubble.toggle(self._anchor())
        self.tray.set_active(visible or self.pet_hidden)
        if self.pet is not None:
            self.pet.set_active(visible)
        if visible:
            self.refresh()

    def pet_images(self):
        return [Path(resolve(k,self.appearance[k])) for k in ("pet_normal","pet_active")]

    def log_tray_status(self, *_):
        key = self.appearance["tray_icon"]
        kind = "custom" if key else "default"
        if icon_path(key) == str(COIN_ICON):
            try:
                expected = custom_image(str(COIN_ICON))
                kind = "gold" if expected is not None and self.tray.images == [expected, expected] else "fallback"
            except (OSError, ValueError):
                kind = "fallback"
        pt_reader._log(f"[ui] tray registered icon={kind}" if self.tray.ready else
                       f"[ui] tray unavailable ({self.tray.error}), taskbar recovery enabled")

    def sync_entry(self, *_):
        # Never leave a manually hidden pet without a usable way back.
        ready = self.tray.ready
        hidden = self.pet_hidden or self.pet is None
        self.action_size.setEnabled(self.pet is not None)
        self.action_pet.setVisible(self.pet is not None and not hidden)
        self.action_pet.setText("最小化到托盘" if ready else "最小化到任务栏")
        self.action_restore.setVisible(hidden)
        self.action_restore.setText("显示资源" if self.pet is None else "找回悬浮窗")
        recovery = self.tray.recovery
        if not ready and hidden:
            if not recovery.isVisible():
                recovery.showMinimized()
        else:
            recovery.hide()

    def ensure_on_screen(self):
        if self.pet is None:
            return
        if not any(s.availableGeometry().contains(self.pet.geometry().center())
                   for s in QApplication.screens()):
            rect = QApplication.primaryScreen().availableGeometry()
            self.pet.move(rect.right()-self.pet.width()-40,rect.bottom()-self.pet.height()-40)

    def on_tray_click(self):
        if self.pet_hidden or (self.pet and not self.pet.isVisible()):
            self.show_pet()
        else:
            self.ensure_on_screen()
            self.on_toggle()

    def toggle_pet_visible(self):
        if self.pet is None:
            return
        if self.pet_hidden:
            self.show_pet()
            return
        self.tray.register()
        self.pet_hidden = True
        self.sync_entry()
        self.bubble.hide()
        self.pet.set_active(False)
        self.pet.hide()
        self.ui_state["pet_hidden"] = True
        save_ui_state(self.ui_state)
        self.tray.set_active(True)

    # ---- 全屏游戏时自动隐藏 ----
    def check_fullscreen(self):
        import os
        # 只看前台窗口：后台开着的全屏游戏不该让宠物消失
        hwnd = fullscreen.detect_fullscreen(exclude_pid=os.getpid())
        active = hwnd is not None
        if active == self._fs_active:
            return
        self._fs_active = active
        self.sync_entry()
        if active:
            self.bubble.hide()
            if self.pet is not None:
                self.pet.hide()
        elif self.pet is not None and not self.pet_hidden:
            self.pet.show()
        if self.pet is not None:
            self.pet.set_active(self.bubble.isVisible())
        self.tray.set_active(self.bubble.isVisible() or self.pet_hidden)

    def on_edit_size(self):
        if self.pet is None:
            return
        if self.pet_hidden:
            self.show_pet()
        if self.bubble.isVisible():
            self.bubble.hide()
            self.tray.set_active(False)
        self.pet.show()
        self.pet.raise_()
        self.pet.enter_edit_mode()
        pt_reader._log("[ui] 进入修改大小模式")

    def on_pet_resized(self, size):
        self.ui_state["pet_size"] = int(size)
        save_ui_state(self.ui_state)
        pt_reader._log(f"[ui] 宠物尺寸保存为 {size}")

    def show_pet(self):
        if self.pet is None:
            self.on_toggle()
            return
        was_hidden = self.pet_hidden
        self.pet_hidden = False
        self.ensure_on_screen()
        if not self._fs_active:
            self.pet.showNormal()
            self.pet.raise_()
        self.sync_entry()
        self.tray.set_active(self.bubble.isVisible())
        if was_hidden:
            self.ui_state["pet_hidden"] = False
            save_ui_state(self.ui_state)

    def poll_restore(self):
        """再次双击快捷方式时，通过本机端口唤起宠物。"""
        global _LOCK_SOCKET
        if _LOCK_SOCKET is None:
            return
        try:
            _LOCK_SOCKET.setblocking(False)
            conn, _ = _LOCK_SOCKET.accept()
        except (BlockingIOError, OSError):
            return
        except Exception:
            return
        try:
            conn.close()
        except Exception:
            pass
        self.show_pet()

    def on_pet_click(self):
        self.on_toggle()

    def on_pet_moved(self, x: int, y: int):
        self.ui_state["pet"] = [x, y]
        save_ui_state(self.ui_state)

    def on_restart(self):
        """重启：立刻拉起新进程并立刻结束自己（不等，端口释放交给新进程重试）。"""
        import os
        import subprocess
        import sys as _sys
        flags = 0x00000008 | 0x00000200        # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        try:
            subprocess.Popen(
                [_sys.executable, str(ROOT / "run.py"), "--restart"],
                cwd=str(ROOT), close_fds=True, creationflags=flags,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            pt_reader._log("[ui] 重启程序（立即退出）")
        except Exception as e:
            pt_reader._log(f"[ui] 重启失败: {e}")
            return
        self.tray.dispose()
        os._exit(0)

    def on_refresh(self):
        self.poll_log()
        self.consume_frames()
        self.refresh()

    def on_timeline(self):
        # 父窗口给 None：宠物是置顶的 Qt.Tool，子窗口会继承置顶属性
        if self.timeline_win is None:
            self.timeline_win = TimelineDialog(self.cfg.get("log_dir", ""), None)
        self.timeline_win.show()
        self.timeline_win.raise_()
        self.timeline_win.activateWindow()
        self.timeline_win.reload()

    def on_curves(self):
        if self.curves_win is None:
            self.curves_win = CurvesWindow(self.cfg)
        self.curves_win.show()
        self.curves_win.raise_()
        self.curves_win.reload()

    def on_settings(self):
        if self.settings_win is None or not self.settings_win.isVisible():
            if self.settings_win is not None:
                self.settings_win.deleteLater()
            self.settings_win = SettingsDialog(self.cfg, None, self.appearance)
            self.settings_win.saved.connect(self.on_settings_saved)
            self.settings_win.update_action.connect(self.updates.handle)
        self.updates.render()
        self.settings_win.show()
        self.settings_win.raise_()
        self.settings_win.activateWindow()

    def on_settings_saved(self):
        self.cfg = load_cfg()
        self.updates.configure()
        prev=self.appearance
        self.appearance=selected(self.cfg,self.ui_state.get("tray_icon"))
        if prev["tray_icon"]!=self.appearance["tray_icon"]:
            if not self.tray.set_image(resolve("tray_icon",self.appearance["tray_icon"])):
                self.tray.set_image("")
        if self.pet is not None:
            self.pet.set_images(*self.pet_images())
        from ui.bubble import set_theme
        set_theme(self.cfg.get("theme","light"))
        self.bubble.update()
        self.pt_mode=pt_reader.event_mode(self.cfg.get("event",{}))
        if not self.pt_enabled():
            self.pt_scope=pt_reader.EventTracker()
            self.samples.event(None)
            self.samples.event(self.event_key())
        self.refresh()


_LOCK_SOCKET = None


def _single_instance(retries: int = 25) -> bool:
    """端口占用时重试 5 秒，给上一个进程留出退出时间（重启时用）。"""
    global _LOCK_SOCKET
    import socket
    import time
    for _ in range(retries):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind(("127.0.0.1", 49326))
            s.listen(1)
            _LOCK_SOCKET = s
            return True
        except OSError:
            s.close()
            if retries > 1:
                time.sleep(0.2)
    return False


class BackfillWorker(QObject):
    done = Signal(object)

    def __init__(self, log_dir: Path) -> None:
        super().__init__()
        self.log_dir = log_dir

    def run(self) -> None:
        try:
            self.done.emit(history.backfill_from_log(self.log_dir, days=3))
        except Exception as e:  # noqa: BLE001
            self.done.emit("ERR:" + str(e))


def main() -> int:
    if not _single_instance(25 if "--restart" in sys.argv else 1):
        import socket
        try:
            c = socket.create_connection(("127.0.0.1", 49326), timeout=2)
            c.sendall(b"show")
            c.close()
            print("已有一个实例在运行，已通知它显示宠物")
        except Exception:
            print("已有一个实例在运行（端口 49326 被占用）")
        return 0
    if sys.platform == "win32":
        # Give the recovery button its own taskbar group instead of grouping with Python.
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ALAS.ResourceTray.Monitor")
    app = QApplication(sys.argv)
    app.setApplicationName("ARM")
    app.setQuitOnLastWindowClosed(False)
    a = App()
    t = QThread()
    w = BackfillWorker(Path(a.cfg["log_dir"]))
    w.moveToThread(t)
    t.started.connect(w.run)
    w.done.connect(lambda n: print(f"history 回填: {n}", flush=True))
    w.done.connect(t.quit)
    app._backfill_thread = t
    app._backfill_worker = w
    t.start()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
