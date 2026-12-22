"""Windows notification icon. Only a successful shell operation counts as ready."""
import ctypes as ct
from ctypes import wintypes as wt
from pathlib import Path
import uuid

from PySide6.QtCore import Qt, QTimer, Signal, QEvent
from PySide6.QtGui import QColor, QCursor, QFont, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout, QPushButton

WM_ICON = 0x8000 + 421
ICON_ID = 0x41A5
ADD, MODIFY, DELETE, SETVERSION = 0, 1, 2, 4
MESSAGE, ICON, TIP, GUID, SHOWTIP = 1, 2, 4, 32, 128
SELECT, KEYSELECT, CONTEXT = 0x400, 0x401, 0x7B

class Data(ct.Structure):
    _fields_ = [('size',wt.DWORD),('hwnd',wt.HWND),('id',wt.UINT),
                ('flags',wt.UINT),('callback',wt.UINT),('icon',wt.HICON),
                ('tip',wt.WCHAR*128),('state',wt.DWORD),('mask',wt.DWORD),
                ('info',wt.WCHAR*256),('version',wt.UINT),('title',wt.WCHAR*64),
                ('info_flags',wt.DWORD),('guid',ct.c_ubyte*16),('balloon',wt.HICON)]


def letter_icon(active=False):
    image=QImage(64,64,QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    p=QPainter(image)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor('#B85810' if active else '#006A82'))
    p.drawRoundedRect(0,0,64,64,14,14)
    font=QFont('Microsoft YaHei UI')
    font.setBold(True)
    font.setPixelSize(50)
    p.setFont(font)
    p.setPen(Qt.white)
    p.drawText(image.rect(),Qt.AlignCenter,'航' if p.fontMetrics().inFont('航') else 'A')
    p.end()
    return image


def custom_image(path):
    if not path or not Path(path).is_file() or Path(path).suffix.lower() not in ('.png','.ico'):
        return None
    pm=QIcon(str(path)).pixmap(64,64)
    if pm.isNull():
        return None
    image=pm.toImage()
    if not any(image.pixelColor(x,y).alpha()>48 for x in range(image.width()) for y in range(image.height())):
        return None
    return image


class Recovery(QWidget):
    """A minimized taskbar button, only while no other visible entry exists."""
    restore = Signal()

    def __init__(self,menu):
        super().__init__()
        self.setWindowTitle("ARM · 找回悬浮窗")
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setMinimumWidth(235)
        layout=QVBoxLayout(self)
        show=QPushButton("找回悬浮窗")
        show.clicked.connect(self.restore.emit)
        actions=QPushButton("更多操作")
        actions.setMenu(menu)
        layout.addWidget(show)
        layout.addWidget(actions)

    def showMinimized(self):
        super().showMinimized()
        if QApplication.platformName()=='windows':
            # WA_ShowWithoutActivating can override Qt's initial minimized state.
            hwnd=wt.HWND(int(self.winId()))
            if not ct.windll.user32.IsIconic(hwnd):
                ct.windll.user32.ShowWindow(hwnd,7)  # SW_SHOWMINNOACTIVE

    def changeEvent(self,event):
        super().changeEvent(event)
        if (event.type()==QEvent.WindowStateChange and
                event.oldState() & Qt.WindowMinimized and not self.isMinimized()):
            QTimer.singleShot(0,self._restore_if_visible)

    def _restore_if_visible(self):
        if self.isVisible() and not self.isMinimized():
            self.restore.emit()

    def closeEvent(self,event):
        event.accept()
        QApplication.instance().quit()


class Tray(QWidget):
    toggled = Signal()
    availability = Signal(bool)

    def __init__(self, menu, path=''):
        # A hidden top-level host receives TaskbarCreated broadcasts from Explorer.
        super().__init__(None, Qt.Tool | Qt.WindowDoesNotAcceptFocus)
        self.menu=menu
        self.recovery=Recovery(menu)
        self.error=0
        self.ready=False
        self.active=False
        self.closed=False
        self.native=QApplication.platformName()=='windows'
        self.created=0
        self.handles=[]
        self.v4=False
        self.retry=QTimer(self)
        self.retry.setSingleShot(True)
        self.retry.timeout.connect(self.register)
        self.tip='ARM · 左键打开，右键菜单'
        if not self.native:
            self.set_image(path, initial=True)
            return
        self.shell=ct.WinDLL('shell32',use_last_error=True).Shell_NotifyIconW
        self.shell.argtypes=[wt.DWORD,ct.POINTER(Data)]
        self.shell.restype=wt.BOOL
        self.hwnd=int(self.winId())
        self.created=ct.windll.user32.RegisterWindowMessageW('TaskbarCreated')
        self.guid=uuid.uuid5(uuid.NAMESPACE_URL,'alas-resource-tray:'+str(Path(__file__).resolve().parent.parent).casefold()).bytes_le
        self.set_image(path,initial=True)
        self.register()
        QApplication.instance().aboutToQuit.connect(self.dispose)

    def send(self,op):
        d=Data()
        d.size,d.hwnd,d.id=ct.sizeof(d),self.hwnd,ICON_ID
        d.flags=GUID
        d.guid[:]=self.guid
        if op in (ADD,MODIFY):
            d.flags|=MESSAGE|ICON|TIP|SHOWTIP
            d.callback=WM_ICON
            d.icon=self.handles[int(self.active)]
            d.tip=self.tip
        elif op==SETVERSION:
            d.version=4
        ct.set_last_error(0)
        ok=bool(self.shell(op,ct.byref(d)))
        self.error=0 if ok else ct.get_last_error()
        return ok

    def set_image(self,path,initial=False):
        try:
            image=custom_image(path)
        except (OSError,ValueError):
            image=None
        if path and image is None and not initial:
            return False
        self.images=[image if image is not None else letter_icon(a) for a in (False,True)]
        icon=QIcon(QPixmap.fromImage(self.images[0]))
        self.recovery.setWindowIcon(icon)
        QApplication.instance().setWindowIcon(icon)
        if self.native:
            old=self.handles
            self.handles=[im.toHICON() for im in self.images]
            if not initial:
                self.register()
            self.release(old)
        return True

    @staticmethod
    def release(handles):
        for h in handles:
            if h:
                ct.windll.user32.DestroyIcon(wt.HICON(h))

    def register(self):
        if self.closed or not self.native:
            return False
        first,second=(MODIFY,ADD) if self.ready else (ADD,MODIFY)
        ok=bool(all(self.handles)) and (self.send(first) or self.send(second))
        if ok:
            self.v4=self.send(SETVERSION)
            self.retry.stop()
        else:
            self.retry.start(60000 if self.error==5 else 10000)
        if ok!=self.ready:
            self.ready=ok
            self.availability.emit(ok)
        return ok

    def set_active(self,active):
        if self.active!=bool(active):
            self.active=bool(active)
            if self.ready and not self.send(MODIFY):
                self.register()

    def nativeEvent(self,event_type,message):
        if not getattr(self,'closed',True):
            msg=wt.MSG.from_address(int(message))
            if self.created and msg.message==self.created:
                self.retry.start(500)
            elif msg.message==WM_ICON:
                event=msg.lParam & 0xffff
                if event in ((SELECT,KEYSELECT) if self.v4 else (0x202,)):
                    self.toggled.emit()
                elif event==(CONTEXT if self.v4 else 0x205):
                    ct.windll.user32.SetForegroundWindow(wt.HWND(self.hwnd))
                    self.menu.popup(QCursor.pos())
                return True,0
        return super().nativeEvent(event_type,message)

    def dispose(self):
        self.recovery.hide()
        if not self.closed and self.native:
            self.closed=True
            self.retry.stop()
            self.send(DELETE)
            self.ready=False
            self.release(self.handles)
            self.handles=[]

