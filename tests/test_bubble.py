"""Window positions in Qt logical pixels. No real desktop required."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QRect, QSize
from ui.bubble import bubble_layout


class BubbleLayout(unittest.TestCase):
    def test_top_and_bottom(self):
        area = QRect(0, 0, 1600, 900)
        pet = QRect(1490, 200, 80, 80)
        box, side, scale = bubble_layout(area, pet, QSize(155, 227))
        self.assertEqual((side, scale), ("below", 1))
        self.assertGreater(box.top(), pet.bottom())
        pet.moveBottom(area.bottom())
        box, side, _ = bubble_layout(area, pet, QSize(155, 227))
        self.assertEqual(side, "above")
        self.assertLess(box.bottom(), pet.top())

    def test_side_when_pet_is_large(self):
        area = QRect(0, 0, 1280, 680)
        for x, expected in [(4, "right"), (760, "left")]:
            pet = QRect(x, 84, 512, 512)
            box, side, scale = bubble_layout(area, pet, QSize(160, 256))
            self.assertEqual((side, scale), (expected, 1))
            self.assertFalse(box.intersects(pet))

    def test_corners_offsets_and_resize(self):
        for area in [QRect(0, 0, 1920, 1040), QRect(-1366, 32, 1366, 736),
                     QRect(50, -880, 1280, 840), QRect(0, 0, 640, 560)]:
            for n in (64, 73, 128, 256, 512):
                for dx in (0, .25, .5, .75, 1):
                    for dy in (0, .25, .5, .75, 1):
                        pet = QRect(area.left() + round(dx * (area.width() - n)),
                                    area.top() + round(dy * (area.height() - n)), n, n)
                        for content in (QSize(120, 140), QSize(190, 255), QSize(300, 370)):
                            box, _, scale = bubble_layout(area, pet, content)
                            self.assertTrue(area.contains(box))
                            self.assertFalse(box.intersects(pet))
                            self.assertTrue(0 < scale <= 1)

