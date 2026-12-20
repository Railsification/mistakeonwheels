# tests/test_green_ring.py
import sys, unittest
from pathlib import Path
from unittest import mock
from PIL import Image, ImageDraw
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools' / 'ron_burgundy'))
import healer


def screen(ring_at=None, badge=True):
    img = Image.new('RGB', (1200, 1920), (170, 175, 190))      # snowy map
    d = ImageDraw.Draw(img)
    if ring_at:
        cx, cy = ring_at
        d.rounded_rectangle((cx-70, cy-70, cx+70, cy+70), 18, fill=(245, 245, 240))
        d.ellipse((cx-52, cy-52, cx+52, cy+52), outline=(40, 110, 55), width=12)   # green ring
        d.ellipse((cx-30, cy-30, cx+30, cy+30), fill=(235, 190, 160))               # hands
        if badge:
            d.ellipse((cx+45, cy-75, cx+75, cy-45), fill=(200, 150, 40))
    return img


CFG = {'region': [500, 1480, 140, 140], 'tap': [570, 1550]}


class GreenRing(unittest.TestCase):
    def test_finds_ring_even_when_shaken_and_no_template(self):
        for dx, dy in ((0, 0), (18, -14), (-20, 12)):
            img = screen((570 + dx, 1550 + dy))
            c = healer.green_ring_center(img, CFG)
            self.assertIsNotNone(c, (dx, dy))
            self.assertLess(abs(c[0] - (570 + dx)), 25)
            self.assertLess(abs(c[1] - (1550 + dy)), 25)
            with mock.patch('screen_state.recognize_fast', return_value='world'):
                self.assertTrue(healer.active_world_icon(img, CFG))

    def test_empty_map_has_no_icon(self):
        img = screen(None)
        self.assertIsNone(healer.green_ring_center(img, CFG))
        with mock.patch('screen_state.recognize_fast', return_value='world'):
            self.assertFalse(healer.active_world_icon(img, CFG))

    def test_not_on_world_map_is_ignored(self):
        with mock.patch('screen_state.recognize_fast', return_value='alliance'):
            self.assertFalse(healer.active_world_icon(screen((570, 1550)), CFG))

    def test_small_green_dot_is_not_a_ring(self):
        img = screen(None)
        ImageDraw.Draw(img).ellipse((560, 1540, 575, 1555), fill=(40, 110, 55))
        self.assertIsNone(healer.green_ring_center(img, CFG))


if __name__ == '__main__':
    unittest.main()


class UnrecognisedScreen(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.img = screen((570, 1550))
        self.dir = tempfile.mkdtemp()
        x, y, w, h = CFG['region']
        self.tpl = str(Path(self.dir) / 't.png')
        self.img.crop((x, y, x + w, y + h)).save(self.tpl)
        self.cfg = dict(CFG, template=self.tpl)

    def test_unrecognised_screen_acts_when_ring_and_picture_agree(self):
        with mock.patch('screen_state.recognize_fast', return_value=None):
            self.assertTrue(healer.active_world_icon(self.img, self.cfg))

    def test_unrecognised_screen_needs_both(self):
        with mock.patch('screen_state.recognize_fast', return_value=None):
            self.assertFalse(healer.active_world_icon(self.img, CFG))           # no picture taught
            self.assertFalse(healer.active_world_icon(screen(None), self.cfg))  # nothing on screen

    def test_known_other_screen_never(self):
        with mock.patch('screen_state.recognize_fast', return_value='alliance'):
            self.assertFalse(healer.active_world_icon(self.img, self.cfg))
