"""Repeat labelled local PNG fixtures without contacting a device or saving history."""
import sys,json,time,statistics
from pathlib import Path
from PIL import Image
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
from collector import ppocr,screen,event_stage
if len(sys.argv)!=2:raise SystemExit('Usage: python tools/replay.py fixtures/cases.json')
path=Path(sys.argv[1]).resolve()
cases=json.loads(path.read_text('utf-8-sig'))
if not cases:raise SystemExit('No cases')
m=ppocr.get()
if not m.ok:raise SystemExit('Install a compatible local OCR model and dictionary first.')
m.read(Image.new('RGB',(128,32)));m.clear_cache()
class Count:
    def __init__(self,raw):self.raw=raw;self.n=0
    def run(self,*args,**kwargs):
        self.n+=1
        return self.raw.run(*args,**kwargs)
m.session=Count(m.session)
timings=[];errors=0
for i,case in enumerate(cases):
    image_path=(path.parent/case['file']).resolve()
    if not image_path.is_relative_to(path.parent) or image_path.suffix.lower()!='.png':
        raise SystemExit('Use local PNGs below the manifest folder.')
    with Image.open(image_path) as src:
        if src.size!=(1280,720):raise SystemExit('Expected 1280x720')
        im=src.convert('RGB')
    reader=event_stage.EventStage()
    for j in range(3):
        t=100+i*7+j*2
        start=time.perf_counter();cpu=time.process_time()
        screen.pt_marker(im)
        k=screen.page_type(im)
        keys={'pt','oil','coin'} if k in ('关卡地图','主界面') else {'pt_hold'} if k=='活动商店' else {'yellow','ap'} if k.startswith('大世界') else set()
        vals=screen.read_from_image(None,im,{},keys=keys)
        reader.watch(im,k,t,'pt' in vals)
        timings.append((1000*(time.perf_counter()-start),1000*(time.process_time()-cpu)))
        got={key:v[0] for key,v in vals.items()}
        got.update(page=k,scene=reader.display(t))
        for key,want in case['expect'].items():
            if key not in {'pt','pt_hold','oil','coin','ap','yellow','page','scene'}:raise ValueError(key)
            if key=='scene' and j<2:continue
            if got.get(key)!=want:
                errors+=1;print(i,j,key,'expected',want,'got',got.get(key))
print('cases',len(cases),'frames',len(timings),'errors',errors,'inferences',m.session.n)
for label,rows in [('all',timings),('first',timings[::3]),('repeat',[x for i,x in enumerate(timings) if i%3])]:
    print(label,'mean wall ms, CPU ms',*[round(statistics.mean(col),1) for col in zip(*rows)])
raise SystemExit(int(errors>0))
