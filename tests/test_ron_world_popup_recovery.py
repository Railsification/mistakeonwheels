# tests/test_ron_world_popup_recovery.py
from __future__ import annotations

__version__ = '1.0.0'

import sys
import unittest
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1] / 'tools' / 'ron_burgundy'
sys.path.insert(0, str(ROOT))
from navigation import NavigationEngine
from screen_state import (recognize_fast, classify_screen,
                          world_announcement_candidate, world_announcement_text)


def frame(popup=False):
    picture = Image.new('RGB', (1200, 1920), (105, 120, 132))
    paint = ImageDraw.Draw(picture)
    # Stable World Map footer always remains visible under the announcement.
    paint.rectangle((0, 1840, 1200, 1920), fill=(80, 122, 173))
    if popup:
        paint.rectangle((235, 530, 964, 1575), fill=(210, 165, 65))
        paint.rectangle((302, 715, 902, 1435), fill=(234, 205, 151))
        paint.rectangle((215, 600, 987, 685), fill=(200, 145, 56))
    return picture


class Tablet:
    def __init__(self, popup=False, close_on_back=True, package='com.gof.global'):
        self.popup = popup
        self.close_on_back = close_on_back
        self.package = package
        self.backs = 0
        self.taps = []
        self.launches = []

    def screen(self):
        return frame(self.popup)

    def foreground_package(self):
        return self.package

    def back(self):
        self.backs += 1
        if self.close_on_back:
            self.popup = False

    def tap(self, x, y):
        self.taps.append((x, y))

    def launch_game(self, package):
        self.launches.append(package)
        return True


def reader(image):
    if world_announcement_candidate(image):
        return 'Sunfire Castle Occupied!'
    # The title crop does not include a footer; detect the large golden card.
    sample = image.getpixel((image.width//2, image.height//2))
    return 'Sunfire Castle Occupied!' if sample[0] > 185 and sample[1] > 130 else ''


class PopupRecovery(unittest.TestCase):
    def navigator(self, tablet, read_text=reader):
        return NavigationEngine(tablet, sleep=lambda _: None, read_text=read_text)

    def test_gold_modal_over_world_is_detected_instead_of_world(self):
        image = frame(True)
        self.assertEqual(recognize_fast(image), 'world')
        self.assertTrue(world_announcement_candidate(image))
        self.assertEqual(self.navigator(Tablet(True)).state(image), 'world_announcement')
        self.assertEqual(classify_screen('Sunfire Castle Occupied!', image), 'world_announcement')

    def test_announcement_recovery_sends_one_back_then_verifies_world(self):
        tablet = Tablet(True)
        nav = self.navigator(tablet)
        self.assertTrue(nav.recover_world())
        self.assertEqual(tablet.backs, 1)
        self.assertEqual(tablet.taps, [])
        self.assertFalse(tablet.popup)
        self.assertEqual(nav.state(), 'world')

    def test_normal_world_not_dismissed_and_avoids_ocr(self):
        tablet = Tablet(False)
        def forbidden_ocr(_):
            raise AssertionError('Normal map should not cause OCR')
        nav = self.navigator(tablet, read_text=forbidden_ocr)
        self.assertTrue(nav.recover_world())
        self.assertEqual(tablet.backs, 0)

    def test_similar_gold_without_title_is_not_dismissed(self):
        tablet = Tablet(True)
        nav = self.navigator(tablet, read_text=lambda _: 'Welcome to Sunfire Castle')
        self.assertTrue(nav.recover_world())
        self.assertEqual(tablet.backs, 0)

    def test_back_that_does_not_close_popup_stops_after_one_attempt(self):
        tablet = Tablet(True, close_on_back=False)
        nav = self.navigator(tablet)
        self.assertFalse(nav.recover_world())
        self.assertEqual(tablet.backs, 1)
        self.assertEqual(tablet.taps, [])

    def test_unrelated_foreground_does_not_receive_back(self):
        tablet = Tablet(True, package='com.android.settings')
        nav = self.navigator(tablet)
        self.assertFalse(nav.recover_world())
        self.assertEqual(tablet.backs, 0)
        self.assertEqual(tablet.taps, [])

    def test_announcement_requires_full_title(self):
        for title in ('Sunfire Castle', 'Occupied!', 'Help All', 'Confirm purchase'):
            self.assertFalse(world_announcement_text(title))
        self.assertTrue(world_announcement_text('Sunfire Castle Occupied!'))
        self.assertTrue(world_announcement_text('SUNFIRE-CASTLE  OCCUPIED'))

    def test_recover_chat_clears_verified_announcement_before_navigation(self):
        tablet = Tablet(True)
        nav = self.navigator(tablet)
        self.assertFalse(nav.recover_chat(max_actions=2))
        self.assertEqual(tablet.backs, 1)
        self.assertEqual(len(tablet.taps), 1)  # second step is normal World->Chat


if __name__ == '__main__':
    unittest.main()
