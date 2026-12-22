"""Start in an existing compatible environment; repair only a private venv."""
import ctypes,os,sys,subprocess,runpy,struct,shutil,traceback,time
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path.insert(0,str(HERE))
RUNTIME=ROOT/'data/runtime-312'
LOCAL=RUNTIME/'Scripts/python.exe'
PROBE="import sys,struct;assert sys.version_info[:2]==(3,12) and struct.calcsize('P')==8;import PySide6.QtWidgets,PySide6.QtNetwork,onnxruntime,numpy,PIL.Image,shiboken6;from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey"
def ready(p):
    if not p.is_file() or not p.with_name('pythonw.exe').is_file():return False
    try:
        return subprocess.run([str(p),'-I','-B','-c',PROBE],capture_output=True,timeout=25,creationflags=subprocess.CREATE_NO_WINDOW).returncode==0
    except (OSError,subprocess.TimeoutExpired):return False
def ensure_runtime(check):
    try:
        exec(PROBE,{})
        if Path(sys.executable).with_name('pythonw.exe').is_file():
            return Path(sys.executable).with_name('python.exe')
    except (ImportError,AssertionError,RuntimeError,OSError):pass
    home=Path(os.environ['LOCALAPPDATA'])
    candidates=[LOCAL,home/'ALAS-Resource-Tray/py312/Scripts/python.exe',ROOT/'.venv/Scripts/python.exe',Path(sys._base_executable).with_name('python.exe')]
    for p in candidates:
        if ready(p):return p
    if check:raise RuntimeError('缺少运行依赖')
    base=Path(sys._base_executable).with_name('python.exe')
    if not LOCAL.is_file():
        if RUNTIME.exists():
            RUNTIME.rename(RUNTIME.with_name('runtime-backup-'+str(time.time_ns())))
        print('正在创建专用环境…',flush=True)
        subprocess.run([base,'-I','-B','-m','venv',RUNTIME],check=True)
    print('正在补齐悬浮窗依赖…',flush=True)
    pip=[LOCAL,'-I','-B','-m','pip','--isolated','--disable-pip-version-check','install','--no-input','--only-binary=:all:','--index-url','https://pypi.org/simple','-r',HERE/'runtime.txt']
    if not (RUNTIME/'pyvenv.cfg').is_file() or RUNTIME.is_symlink() or RUNTIME.is_junction():
        raise RuntimeError('专用环境目录异常，请移走 data/runtime-312 后重试。')
    subprocess.run(pip,check=True)
    if not ready(LOCAL):
        subprocess.run(pip+['--force-reinstall'],check=True)
        if not ready(LOCAL):raise RuntimeError('无法导入依赖，请检查 Windows 运行库。')
    return LOCAL
def main():
    os.chdir(ROOT)
    quiet=sys.executable.lower().endswith('pythonw.exe')
    check='--check' in sys.argv
    python=ensure_runtime(check)
    if python.parent!=Path(sys.executable).parent:
        if '--resolved' in sys.argv:raise RuntimeError('专用环境验证失败')
        args=[python.with_name('pythonw.exe') if quiet else python,'-I','-B','-X','utf8',__file__,'--resolved',*sys.argv[1:]]
        return subprocess.call(args)
    if check:print('Python and dependencies OK',python)
    import prepare
    try:prepare.main()
    except SystemExit as e:
        if e.code==3:return 0
        raise
    if check or '--prepare' in sys.argv:return 0
    subprocess.Popen([python.with_name('pythonw.exe'),'-I','-B',str(ROOT/'run.py')],cwd=ROOT,creationflags=subprocess.CREATE_NO_WINDOW)
    return 0
if __name__=='__main__':
    if sys.stdout is None:sys.stdout=open(os.devnull,'w')
    if sys.stderr is None:sys.stderr=open(os.devnull,'w')
    try:sys.exit(main())
    except Exception as exc:
        if sys.executable.lower().endswith('pythonw.exe'):
            ctypes.windll.user32.MessageBoxW(None,str(exc)[:350]+'\n请运行 Start.cmd 检查安装。','ARM',16)
        else:traceback.print_exc()
        sys.exit(1)
