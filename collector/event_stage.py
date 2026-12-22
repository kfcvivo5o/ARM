"""Read visible stage labels from 1280x720 CN game frames without a campaign table."""
import re
import unicodedata
import numpy as np
from . import ppocr

# Fixed English STAGE heading above each blue label, 51 x 7. No position or level list.
_LETTERS = (
    '011111110011111111000001100000011111111000011111110',
    '010000010000001000000010100000010000001000010000000',
    '011111100000001000000110010000010000000000011110000',
    '011111110000001000000100011000010001111000011110000',
    '000000010000001000001111111000010000001000010000000',
    '100000010000001000001111111100010000001000010000000',
    '111111110000001000011000000110011111111000011111110',
)
_reference = np.array([[int(x) for x in row] for row in _LETTERS],dtype=np.float32)
_reference -= _reference.mean()
_reference /= np.linalg.norm(_reference)

def headings(im):
    a=np.asarray(im.crop((128,120,1230,626)).convert('L'),dtype=np.int16)
    h,w=a.shape
    # Thin horizontal strokes on the first line, with a dark pixel just below.
    def offset(x,y):
        return a[y:y+h-6,x:x+w-50]
    mask=((offset(4,0)-offset(4,1)>25)&(offset(12,0)-offset(12,1)>20)&
          (offset(34,0)-offset(34,1)>20)&(offset(47,6)-offset(47,5)>20))
    ys,xs=np.nonzero(mask)
    if not len(xs) or len(xs)>3000:return []
    sub=np.lib.stride_tricks.sliding_window_view(a,(7,51))[ys,xs].astype(np.float32)
    sub-=sub.mean(axis=(1,2),keepdims=True)
    scores=(sub*_reference).sum((1,2))/np.maximum(1,np.linalg.norm(sub,axis=(1,2)))
    hits=[]
    for i in np.argsort(-scores):
        if scores[i]<.62:break
        x,y=int(xs[i])+128,int(ys[i])+120
        if all(abs(x-a)>18 or abs(y-b)>10 for a,b in hits):hits.append((x,y))
    return hits


_CODE = r'(?:SP[1-9]?|EXTRA|EX|[A-Z]{1,2}[1-9][0-9]?)'
_TITLE = r'[\u3400-\u9fff][\u3400-\u9fffA-Za-z0-9·“”！!？?、，。—…-]{1,17}'
_LINE = re.compile(r'('+_CODE+r')[-:·]?('+_TITLE+r'|「'+_TITLE+r'」)$')
def clean(text):
    return re.sub(r'\s+','',unicodedata.normalize('NFKC',text))

def read(im,rect):
    text,confidence=ppocr.get().read(im.crop(rect))
    return clean(text),confidence

def stage_line(im,rect):
    txt,conf=read(im,rect)
    match=_LINE.fullmatch(txt)
    if match and conf>=.90:
        code='EX' if match[1]=='EXTRA' else match[1]
        return code+' '+match[2].strip('「」')
    return ''

def label(im,x,y):
    first=stage_line(im,(x-3,y+22,min(x+206,1280),y+50))
    second=stage_line(im,(x-2,y+23,min(x+226,1280),y+49))
    if first and first==second:return first
    third=stage_line(im,(x-3,y+22,min(x+158,1280),y+50))
    return third if third and third in (first,second) else ''

def red_label(im,xy):
    x,y=xy
    rgb=np.asarray(im.crop((x-6,y+20,x+105,y+55)).convert('RGB'),dtype=np.int16)
    return bool((rgb[:,:,0] > np.maximum(rgb[:,:,1],rgb[:,:,2])+25).mean()>.32)

def overview(im,hits,red):
    title,score=read(im,(207,65,475,108))
    if not (score>=.88 and re.fullmatch(r'[\u3400-\u9fffA-Za-z0-9·「」“”！!？?、，。—…-]{2,22}',title)):
        title='活动选关'
    special=re.search(r'(?:·|[.])(SP|EX)$',title,re.I)
    if len(hits)==1 and special:
        return title,hits[0],special[1].upper()
    stages=[]
    for x,y in hits:
        state,c=read(im,(x-89,y+20,x-24,y+54))
        if c>=.78 and re.fullmatch(r'CLEAR[!！]?',state.upper()):continue
        if c<.85 or not re.fullmatch(r'[0-9]{1,2}%',state):
            return title,None,''
        stages.append((x,y))
    if len(stages)==1:return title,stages[0],'pending'
    # A single red hard-mode node among cleared normal ones is highlighted,
    # but does not establish that the player entered it.
    if not stages and len(red)==1 and len(hits)>1:return title,red[0],'hard'
    return title,None,''

def selected_dialog(im,get_names):
    """On a preparation popup, only trust a number and title seen together."""
    button=np.asarray(im.crop((974,497,1094,525)).convert('RGB')).mean((0,1))
    if np.max(np.abs(button-[247,222,158]))>35:return ''
    # Scan bright single-line headings in the upper part of the preparation panel.
    a=np.asarray(im.crop((142,76,1120,310)).convert('L'))
    y,x=np.where(a>212)
    if not len(y):return ''
    ys=np.flatnonzero(np.bincount(y,minlength=len(a))>12)
    bands=np.split(ys,np.where(np.diff(ys)>2)[0]+1)
    for band in [b for b in bands if 14<=len(b)<=40][:3]:
        xs=np.flatnonzero((a[band,:]>212).sum(0)>2)
        if not len(xs):continue
        for part in np.split(xs,np.where(np.diff(xs)>28)[0]+1):
            if len(part)<40 or part[-1]-part[0]>410:continue
            rect=(int(part[0])+136,int(band[0])+71,int(part[-1])+150,int(band[-1])+83)
            t=stage_line(im,rect)
            if t and t in get_names():return t
    return ''

class EventStage:
    """Per-session visual context. Keep the map display independent of PT collection."""
    def __init__(self):
        self.clear()

    def clear(self):
        self.chapter=self.next_stage=self.selected=''
        self.caption=''
        self.names=set()
        self.unread=[]
        self.map_at=self.active_at=self.scan_at=0.
        self.last_signature=None
        self.pending=None
        self.scene=''
        self.need_more=False
        self.last_view=''
        self.last_at=0.

    def publish(self,text,now):
        self.scene=text
        self.last_at=now

    def display(self,now):
        if not self.scene or not 0<=now-self.last_at<=12:return ''
        return self.scene

    def known_names(self):
        # Defer OCR on cleared levels until a replay selection actually needs it.
        for crop in self.unread:
            name=label(crop,3,0)
            if name:self.names.add(name)
        self.unread=[]
        return self.names

    def watch(self,im,kind,now,has_pt=False,archives=False):
        """Runs only from the screenshot worker; no extra ADB calls."""
        self.need_more=False
        if archives or kind in ('主界面','活动商店','行动力补给') or kind.startswith('大世界 '):
            self.clear()
            return
        if self.last_at and (now-self.last_at>120 or
                (self.last_view=='battle' and now-self.active_at>240)):self.clear()
        if kind in ('战斗中','战斗结算'):
            if self.selected and 0<now-self.active_at<180:
                self.publish(self.selected,now)
            else:self.publish('',now)
            self.last_view='battle'
            return
        if kind not in ('关卡地图',''):
            self.clear()
            return
        # The tactical bar sometimes disappears from the resource classifier.
        # Require the back arrow and visible heading before OCR on an unknown page.
        header_visible=kind=='关卡地图' or (
            75<=sum(im.crop((33,48,87,57)).convert('L').histogram()[181:])<=170
            and sum(im.crop((122,13,176,41)).convert('L').histogram()[181:])>=250)
        # The small STAGE labels do not move with background animations.
        hits=headings(im) if header_visible or has_pt else []
        if hits and len(hits)<=10:
            red=sorted(xy for xy in hits if red_label(im,xy))
            sig=((tuple(sorted(hits)),tuple(red)),im.crop((213,71,468,101)).convert('L').resize((20,5)).tobytes())
            prev=self.last_signature
            same=prev and sig[0]==prev[0] and sum(abs(a-b) for a,b in zip(sig[1],prev[1]))<600
            if self.last_view=='overview' and same and now-self.scan_at<5 and not self.pending:
                self.publish(self.scene,now)
                self.map_at=now
                return
            if not has_pt:
                tab,score=read(im,(123,61,475,110))
                if score<.86 or not re.match(r'^E[.]?X[.]?',tab,re.I):
                    self.clear()
                    return
            self.scan_at=now
            self.last_signature=sig
            self.selected=''
            self.last_view='overview'
            self.map_at=now
            chapter,point,role=overview(im,hits,red)
            stage=label(im,*point) if point else ''
            if role in ('SP','EX') and not stage.startswith(role+' '):stage=''
            if role=='hard' and not re.match(r'^[CD][1-9][0-9]? ',stage):stage=''
            if self.chapter!=chapter:
                self.names.clear()
                self.next_stage=''
                self.pending=None
            if self.chapter!=chapter or not same:
                # Include cleared levels so that a replay can be recognised too.
                self.unread=[im.crop((x-3,y,min(1280,x+226),y+50))
                             for x,y in hits if (x,y)!=point or not stage]
                self.names=set()
                if stage:self.names.add(stage)
            self.chapter=chapter
            if stage and stage!=self.next_stage:
                if self.pending and self.pending[0]==stage and 0<now-self.pending[1]<8:
                    self.next_stage=stage
                    self.names.add(stage)
                    self.pending=None
                else:
                    self.next_stage=''
                    self.pending=(stage,now)
                    self.need_more=True
            else:
                self.pending=None
                self.next_stage=stage
            prefix={'pending':'待通关 ','hard':'困难 '}.get(role,'')
            self.caption=prefix+self.next_stage if self.next_stage else chapter
            self.publish(self.caption,now)
            return
        if self.last_view=='overview' and self.chapter and now-self.map_at<50:
            if choice:=selected_dialog(im,self.known_names):
                self.selected=choice
                self.active_at=now
                self.publish(choice,now)
                self.last_view='selected'
                return
        if not header_visible:return
        header,c=read(im,(117,7,365,51))
        if header.startswith(('建造','船坞','仓库','编队','科研','装备','商店','任务','收藏','委托','出击')):
            short,score=read(im,(116,8,181,45))
            if score>.93 and short==header[:2]:
                header,c=short,score
        if c>=.84 and header.startswith('出击'):
            self.clear()
            if has_pt:
                self.publish('活动选关',now)
            else:self.clear()
            return
        if c>=.83 and header.startswith(('建造','船坞','仓库','编队','科研','装备','商店','任务','收藏','委托','活动汇总')):
            self.clear()
            self.publish(re.match(r'[\u3400-\u9fff]+',header)[0],now)
            return
        timed=bool(re.match(r'限时[:：]?[0-9]',header)) and c>=.75
        if not timed and _LINE.fullmatch(header):
            direct=stage_line(im,(116,7,370,48))
            if direct and direct==stage_line(im,(116,10,402,47)):
                self.selected=direct
        if timed or (self.selected and (self.last_view=='selected' or _LINE.fullmatch(header))):
            if self.last_view=='overview' and now-self.map_at>50:
                self.clear()
            self.last_view='tactical'
            self.active_at=now
            self.pending=None
            hint=self.caption
            self.publish(self.selected or hint or '限时地图',now)
        else:
            self.clear()


