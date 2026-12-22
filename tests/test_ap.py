"""Offline AP regression tests with synthetic readings."""
import sys, time, unittest, io, json
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from collector import history, screen, samples, state
from collector.log_tail import parse_line, ApLogCheck
from collector.live_state import stamp

class ActionPoints(unittest.TestCase):
    def setUp(self):
        self.t = datetime(2025, 6, 9, 9).timestamp()
        self.s = samples.Samples(state.State(), Mock())

    def frame(self,i,v,box=None):
        t=self.t+i
        with patch.object(samples.time,'time',return_value=t+0.1):
            self.s.frame(t,{'ap':(v,.95,box)},{'ap'},'map',None)

    def test_double_read(self):
        ln='2025-06-09 09:00:00.100 | INFO | Action points: 702(1032), oil: 1234'
        for line in (ln,ln):
            self.s.log(dict(parse_line(line)),stamp(line))
            self.assertIsNone(self.s.ap_basis)
        self.assertEqual(self.s.s.get('oil'),1234)
        self.s.seed_ap(ln.replace('.100','.300'))
        self.assertEqual(self.s.ap_basis[1:],(702,330))
        self.assertNotIn('ap',dict(parse_line('Action points: 1001(1031)')))

    def test_replay(self):
        guard=ApLogCheck()
        out=io.StringIO()
        seen=set()
        for ms in ['100','300']:
            text='2025-06-09 09:00:00.'+ms+' | INFO | Action points: 620(830)'
            history._emit(out,seen,text[:19],text,guard)
            if ms=='100':self.assertFalse(out.getvalue())
        row=json.loads(out.getvalue().splitlines()[-1])
        self.assertEqual((row['k'],row['v'],row['current_ap']),('ap_total',830,620))

    def test_transient(self):
        self.s.log({'ap':103,'ap_total':243},self.t)
        for i,v in enumerate((198,198,198,98,98),1):
            self.frame(i,v)
        self.assertEqual(self.s.ap_projection(self.t+6,'运行中')[:2],(98,238))
        for i in range(7,14):self.frame(i,148)
        self.assertIsNone(self.s.ap_projection(self.t+14,'运行中').total)
        for i in (15,16):self.frame(i,148,90)
        self.assertEqual(self.s.ap_projection(self.t+616,'计划等待')[:2],(149,239))
        self.assertIsNone(self.s.ap_projection(self.t+31*86400,'已停止').total)

    def test_popup(self):
        with patch.object(screen,'is_ap_popup',return_value=True), patch.object(
                screen,'_ap_number',side_effect=[(710,.95),(7,.92),(4,.91),(2,.94)]):
            self.assertEqual(screen.read_ap_popup(None,None),(710,.91,540))

