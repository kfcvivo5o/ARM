"""Build optional local resources. Never download models or execute ALAS source."""
import argparse,ast,json,sys
from pathlib import Path
from PIL import Image
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
from collector import screen,ppocr
spec={
 'main':{'main_coin_icon':screen.MAIN_ICON_BOX, 'lobby_menu':screen.LOBBY_BOX},
 'event':{'event_coin_icon':screen.EVENT_ICON_BOX,'stage_map_modes':screen.MAP_MODES_BOX},
 'battle':{'battle_cancel':screen.BATTLE_BOX},
 'shop':{'shop_activity':screen.SHOP_TITLE},
}
parser=argparse.ArgumentParser()
for name in [*spec,'alas']:
    parser.add_argument('--'+name,type=Path)
args=parser.parse_args()
if args.alas:
    src=args.alas/'module/os/map_data.py'
    tree=ast.parse(src.read_text('utf-8-sig'))
    match=next((n for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='DIC_OS_MAP' for t in n.targets)),None)
    if not match:parser.error('DIC_OS_MAP not found. Check your ALAS version.')
    raw=ast.literal_eval(match.value)
    zones={}
    for i,row in raw.items():
        name=row['cn'];level=row['hazard_level']
        if not isinstance(name,str) or not isinstance(level,int):parser.error('Unexpected map format')
        kind='港口' if i in (*range(8),154) else ('侵蚀一' if level==1 else '短猫')
        zones[name]=dict(id=i,hazard=level,kind=kind)
    if not zones:parser.error('Empty map table')
    target=root/'data/os_zones.json'
    target.parent.mkdir(exist_ok=True)
    if target.exists():parser.error('Back up and move data/os_zones.json before regeneration.')
    target.write_text(json.dumps(zones,ensure_ascii=False,indent=2),encoding='utf8')
    print('Local zones:',len(zones))
for name,targets in spec.items():
    src=getattr(args,name)
    if src:
        with Image.open(src) as img:
            if img.size!=(1280,720):parser.error('Use the original 1280x720 screenshot, with no emulator frame.')
            for tag,box in targets.items():
                f=root/'assets/templates'/(tag+'.png')
                if f.exists():parser.error('Move existing template first: '+f.name)
                f.parent.mkdir(parents=True,exist_ok=True)
                img.crop(box).convert('RGB').save(f)
    print(name, 'ready' if all((root/'assets/templates'/(tag+'.png')).is_file() for tag in targets) else 'missing')
print('OCR:',ppocr.best_available() if ppocr.get().ok else 'model or dictionary missing/unusable')

