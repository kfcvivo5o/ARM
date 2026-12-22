"""Create a launcher link without changing other desktop shortcuts."""
import ctypes as c, sys, os, uuid, shutil, time, hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
shell=c.windll.shell32
ole=c.windll.ole32
PTR=c.c_void_p
STR=c.c_wchar_p
def call(obj,index,*types):
    addr=c.cast(obj,c.POINTER(c.POINTER(PTR))).contents[index]
    method=c.WINFUNCTYPE(c.HRESULT,PTR,*types)(addr)
    return lambda *args:method(obj,*args)
def check(result):
    if result<0:raise OSError('Windows COM error '+hex(result&0xffffffff))
def guid(s):return c.create_string_buffer(uuid.UUID(s).bytes_le)
def create(folder=None,existing=False):
    if not folder:
        buf=c.create_unicode_buffer(32768)
        check(shell.SHGetFolderPathW(None,0x10,None,0,buf))
        folder=Path(buf.value)
    local=existing or (ROOT/'tools/local-install.flag').exists()
    link=Path(folder)/('ARM.lnk' if local else 'ARM.lnk')
    ico=ROOT/'tools'/('gold-10ff51.ico' if (ROOT/'tools/gold-10ff51.ico').is_file() else 'monitor.ico')
    if not ico.is_file():raise FileNotFoundError(str(ico))
    # Explorer can fall back to a blank page when an ICO lives under a
    # restricted workspace. Keep the desktop icon in a stable per-user cache.
    raw=ico.read_bytes()
    digest=hashlib.sha256(raw).hexdigest()
    cache=Path(os.environ['LOCALAPPDATA'])/'ALAS-Resource-Tray'/'icons'
    cache.mkdir(exist_ok=True,parents=True)
    ico=cache/('tray-'+digest[:16]+'.ico')
    if not ico.exists():
        with ico.open('xb') as stream:stream.write(raw)
    if ico.read_bytes()!=raw:raise ValueError('图标文件校验失败')
    target=Path(sys.executable).with_name('pythonw.exe')
    if not target.is_file():raise FileNotFoundError(str(target))
    obj=PTR();persist=PTR()
    hr=ole.CoInitializeEx(None,2)
    if hr not in (0,1,-2147417850):check(hr)
    try:
        check(ole.CoCreateInstance(guid('00021401-0000-0000-C000-000000000046'),None,1,guid('000214F9-0000-0000-C000-000000000046'),c.byref(obj)))
        call(obj,0,PTR,PTR)(guid('0000010B-0000-0000-C000-000000000046'),c.byref(persist))
        if link.exists():
            call(persist,5,STR,c_uint)(str(link),0)
            wd=c.create_unicode_buffer(32768)
            call(obj,8,STR,c_int)(wd,len(wd))
            if Path(wd.value)!=ROOT:raise ValueError('同名快捷方式指向其他安装，已保留。')
            backup=ROOT/'data'/('shortcut-backup-'+str(time.time_ns()))
            backup.mkdir(parents=True)
            shutil.copyfile(link,backup/'desktop.lnk')
        call(obj,20,STR)(str(target))
        call(obj,11,STR)('-I -B -X utf8 "'+str(ROOT/'tools/launch.py')+'"')
        call(obj,9,STR)(str(ROOT))
        call(obj,7,STR)('ARM')
        call(obj,17,STR,c_int)(str(ico),0)
        call(persist,6,STR,c_int)(str(link),1)
        shell.SHChangeNotify(0x2000,0x1005,str(link),None)
        return link
    finally:
        for handle in (persist,obj):
            if handle:call(handle,2)()
        if hr in (0,1):ole.CoUninitialize()
c_int=c.c_int
c_uint=c.c_uint
if __name__=='__main__':print(create(Path(sys.argv[1]) if len(sys.argv)>1 else None))
