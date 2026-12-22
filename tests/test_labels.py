"""Offline run/log regression. No emulator or local profile required."""
import unittest
from pathlib import Path
import sys
import tempfile
from unittest.mock import Mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from collector import labels, monitor
import run


class Display:
    drain = run.App.drain
    activity = run.App.activity
    alas_alive = run.App.alas_alive
    current_task = current_stage = current_page = _page_kind = ""
    _os_zone = _log_zone = None
    _os_zone_ts = 0
    in_event_map = in_os = event_task = False
    status = "运行中"

    def __init__(self):
        self.pt_scope = Mock(on_map=False)
        self._stage_reader = Mock(selected="")
        self._stage_reader.display.return_value = ""
        self.runtime = run.Runtime(".")

    def replay(self, lines):
        self.runtime.kind = "run"
        self.drain(lines, bootstrap=True)
        return self.activity()


class LabelTests(unittest.TestCase):
    run_b3 = 'Campaign run: event="event_20260101_cn", name=b3'

    def test_event(self):
        d = Display()
        d._stage_reader.display.return_value = "限时地图"
        for task in ("GemsFarming", "EventB", "Event2"):
            result = d.replay(["Scheduler: Start task " + chr(96) + task, self.run_b3,
                               "Page switch: page_main -> page_campaign_menu",
                               "Page switch: page_campaign_menu -> page_event",
                               "[Stage] b3, d1, d2"])
            self.assertEqual(result, ("B3", "自动"))
            d._stage_reader.display.return_value = "活动名称·下篇"
            self.assertEqual(d.activity(), ("B3", "自动"))
        self.assertNotEqual(d.replay(["Page switch: page_event -> page_main"])[0], "B3")
        self.assertFalse(d.current_stage)

    def test_lifecycle(self):
        d = Display()
        self.assertEqual(d.replay([self.run_b3])[0], "B3")
        d.status = "已停止"
        self.assertNotEqual(d.activity()[0], "B3")
        d.status = "运行中"
        self.assertEqual(d.replay(["Scheduler: End task", "Scheduler: Start task " + chr(96) + "Research",
                                    "Page switch: page_main -> page_research"])[0], "科研")
        self.assertEqual(d.replay(["Continue task " + chr(96) + "GemsFarming", self.run_b3])[0], "B3")
        self.assertEqual(d.replay(['Campaign run: event="campaign_main", name=campaign_15_1'])[0], "主线 15-1")
        self.assertEqual(d.replay(["Scheduler: End task"])[0], "未知")

    def test_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "log.txt"
            lines = ["Continue task " + chr(96) + "GemsFarming", self.run_b3, "BATTLE_0"]
            path.write_text("".join(f"2025-01-01 10:00:0{i}.000 | INFO | {v}\n" for i,v in enumerate(lines)), encoding="utf8")
            d = Display()
            seed = monitor.seed(path, path.stat().st_size, d.runtime)
            self.assertEqual(d.replay(seed), ("B3", "自动"))

    def test_codes(self):
        for raw, expected in (("a1", "A1"), ("t10", "T10"), ("sp", "SP"), ("extra","EX"), ("event_folder",""), ("b3_x","")):
            self.assertEqual(labels.campaign_code(self.run_b3.replace("b3",raw)), expected)
        self.assertEqual(labels.campaign_code("[Stage] b3, d1, d2"), "")
        self.assertEqual(labels.campaign_code('Campaign run: event="war_archives_test", name=d3'), "")
        self.assertEqual(labels.visual_label("B3 关卡名","B3 关卡名"), "B3")
        self.assertEqual(labels.visual_label("困难 D3 关卡名",""), "困难 D3 关卡名")

    def test_history_and_unknowns(self):
        self.assertEqual(labels.page_label("page_new_unknown", "Foo"), "未知")
        self.assertEqual(labels.page_label("page_reshmenu", "Research"), "科研大厅")
        stages = [(1,"2-4"),(4,"B3"),(7,"D1")]
        self.assertEqual(labels.history_label("GemsFarming", stages, 3, 7), "B3")
        self.assertEqual(labels.history_label("Research", stages, 2, 4), "科研")
        self.assertEqual(labels.history_label("Event", stages, 3, 8), "活动图")
        self.assertEqual(labels.history_label("Foo", [], 3, 8), "其他任务")

