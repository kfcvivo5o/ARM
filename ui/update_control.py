"""Qt bridge for ARM updates. No app downloader or executable updates."""
import threading
import time
from urllib.error import HTTPError
from PySide6.QtCore import QObject, Signal, QTimer, QUrl, Qt
from PySide6.QtGui import QDesktopServices
from collector import updates as core
from collector import screen

class UpdateControl(QObject):
    result=Signal(object)

    def __init__(self,app,root):
        super().__init__()
        self.app=app
        self.root=root
        self.running=False
        self.errors=self.generation=0
        self.retry_at=0
        self.etag=None
        self.store=self.source=None
        self.timer=QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.check)
        self.result.connect(self.finish)
        app.menu.insertAction(app.action_restore, self._menu_item())
        app.bubble.update_clicked.connect(self.open)
        self.message=''
        self.enabled=False
        self.configure()

    def _menu_item(self):
        from PySide6.QtGui import QAction
        action=QAction('检查更新',self)
        action.triggered.connect(self.open)
        self.menu_item=action
        return action

    def configure(self):
        self.generation+=1
        self.timer.stop()
        prefs=self.app.cfg.get('updates') or {}
        if not isinstance(prefs,dict):prefs={}
        self.enabled=prefs.get('enabled',True)
        self.auto=prefs.get('auto_pt',True)
        try:
            source=core.channel(self.root)
            if not source:
                self.message='尚未绑定发布仓库，未发起网络请求。'
                self.render()
                return
            if source!=self.source:
                store=core.Store(self.root/'data'/'updates',source,screen.set_pt_box)
                self.store,self.source=store,source
                self.etag=None
            self.message='自动检查已开启' if self.enabled else '自动检查已关闭，可手动检查。'
            if self.store.recovered:self.message='本地缓存无效，已恢复内置规则。'
            if self.enabled:self.timer.start(1500)
        except Exception:
            self.store=self.source=None
            self.message='更新源或缓存不可用，保持当前识别规则。'
        self.render()

    def open(self):
        self.app.on_settings()
        self.app.settings_win.show_updates()
        self.render()

    def check(self):
        if not self.store:
            self.configure()
            if not self.store:return
        if self.running:return
        wait=int(self.retry_at-time.monotonic())
        if wait>0:
            if self.enabled:self.timer.start((wait+1)*1000)
            self.message=f'服务繁忙，请在 {wait+1} 秒后再试。'
            self.render()
            return
        self.timer.stop()
        self.running=True
        self.message='正在检查…'
        self.render()
        source,tag,gen=self.source,self.etag,self.generation
        def work():
            try:
                data,newtag=core.fetch(source,tag)
                response=(data,newtag)
            except Exception as exc:response=exc
            try:self.result.emit((gen,response))
            except RuntimeError:pass
        threading.Thread(target=work,daemon=True,name='ARM-updates').start()

    def finish(self,packet):
        gen,result=packet
        self.running=False
        if gen!=self.generation:
            if self.enabled and self.store:self.timer.start(max(1500,int((self.retry_at-time.monotonic())*1000)+1000))
            self.render()
            return
        delay=0
        try:
            if isinstance(result,Exception):raise result
            data,tag=result
            if data is None:
                data=self.store.state['latest'].encode('ascii')
            applied=self.store.receive(data,self.auto)
            self.errors=0
            self.etag=tag
            self.message='PT 规则已生效，无需重启。' if applied else '检查完成。'
        except Exception as exc:
            self.errors+=1
            if isinstance(exc,HTTPError):
                value=exc.headers.get('Retry-After','')
                if value.isdigit() and len(value)<10:
                    delay=min(86400,int(value))
                    self.retry_at=time.monotonic()+delay
            self.message='检查失败，继续使用原有规则。'
        if self.enabled:self.timer.start(core.next_delay(self.errors,delay)*1000)
        self.render()

    def pending(self):
        last=self.store.read() if self.store else None
        return last if last and core.version(last['app'])>core.version(core.VERSION) else None

    def handle(self,action):
        if action=='check':return self.check()
        if not self.store:return
        try:
            if action=='apply' and self.store.apply():self.message='PT 已应用。'
            elif action=='rollback' and self.store.rollback():
                self.generation+=1
                self.message='已回退，同一版 PT 不再自动应用。'
            elif action=='skip' and self.pending():
                self.store.change(skip=self.pending()['app'])
                self.message='已忽略此程序版本，仍可手动下载。'
            elif action=='release' and self.pending():
                url=core.release_url(self.source,self.pending()['app'])
                if not QDesktopServices.openUrl(QUrl(url)):self.message='浏览器未能打开发布页。'
        except Exception:
            self.message='操作失败，请检查本地文件。'
        self.render()

    def render(self):
        s=self.store
        cur=s.read('current') if s else None
        latest=s.read() if s else None
        pending=self.pending()
        show=bool(pending and pending['app']!=s.state['skip'])
        label='发现新版本  v'+pending['app'] if show else ''
        self.menu_item.setText(label or '检查更新')
        if self.app.pet is not None:
            self.app.pet.update_available=show
            self.app.pet.update()
        self.app.bubble.set_notice(label)
        dlg=self.app.settings_win
        if dlg is None:return
        pt=cur['pt'] if cur else 0
        available=bool(latest and latest['pt']>pt)
        text=f"ARM v{core.VERSION}    ·    PT "+(f"r{pt}" if pt else "内置")
        if s and s.state['checked']:
            text+='    ·    上次检查 '+time.strftime('%m-%d %H:%M',time.localtime(s.state['checked']))
        text+='\n'+self.message
        if pending:text+='\n可下载 v'+pending['app']
        if available:text+='\n可应用 PT r'+str(latest['pt'])
        if latest and (available or pending):text+='\n'+latest['summary']
        dlg.set_update_status(text,available,bool(cur),show)
        dlg.btn_check_update.setEnabled(not self.running)
        dlg.btn_release.setVisible(bool(pending))

