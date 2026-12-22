"""Local Windows launch checks. Device capture is always opt-in."""
import hashlib, json, os, re, shutil, subprocess, sys, tempfile, urllib.request, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DATA = ROOT/'data'
CFG = ROOT/'config.json'
MODELS = ROOT/'assets/ppocr'
PREF = DATA/'ocr-profile.txt'
URL = 'https://raw.githubusercontent.com/wess09/AzurPilot/c8ddc0c6f06b55f054742f5deb782e45a4aec0ea/bin/ocr_models/ppocr-v6/'
FILES = {
 'tiny': ('PP-OCRv6_tiny_rec.onnx',4462639,'9ef676d6ed3c88256a2d92c640c44f25b0c40947e111b14b8be8f594091563e6'),
 'small': ('PP-OCRv6_small_rec.onnx',21159378,'5435fd747c9e0efe15a96d0b378d5bd157e9492ed8fd80edf08f30d02fa24634'),
 'medium': ('PP-OCRv6_medium_rec.onnx',76554979,'9c09abf0957f7968c7586464b7397b84ad2387a0497a351af40e9acc71b673ba'),
 'dict': ('ppocrv6_dict.txt',74947,'b5f2bfe2bdd9448429e3e82b51c789775d9b42f2403d082b00662eb77e401c5d'),
 'tdict': ('ppocrv6_tiny_dict.txt',27156,'c5cbe34ef40c29c4df07ed012bf96569cb69a2d2a01a07027e9f13cb832bd9cd')}
LEVELS = {'medium':'高精度 · Medium（约 77 MB）','small':'标准 · Small（约 21 MB）','tiny':'轻量 · Tiny（约 4.5 MB）'}
def pair(level):
    return (level, 'tdict' if level=='tiny' else 'dict')
def valid(path, tag):
    if not path.is_file():return False
    _, length, digest = FILES[tag]
    if tag=='dict' and path.stat().st_size==93656:
        digest='95703cbba4e9d4cc812e05f774b5d69a0bbfb0f16e8e85af8d6bd4b89c6f497d'
    elif path.stat().st_size!=length:return False
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()==digest
def available(level):
    return all(valid(MODELS/FILES[tag][0],tag) for tag in pair(level))
def write(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        f.write(data)
    Path(f.name).replace(path)
def fetch(tag,path):
    name,length,digest=FILES[tag]
    with urllib.request.urlopen(URL+name,timeout=18) as res, path.open('wb') as dest:
        if not res.geturl().startswith('https://'):raise OSError('下载地址异常')
        n=0
        while block:=res.read(256*1024):
            n+=len(block)
            if n>length:raise OSError('文件长度不符')
            dest.write(block)
    if not valid(path,tag):raise OSError('文件校验失败 '+name)
def install_model(level,sources):
    MODELS.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=MODELS) as td:
        work=[]
        for tag in pair(level):
            name=FILES[tag][0]
            target=MODELS/name
            if valid(target,tag):continue
            pending=Path(td)/name
            source=next((src/name for src in sources if valid(src/name,tag)),None)
            if source:shutil.copyfile(source,pending)
            else:
                print('正在下载',name,flush=True)
                fetch(tag,pending)
            if not valid(pending,tag):raise OSError('文件校验失败 '+name)
            work.append((pending,target))
        for pending,target in work:
            if target.exists():shutil.copyfile(target,target.with_name(target.name+'.bak-'+str(time.time_ns())))
            pending.replace(target)
def readcfg(p):
    return json.loads(p.read_text('utf-8-sig'))
def find_alas(cfg):
    roots=[Path(cfg.get('log_dir') or 'logs').parent,ROOT.parent,ROOT.parent/'AzurLaneAutoScript']
    for letter in 'CDEFGHIJKLMNOPQRSTUVWXYZ':
        drive=Path(letter+':/')
        if __import__('ctypes').windll.kernel32.GetDriveTypeW(str(drive))!=3:continue
        roots.extend(drive/f for f in ('AzurLaneAutoScript','ALAS','Games/ALAS','Games/AzurLaneAutoScript'))
    if os.getenv('ALAS_HOME'):roots.insert(0,Path(os.environ['ALAS_HOME']))
    return next((p.resolve() for p in roots if (p/'module/os/map_data.py').is_file()),None)
def discover(alas,cfg):
    adb=serial=''
    if alas:
        candidate=alas/'toolkit/Lib/site-packages/adbutils/binaries/adb.exe'
        if candidate.is_file():adb=str(candidate)
        try:serial=str(readcfg(alas/'config/alas.json')['Alas']['Emulator']['Serial'])
        except (OSError,ValueError,KeyError,TypeError):pass
        if not re.fullmatch(r'(?:127\.0\.0\.1:|emulator-)\d{1,5}',serial):serial=''
    pt=cfg.get('pt_ocr',{})
    return pt.get('adb') or adb,pt.get('serial') or serial
def local_assets(alas):
    if not alas:return
    if not (DATA/'os_zones.json').exists():
        setup=ROOT/'tools/setup_local.py'
        res=subprocess.run([sys.executable,'-I','-B','-X','utf8',str(setup),'--alas',str(alas)],cwd=ROOT,capture_output=True,timeout=50,creationflags=subprocess.CREATE_NO_WINDOW)
        if res.returncode:print('海域表生成失败，可在设置后单独重试。')
    for name in ('Oil','Coin'):
        src=alas/'assets/stats_basic'/(name+'.png')
        dest=ROOT/'assets/icons'/(name.lower()+'.png')
        if not dest.exists() and src.is_file() and src.stat().st_size<1024*1024:
            write(dest,src.read_bytes())
def setup_dialog(cfg,alas,level):
    from PySide6 import QtWidgets as W
    app=W.QApplication.instance() or W.QApplication([])
    d=W.QDialog();d.setWindowTitle('ARM · 启动设置')
    d.setMinimumWidth(540)
    lay=W.QVBoxLayout(d)
    lay.addWidget(W.QLabel('<h2>ARM 设置</h2>已检测 Python 和运行依赖。缺少的模型会自动补齐。'))
    form=W.QFormLayout();lay.addLayout(form)
    path=W.QLineEdit(str(alas or ''));browse=W.QPushButton('浏览…')
    row=W.QHBoxLayout();row.addWidget(path);row.addWidget(browse)
    form.addRow('ALAS 目录',row)
    combo=W.QComboBox()
    for key,title in LEVELS.items():combo.addItem(title+('  · 已安装' if available(key) else ''),key)
    combo.setCurrentIndex(combo.findData(level));form.addRow('识别档位',combo)
    adb,serial=discover(alas,cfg)
    use=W.QCheckBox('启用读屏，仅限自己已授权的模拟器')
    pt=cfg.get('pt_ocr',{})
    use.setChecked(bool(pt.get('adb') and pt.get('serial')))
    lay.addWidget(use)
    devices=W.QFormLayout();lay.addLayout(devices)
    engine=W.QLineEdit(adb);device=W.QLineEdit(serial)
    devices.addRow('ADB 程序',engine);devices.addRow('设备序列号',device)
    def choose():
        folder=W.QFileDialog.getExistingDirectory(d,'选择 ALAS 根目录',path.text())
        if folder:
            path.setText(folder)
            a,s=discover(Path(folder),{})
            engine.setText(a);device.setText(s)
    browse.clicked.connect(choose)
    def toggle():
        engine.setEnabled(use.isChecked());device.setEnabled(use.isChecked())
    use.toggled.connect(toggle);toggle()
    shortcut=W.QCheckBox('创建桌面快捷方式');shortcut.setChecked(not CFG.exists())
    lay.addWidget(shortcut)
    lay.addWidget(W.QLabel('不勾选读屏时只读日志。留空 ALAS 目录也能启动，之后可在设置中补填。'))
    buttons=W.QDialogButtonBox(W.QDialogButtonBox.Ok|W.QDialogButtonBox.Cancel)
    buttons.button(W.QDialogButtonBox.Ok).setText('保存并启动')
    def accept():
        folder=Path(path.text().strip()) if path.text().strip() else None
        if folder and not (folder/'module/os/map_data.py').is_file():
            return W.QMessageBox.warning(d,'请检查路径','请选择包含 module/os/map_data.py 的 ALAS 目录。')
        if use.isChecked() and not (Path(engine.text().strip()).is_file() and device.text().strip()):
            return W.QMessageBox.warning(d,'请检查设备','请填写有效的 ADB 路径和设备序列号，或取消勾选读屏。')
        d.accept()
    buttons.accepted.connect(accept);buttons.rejected.connect(d.reject);lay.addWidget(buttons)
    if not d.exec():raise SystemExit(3)
    folder=Path(path.text().strip()) if path.text().strip() else None
    if folder and (folder!=alas or cfg.get('log_dir') in ('logs','',None)):cfg['log_dir']=str(folder/'log')
    cfg.setdefault('pt_ocr',{}).update(adb=engine.text().strip() if use.isChecked() else '',serial=device.text().strip() if use.isChecked() else '')
    return folder,combo.currentData(),shortcut.isChecked()
def main():
    check='--check' in sys.argv
    setup='--setup' in sys.argv
    fresh=not CFG.exists()
    cfg=readcfg(ROOT/'config.example.json' if fresh else CFG)
    wanted=PREF.read_text('ascii').strip() if PREF.exists() else ''
    level=wanted if wanted in LEVELS else next((k for k in LEVELS if available(k)),'medium')
    if check:
        alas=find_alas(cfg)
        a,s=discover(alas,cfg)
        print('ALAS',bool(alas),'ADB',bool(a and Path(a).is_file()),'serial',bool(s),'OCR',level if available(level) else 'missing','zones',(DATA/'os_zones.json').is_file())
        return
    shortcut=False
    alas=None
    if fresh or setup:
        alas=find_alas(cfg)
        alas,level,shortcut=setup_dialog(cfg,alas,level)
    if not available(level):
        try:
            sources=[ROOT/'bin/ocr_models/ppocr-v6',ROOT.parent/'AzurPilot/bin/ocr_models/ppocr-v6']
            if alas:sources.extend([alas/'assets/ppocr',alas.parent/'AzurPilot/bin/ocr_models/ppocr-v6'])
            install_model(level,sources)
        except (OSError,ValueError) as exc:
            print('模型准备失败，保留已有模型或日志模式。运行 Setup.cmd 重试。',type(exc).__name__)
            if not (fresh or setup):
                return
    if fresh or setup:
        DATA.mkdir(exist_ok=True)
        if available(level):write(PREF,level.encode('ascii'))
        if not fresh:shutil.copyfile(CFG,DATA/('config-before-'+str(time.time_ns())+'.json'))
        write(CFG,json.dumps(cfg,ensure_ascii=False,indent=2).encode('utf8'))
        try:local_assets(alas)
        except (OSError,subprocess.TimeoutExpired):print('未能补齐本地素材，可稍后再试。')
        if shortcut:
            from desktop_link import create
            try:create()
            except (OSError,ValueError) as exc:print('快捷方式未更新',exc)
if __name__=='__main__':main()
