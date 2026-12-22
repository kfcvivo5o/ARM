"""Offline checks. Use only generated pixels and invented resource observations."""
import unittest,time
from unittest.mock import Mock,patch
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from PIL import Image
from collector import ppocr,screen,schedule,event_stage,live_state
from collector.samples import Samples
from collector.state import State

class Rules(unittest.TestCase):
    def setUp(self):
        self.state=State()
        self.log=Mock()
        self.s=Samples(self.state,self.log)
        self.e=('visual',123)
        self.s.event(self.e)
        self.t=time.time()-6

    def point(self,t,v,event=None,key='pt'):
        self.s.frame(self.t+t,{key:(v,.99)},{key},'关卡地图' if key=='pt' else '活动商店',event or self.e)

    def test_independent_frames(self):
        self.point(0,750)
        self.point(0,750)
        self.assertIsNone(self.state.get('pt'))
        self.point(1,750)
        self.assertEqual(self.state.get('pt'),750)
        self.point(2,840,('visual',124))
        self.point(3,740)
        self.point(4,740)
        self.assertEqual(self.state.get('pt'),750)

    def test_hold_bound_and_zero(self):
        self.s.record('pt',500,self.t,'log')
        for i in (1,2):self.point(i,600,key='pt_hold')
        self.assertIsNone(self.state.get('pt_hold'))
        for i in (3,4):self.point(i,0,key='pt_hold')
        self.assertEqual(self.state.get('pt_hold'),0)

    def test_large_jump_requires_corroboration(self):
        self.s.record('pt',500,self.t,'log')
        for i in (1,2,3):self.point(i,8000)
        self.assertEqual(self.state.get('pt'),500)

    def test_rest_is_projection(self):
        self.s.record('ap',198,self.t-1800,'screen')
        self.assertEqual(self.s.ap_projection(self.t,'已停止').current,200)
        self.assertEqual(self.s.ap_projection(self.t,'运行中').current,198)
        self.assertEqual(self.state.get('ap'),198)

    def test_log_and_zone(self):
        self.assertEqual(live_state.classify('Scheduler: End task'), 'idle')
        with patch.object(schedule,'ZONES',{'示例区':{'hazard':1}}):
            self.assertEqual(schedule.zone_status('示例区-安全海域',''),'侵蚀一')
            self.assertEqual(schedule.zone_status('示例区-隐秘海域','OpsiDaily'),'隐藏海域')

    def test_stage_code(self):
        for raw,want in [('EXTRA「示例关」','EX 示例关'),('SP「测试关」','SP 测试关'),('D3第三关','D3 第三关'),('123','')]:
            with patch.object(event_stage,'read',return_value=(raw,.99)):
                self.assertEqual(event_stage.stage_line(None,None),want)

    def test_marker_is_not_pt(self):
        im=Image.new('RGB',(1280,720),'black')
        self.assertIsNone(screen.pt_marker(im))
        im.paste((248,210,22),(1210,110,1230,130))
        self.assertIsNotNone(screen.pt_marker(im))
        with patch.object(ppocr,'get') as get:
            get.return_value.read.return_value=('价格x300',.999)
            self.assertIsNone(screen.read_event_pt(im)[0])
            get.return_value.read.return_value=('累计:x300',.999)
            self.assertEqual(screen.read_event_pt(im)[0],300)

    def test_cache_key_and_eviction(self):
        r=ppocr.PPOCR(Path('missing-test.onnx'),Path('missing-test.txt'))
        r.session=Mock()
        r.input_name='x'
        r.session.run.return_value=[np.array([[[0.,1.]]])]
        r.charset=['blank','1']
        im=Image.new('RGB',(60,20))
        self.assertEqual(r.read(im),('1',1.0))
        self.assertEqual(r.read(im.copy()),('1',1.0))
        self.assertEqual(r.session.run.call_count,1)
        for i in range(1,70):
            im.putpixel((1,1),(i,0,0));r.read(im)
        self.assertEqual(r.session.run.call_count,70)
        self.assertLessEqual(len(r._results),64)
        r.clear_cache()
        self.assertFalse(r._results)

if __name__=='__main__':
    unittest.main()

