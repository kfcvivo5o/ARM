"""One ALAS installation. Never infer a running job from GUI presence alone."""
import ctypes, re, time
from datetime import datetime
from pathlib import Path

from ctypes import wintypes as wt

def writing(p):
    k=ctypes.WinDLL('kernel32',use_last_error=True)
    k.CreateFileW.restype=wt.HANDLE
    k.CloseHandle.argtypes=[wt.HANDLE]
    h=k.CreateFileW(str(p),0x80000000,5,None,3,128,None)
    if h==ctypes.c_void_p(-1).value:
        return True if ctypes.get_last_error()==32 else None
    k.CloseHandle(h)
    return False


def task_tree(folder):
    # ALAS keeps the selected task log open for append for the worker's lifetime.
    # GUI, unrelated instances and tray OCR do not write this log.
    p=newest(folder)
    if not p:return None
    try:return writing(p)
    except (AttributeError,OSError):return None

def stamp(line):
    try:return datetime.strptime(line[:23],'%Y-%m-%d %H:%M:%S.%f').timestamp()
    except (ValueError,OverflowError,OSError):return None

def classify(line):
    if '[alas] exited' in line or 'GameStuckError' in line:return 'stopped'
    if re.search(r'(?:\[alas\]|Scheduler:)\s*(?:pause[d]?|暂停)\b',line,re.I) or line.strip()=='Paused':return 'paused'
    if 'Wait until ' in line and 'for task' in line:return 'wait'
    if 'Scheduler: End task' in line:return 'idle'
    if any(k in line for k in ('Scheduler: Start task','Continue task','[alas] started','[alas] resumed','Scheduler: Resume','Campaign run:')):return 'run'
    return ''

class Runtime:
    def __init__(self,folder):
        self.folder=Path(folder)
        self.reset()
    def reset(self):
        self.kind='';self.until=0;self.last=0;self.epoch=0
        self.path=None;self.checked=0;self.worker=None;self.serial='';self.package=''
    def feed(self,line):
        when=stamp(line)
        if not when or when<self.last or when>time.time()+5:return False
        self.last=when
        if '[AdbDevice]' in line:
            m=re.search(r'127\.0\.0\.1:\d+',line)
            self.serial=m[0] if m else ''
        if '[PackageName]' in line:
            self.package=line.split('[PackageName]',1)[1].strip().split(' ')[0]
        kind=classify(line)
        if kind:
            self.kind=kind;self.epoch=when;self.until=0
            if kind=='wait':
                try:self.until=datetime.strptime(line.split('Wait until ',1)[1][:19],'%Y-%m-%d %H:%M:%S').timestamp()
                except ValueError:pass
        return True
    def state(self,force=False):
        t=time.monotonic()
        if force or t-self.checked>2:
            self.worker=task_tree(self.folder);self.checked=t
            if self.path and newest(self.folder)!=self.path:self.worker=None
        return self.resolve(time.time(),self.worker)
    def resolve(self,now,worker):
        if self.kind=='stopped':return '已停止'
        if self.kind=='paused':return '已暂停'
        if worker is False:return '已停止'
        if not self.last or worker is None or now<self.last-5:return '未知'
        if self.kind=='wait' and now<=self.until+30:return '计划等待'
        if now-self.last>120:return '疑似卡住'
        if self.kind=='idle':return '待机'
        if self.kind=='wait':return '等待超时'
        return '运行中' if self.kind=='run' else '未知'

def newest(folder):
    files=[]
    for p in Path(folder).glob('*_alas.txt'):
        try:files.append((p.stat().st_mtime_ns,p))
        except OSError:continue
    return max(files)[1] if files else None

class Follower:
    """Read only complete records. Preserve partial UTF-8 across polls."""
    def __init__(self,log_dir,start_at_end=True,bootstrap=0):
        self.log_dir=Path(log_dir);self.start_at_end=start_at_end;self.bootstrap=bootstrap
        self.path=None;self.ident=None;self.offset=0;self.partial=b'';self.anchor=b''
        self.changed=False;self.initial=False
    def poll(self):
        self.changed=self.initial=False
        try:
            p=newest(self.log_dir)
            if not p:return []
            with p.open('rb') as f:
                import os
                st=os.fstat(f.fileno());size=st.st_size
                ident=(p,st.st_ino,getattr(st,'st_birthtime_ns',0))
                f.seek(max(0,self.offset-len(self.anchor)))
                if self.ident!=ident or size<self.offset or f.read(len(self.anchor))!=self.anchor:
                    self.initial=self.ident is None
                    self.path=p;self.ident=ident;self.changed=True;self.partial=b''
                    self.offset=max(0,size-self.bootstrap) if self.initial and self.start_at_end else 0
                    if self.offset and self.bootstrap:
                        f.seek(self.offset);f.readline();self.offset=min(size,f.tell())
                f.seek(self.offset);chunk=f.read(max(0,size-self.offset));self.offset=f.tell()
                f.seek(max(0,self.offset-128));self.anchor=f.read(min(128,self.offset))
            parts=(self.partial+chunk).split(b'\n')
            self.partial=parts.pop()[-65536:]
            return [p.rstrip(b'\r').decode('utf8','replace') for p in parts]
        except OSError:return []



