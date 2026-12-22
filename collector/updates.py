"""ARM signed update channel. Only validated cumulative-PT coordinates are hot loaded."""
import base64, json, os, re, tempfile, time
from pathlib import Path
from urllib.request import build_opener, HTTPRedirectHandler, Request
from urllib.error import HTTPError

VERSION = "1.0.0"
DEFAULT = (1140, 103, 1279, 136)
INTERVAL = 300
LIMIT = 16384

def version(s):
    if not isinstance(s,str) or not re.fullmatch(r'(?:0|[1-9]\d{0,4})(?:\.(?:0|[1-9]\d{0,4})){2}',s):
        raise ValueError("无效版本号")
    return tuple(map(int,s.split('.')))

def encode(b):
    return base64.b64encode(b).decode('ascii')

def decode(b):
    return base64.b64decode(b,validate=True)

def atomic(path,data):
    path.parent.mkdir(exist_ok=True,parents=True)
    temp=None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
            temp=Path(f.name)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp,path)
    finally:
        if temp and temp.exists():temp.unlink()

def channel(root):
    f=root/'update-channel.json'
    if not f.is_file():return None
    d=json.loads(f.read_text('utf-8-sig'))
    if not d.get('repository'):return None
    return validate_channel(d)

def validate_channel(d):
    repo,branch=d['repository'],d['branch']
    if (not re.fullmatch(r'[\w-]{1,39}/[\w-][\w.-]{0,99}',repo,re.ASCII)
            or not re.fullmatch(r'[\w-][\w.-]{0,100}',branch,re.ASCII)
            or '..' in branch or len(decode(d['public_key']))!=32):
        raise ValueError("更新源格式无效")
    return d

def release_url(source,app):
    version(app)
    return f"https://github.com/{source['repository']}/releases/tag/v{app}"

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args):return None

def fetch(source,tag=None):
    url=f"https://raw.githubusercontent.com/{source['repository']}/refs/heads/{source['branch']}/arm-feed.json"
    req=Request(url,headers={'User-Agent':'ARM/'+VERSION,'Cache-Control':'no-cache'})
    if tag:req.add_header('If-None-Match',tag)
    try:
        with build_opener(NoRedirect()).open(req,timeout=9) as res:
            if res.status!=200:raise ValueError("响应状态异常")
            data=res.read(LIMIT+1)
            if len(data)>LIMIT:raise ValueError("清单过大")
            return data,res.headers.get('ETag')
    except HTTPError as exc:
        if exc.code==304 and tag:return None,tag
        raise

def verify(data,source):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    if len(data)>LIMIT:raise ValueError("清单过大")
    env=json.loads(data)
    if set(env)!={'data','sig'}:raise ValueError("签名格式异常")
    raw=decode(env['data'])
    Ed25519PublicKey.from_public_bytes(decode(source['public_key'])).verify(decode(env['sig']),raw)
    d=json.loads(raw)
    if not isinstance(d,dict) or set(d)!={'schema','repository','serial','app','pt','box','summary'}:
        raise ValueError("未知清单")
    if type(d['schema'])!=int or d['schema']!=1 or d['repository']!=source['repository']:
        raise ValueError("不兼容的更新源")
    version(d['app'])
    for k in ('pt','serial'):
        if type(d[k])!=int or not 1<=d[k]<10**12:raise ValueError("无效版本序号")
    box=d['box']
    if not isinstance(box,list) or len(box)!=4 or not all(type(v)==int for v in box):
        raise ValueError("更新坐标无效")
    x,y,r,b=box
    if not (1040<=x<r<=1280 and 65<=y<b<=190 and 100<=r-x<=210 and 24<=b-y<=60):
        raise ValueError("累计栏范围异常")
    if not isinstance(d['summary'],str) or len(d['summary'])>160:raise ValueError("版本说明过长")
    return d

def next_delay(errors,server_wait=0):
    return max(server_wait,min(3600,INTERVAL*(2**min(4,errors))))

class Store:
    """Keep both revisions and their high-water mark in one atomic file."""
    def __init__(self,folder,source,activate):
        self.path=folder/'state.json'
        self.source=source
        self.activate=activate
        self.state=dict(latest=None,current=None,previous=None,blocked=0,skip='',checked=0)
        self.recovered=False
        if self.path.exists():
            try:
                with self.path.open('rb') as f:
                    raw=f.read(4*LIMIT+1)
                if len(raw)>4*LIMIT:raise ValueError()
                d=json.loads(raw)
                if set(d)!=set(self.state) or type(d['blocked'])!=int or type(d['checked'])!=int:
                    raise ValueError()
                for k in ('previous','current','latest'):
                    if d[k] is not None:verify(d[k].encode('ascii'),source)
                self.state=d
            except Exception:
                self.recovered=True
        self.activate(self.box())

    def read(self,name='latest'):
        text=self.state[name]
        return verify(text.encode('ascii'),self.source) if text else None

    def box(self):
        pt=self.read('current')
        return tuple(pt['box']) if pt else DEFAULT

    def change(self,**values):
        old=self.state
        prev_box=self.box()
        new={**old,**values}
        persist=lambda d:atomic(self.path,json.dumps(d,separators=(',',':')).encode())
        persist(new)
        self.state=new
        try:
            if self.box()!=prev_box:self.activate(self.box())
        except Exception:
            self.state=old
            self.activate(prev_box)
            persist(old)
            raise

    def receive(self,data,auto):
        record=verify(data,self.source)
        prev=self.read()
        if prev:
            if record['serial']<prev['serial'] or record['pt']<prev['pt'] or version(record['app'])<version(prev['app']):
                raise ValueError("拒绝旧清单")
            if record['serial']==prev['serial'] and record!=prev:raise ValueError("版本序号重复")
            if record['pt']==prev['pt'] and record['box']!=prev['box']:raise ValueError("资源版本冲突")
        raw=data.decode('ascii')
        values=dict(latest=raw,checked=int(time.time()))
        cur=self.read('current')
        if auto and record['pt']>max(self.state['blocked'],cur['pt'] if cur else 0):
            values.update(current=raw,previous=self.state['current'])
        if values['latest']==self.state['latest'] and 'current' not in values:
            self.state['checked']=values['checked']
            return False
        self.change(**values)
        return 'current' in values

    def apply(self):
        last=self.read()
        cur=self.read('current')
        if not last or (cur and last['pt']<=cur['pt']):return False
        self.change(current=self.state['latest'],previous=self.state['current'],blocked=0)
        return True

    def rollback(self):
        current=self.read('current')
        if not current:return False
        self.change(current=self.state['previous'],previous=None,blocked=max(self.state['blocked'],current['pt']))
        return True

