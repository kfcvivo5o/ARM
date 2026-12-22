"""Portable image settings. Selected files are read once, then saved inside ARM."""
import hashlib
import json
from pathlib import Path
from PySide6.QtCore import Qt, QSaveFile, QIODevice
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,
                               QFileDialog,QMessageBox,QFrame)

ROOT=Path(__file__).resolve().parents[1]
COIN='data/tray-icons/gold.png'
DEFAULT={'tray_icon':'assets/tray/gold.png','pet_normal':'assets/pet/pet_normal.png','pet_active':'assets/pet/pet_active.png'}

def atomic_save(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    f=QSaveFile(str(path))
    if not f.open(QIODevice.WriteOnly) or f.write(data)!=len(data) or not f.commit():
        raise OSError(f.errorString())

def commit_config(path,cfg):
    data=json.dumps(cfg,ensure_ascii=False,indent=2).encode('utf8')
    if path.exists():
        old=path.read_bytes()
        if old==data:return
        if not isinstance(json.loads(old.decode('utf-8-sig')),dict):
            raise ValueError('原设置损坏，已停止保存')
        atomic_save(path.parent/'data/settings-backup/config.previous.json',old)
    atomic_save(path,data)

def selected(cfg,legacy):
    values=cfg.get('appearance',{})
    if not isinstance(values,dict):values={}
    return {k:str(values.get(k,legacy if k=='tray_icon' else '') or '') for k in DEFAULT}

def resolve(key,value):
    if value and (ROOT/value).is_file():
        return str(ROOT/value)
    default=ROOT/DEFAULT[key]
    return str(default) if default.is_file() else ''

def decode(path):
    path=Path(path)
    if path.suffix.lower() not in ('.ico','.png','.jpg','.jpeg','.webp','.bmp'):
        raise ValueError('请选择 PNG、JPG、WebP、BMP 或 ICO 图片。')
    if path.stat().st_size>20*1024*1024:
        raise ValueError('请选择 20 MB 以内的图片。')
    raw=path.read_bytes()
    img=QImage.fromData(raw,path.suffix.lower()[1:])
    if img.isNull() or img.width()*img.height()>16000000:
        raise ValueError('无法读取图片或尺寸超过 1600 万像素。')
    if img.hasAlphaChannel():
        probe=img.scaled(160,160,Qt.KeepAspectRatio,Qt.SmoothTransformation)
        if not any(probe.pixelColor(x,y).alpha()>8 for y in range(probe.height()) for x in range(probe.width())):
            raise ValueError('图片完全透明或内容过小。')
    if max(img.width(),img.height())>1536:
        img=img.scaled(1536,1536,Qt.KeepAspectRatio,Qt.SmoothTransformation)
    img.setDevicePixelRatio(1.0)
    return img

def copy_image(img):
    from PySide6.QtCore import QBuffer
    out=QBuffer()
    if not out.open(QIODevice.WriteOnly) or not img.save(out,'PNG'):
        raise ValueError('图片转换失败。')
    data=bytes(out.data())
    path=ROOT/'data/appearance'/(hashlib.sha256(data).hexdigest()+'.png')
    if not path.is_file() or path.read_bytes()!=data:atomic_save(path,data)
    return path.relative_to(ROOT).as_posix()

class Images(QWidget):
    def __init__(self,values):
        super().__init__()
        self.values=dict(values)
        self.pending={}
        self.views={}
        body=QVBoxLayout(self)
        body.setContentsMargins(0,0,0,0)
        body.setSpacing(9)
        for key,name,tip in [('tray_icon','托盘图标','任务栏通知区域'),('pet_normal','静态图片','资源气泡收起时'),('pet_active','点击图片','资源气泡展开时')]:
            box=QFrame()
            box.setObjectName('imageBox')
            box.setStyleSheet('QFrame#imageBox {background:#fff;border:1px solid #dce1e8;border-radius:10px;}')
            line=QHBoxLayout(box)
            line.setContentsMargins(12,10,12,10)
            view=QLabel()
            view.setFixedSize(64,64)
            view.setAlignment(Qt.AlignCenter)
            view.setStyleSheet('background:#edf1f6;border-radius:8px;color:#405774')
            self.views[key]=view
            line.addWidget(view)
            labels=QVBoxLayout()
            labels.addWidget(QLabel('<b>'+name+'</b>'))
            hint=QLabel(tip)
            hint.setStyleSheet('color:#647284;')
            labels.addWidget(hint)
            line.addLayout(labels)
            line.addStretch()
            if key=='tray_icon' and (ROOT/COIN).is_file():
                b=QPushButton('物资')
                b.clicked.connect(lambda:self.reset('tray_icon',COIN))
                line.addWidget(b)
            b=QPushButton('选择图片…')
            b.clicked.connect(lambda _,k=key:self.pick(k))
            line.addWidget(b)
            b=QPushButton('恢复默认')
            b.clicked.connect(lambda _,k=key:self.reset(k))
            line.addWidget(b)
            body.addWidget(box)
            self.show_preview(key)
        note=QLabel('保存时自动复制图片，之后可移动原文件。上一次设置会保留备份。')
        note.setWordWrap(True)
        note.setStyleSheet('color:#526477;padding:4px;')
        body.addWidget(note)

    def show_preview(self,key):
        view=self.views[key]
        path=resolve(key,self.values[key])
        if key in self.pending:pm=QPixmap.fromImage(self.pending[key])
        elif path:pm=QPixmap(path)
        else:pm=QPixmap()
        view.clear()
        if pm.isNull():view.setText('航' if key=='tray_icon' else '默认')
        else:view.setPixmap(pm.scaled(56,56,Qt.KeepAspectRatio,Qt.SmoothTransformation))

    def reset(self,key,value=''):
        self.pending.pop(key,None)
        self.values[key]=value
        self.show_preview(key)

    def choose(self,key,path):
        img=decode(path)
        if key=='tray_icon':
            probe=img.scaled(64,64,Qt.KeepAspectRatio,Qt.SmoothTransformation)
            if not any(probe.pixelColor(x,y).alpha()>48 for y in range(probe.height()) for x in range(probe.width())):
                raise ValueError('图标缩小后过于透明，请选择更清晰的图片。')
        self.pending[key]=img
        self.show_preview(key)

    def pick(self,key):
        path,_=QFileDialog.getOpenFileName(self,'选择图片','','图片 (*.png *.jpg *.jpeg *.webp *.bmp *.ico)')
        if path:
            try:self.choose(key,path)
            except (ValueError,OSError) as e:QMessageBox.warning(self,'图片不可用',str(e))

    def save_copies(self):
        values=dict(self.values)
        for key,img in self.pending.items():
            values[key]=copy_image(img)
        return values
