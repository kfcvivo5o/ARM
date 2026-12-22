"""检测"前台是否有全屏程序"（全屏游戏 / 无边框全屏都算），用于自动隐藏桌面宠物。"""
import ctypes
import ctypes.wintypes as wt
from typing import Optional

user32 = ctypes.windll.user32
shell32 = ctypes.windll.shell32

SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
                 "Windows.UI.Core.CoreWindow", "ApplicationFrameWindow"}


class RECT(ctypes.Structure):
    _fields_ = [("left", wt.LONG), ("top", wt.LONG), ("right", wt.LONG), ("bottom", wt.LONG)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", RECT), ("rcWork", RECT), ("dwFlags", wt.DWORD)]


def _class_of(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def _title_of(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, buf, 512)
    return buf.value


def _pid_of(hwnd: int) -> int:
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def foreground_fullscreen(exclude_pid: Optional[int] = None) -> Optional[int]:
    """返回"铺满整个显示器"的前台窗口句柄；没有则 None。"""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    if exclude_pid is not None and _pid_of(hwnd) == exclude_pid:
        return None
    if _class_of(hwnd) in SHELL_CLASSES:
        return None
    if not user32.IsWindowVisible(hwnd):
        return None

    rect = RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    mon = user32.MonitorFromWindow(hwnd, 2)      # MONITOR_DEFAULTTONEAREST
    if not mon:
        return None
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    if not user32.GetMonitorInfoW(mon, ctypes.byref(mi)):
        return None
    m = mi.rcMonitor
    covers = (rect.left <= m.left + 1 and rect.top <= m.top + 1
              and rect.right >= m.right - 1 and rect.bottom >= m.bottom - 1)
    return hwnd if covers else None


def describe(hwnd: int) -> str:
    return f"hwnd={hwnd} class={_class_of(hwnd)!r} title={_title_of(hwnd)!r} pid={_pid_of(hwnd)}"


GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000


def _is_layered(hwnd: int) -> bool:
    try:
        ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        return bool(ex & WS_EX_LAYERED)
    except Exception:
        return False


def _covers_monitor(hwnd: int) -> bool:
    rect = RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return False
    mon = user32.MonitorFromWindow(hwnd, 2)
    if not mon:
        return False
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    if not user32.GetMonitorInfoW(mon, ctypes.byref(mi)):
        return False
    m = mi.rcMonitor
    return (rect.left <= m.left + 1 and rect.top <= m.top + 1
            and rect.right >= m.right - 1 and rect.bottom >= m.bottom - 1)


def any_fullscreen(exclude_pid: Optional[int] = None) -> Optional[int]:
    """枚举所有窗口，找一个铺满显示器的其它进程窗口。"""
    found = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(hwnd, _lp):
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        if _class_of(hwnd) in SHELL_CLASSES:
            return True
        if exclude_pid is not None and _pid_of(hwnd) == exclude_pid:
            return True
        if _is_layered(hwnd):
            return True          # 透明覆盖层（手写输入画布等）不算全屏程序
        if _covers_monitor(hwnd):
            found.append(hwnd)
            return False
        return True

    user32.EnumWindows(cb, 0)
    return found[0] if found else None


def detect_fullscreen(exclude_pid: Optional[int] = None) -> Optional[int]:
    """只有"前台窗口本身"是全屏才隐藏宠物。

    以前在前台是自己的窗口时会去枚举所有窗口，结果后台跑着的全屏游戏
    也会让宠物消失——那不合理，用户切到别的界面就该能看到宠物。
    """
    fg = user32.GetForegroundWindow()
    if not fg:
        return None
    if _class_of(fg) in SHELL_CLASSES:
        return None
    if not user32.IsWindowVisible(fg) or user32.IsIconic(fg):
        return None
    if exclude_pid is not None and _pid_of(fg) == exclude_pid:
        return None
    if _is_layered(fg):
        return None
    return fg if _covers_monitor(fg) else None
