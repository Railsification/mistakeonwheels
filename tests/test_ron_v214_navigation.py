# tests/test_ron_v214_navigation.py
"""Ron Pi v2.14.0: City -> World Map, the "Quit game?" box, chat timing and version report.

The City and "Quit game?" pictures are real tablet screenshots (winter UI, Dec 2026).
Simulated tablet only: this does not prove behaviour on the real game.
"""
from __future__ import annotations

__version__ = '1.1.0'

import random
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from PIL import Image, ImageDraw

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'tools' / 'ron_burgundy'))
import dashboard
import pi_agent
import screen_state
from navigation import NavigationEngine

FIX = REPO / 'tests' / 'fixtures'


def shot(name):
    return Image.open(FIX / f'rescue_{name}.jpg').convert('RGB').resize((1200, 1920))


def world():
    picture = Image.new('RGB', (1200, 1920), (105, 120, 132))
    ImageDraw.Draw(picture).rectangle((0, 1840, 1200, 1920), fill=(80, 122, 173))
    return picture


CITY_TEXT = 'Clear Exploration Stage 20 Exploration Heroes Backpack Shop Alliance World'
WORLD_TEXT = 'Events VIP Exploration Heroes Backpack Shop Alliance City'


class Tab:
    """City: World button -> World Map. Quit box: Cancel -> City. Back on City -> Quit box."""
    def __init__(self, shown):
        self.shown, self.taps, self.backs = shown, [], 0

    def screen(self):
        return {'world': world, 'city': lambda: shot('city'), 'quit': lambda: shot('quit_box')}[self.shown]()

    def tap(self, x, y):
        self.taps.append((x, y))
        if self.shown == 'city' and x > 1200 * .8 and y > 1920 * .93:
            self.shown = 'world'
        elif self.shown == 'quit' and x < 1200 * .45 and 1920 * .6 < y < 1920 * .64:
            self.shown = 'city'

    def back(self):
        self.backs += 1
        if self.shown == 'city':
            self.shown = 'quit'

    def foreground_package(self):
        return 'com.gof.global'


def reader(tab):
    """OCR stand-in: what the real labels on each screen say."""
    return lambda image: {'world': WORLD_TEXT, 'city': CITY_TEXT, 'quit': 'Confirmation Quit game? Cancel Confirm'}[tab.shown]


class ScreenReading(unittest.TestCase):
    def test_city_is_not_mistaken_for_the_world_map(self):
        self.assertEqual(screen_state.classify_screen(CITY_TEXT, shot('city')), 'city')
        self.assertEqual(screen_state.classify_screen(WORLD_TEXT, world()), 'world')

    def test_quit_box_is_recognised_from_pixels_and_text(self):
        self.assertTrue(screen_state.quit_dialog_visual(shot('quit_box')))
        for other in ('city', 'chat'):
            self.assertFalse(screen_state.quit_dialog_visual(shot(other)))
        self.assertFalse(screen_state.quit_dialog_visual(world()))
        self.assertEqual(screen_state.classify_screen('Confirmation Quit game? Cancel Confirm'), 'quit_dialog')


class ChatScreen(unittest.TestCase):
    """Both real winter-UI chat screenshots: the old pixel check missed one and read the other as Mail."""
    def test_real_chat_screens_are_chat_not_mail(self):
        for name in ('chat', 'chat_plain'):
            self.assertEqual(screen_state.recognize_fast(shot(name)), 'chat', name)
        for name in ('city', 'quit_box'):
            self.assertNotEqual(screen_state.recognize_fast(shot(name)), 'chat', name)

    def test_send_verifies_the_chat_screen_and_types(self):
        agent = object.__new__(pi_agent.Agent)
        tablet = unittest.mock.Mock()
        tablet.screen.return_value = shot('chat_plain')
        agent.tablet = tablet
        nav = NavigationEngine(tablet, sleep=lambda _: None)
        nav.recover_chat = lambda max_actions=5: True
        nav.recover_world = lambda max_actions=5: True
        agent._navigator = lambda: nav
        agent.profile = lambda kind: {'input_tap': [300, 1840], 'send_tap': [960, 1840]}
        agent._tap = lambda point: None
        agent._pause = lambda seconds: None
        agent.read = lambda kind: 'Ron: Help All is now ON.'
        self.assertEqual(agent.send_chat('Ron: Help All is now ON.')[0], 'completed')
        tablet.enter_text.assert_called_once_with('Ron: Help All is now ON.')


class GetsHome(unittest.TestCase):
    def test_city_taps_world_and_lands_on_the_world_map(self):
        tab = Tab('city')
        nav = NavigationEngine(tab, sleep=lambda _: None, read_text=reader(tab))
        self.assertTrue(nav.recover_world(max_actions=4))
        self.assertEqual(tab.shown, 'world')
        self.assertEqual(tab.backs, 0)            # never Back on the City (it opens Quit game?)
        x, y = tab.taps[0]
        self.assertTrue(1200 * .835 - 7 <= x <= 1200 * .89 + 7 and 1920 * .945 - 7 <= y <= 1920 * .965 + 7)

    def test_quit_box_gets_cancel_then_world(self):
        tab = Tab('quit')
        nav = NavigationEngine(tab, sleep=lambda _: None, read_text=reader(tab))
        self.assertTrue(nav.recover_world(max_actions=5))
        self.assertEqual(tab.shown, 'world')
        self.assertEqual(tab.backs, 0)
        self.assertEqual(len(tab.taps), 2)        # Cancel, then World

    def test_taps_land_on_different_spots(self):
        spots = set()
        for _ in range(6):
            tab = Tab('city')
            NavigationEngine(tab, sleep=lambda _: None, read_text=reader(tab)).recover_world(max_actions=3)
            spots.add(tab.taps[0])
        self.assertGreater(len(spots), 1)

    def test_taught_city_to_world_button_is_used_when_saved(self):
        tab = Tab('city')
        cal = {'buttons': {'world_toggle': {'rect': [.84, .94, .05, .03]}}}
        nav = NavigationEngine(tab, sleep=lambda _: None, read_text=reader(tab), calibration=cal)
        self.assertTrue(nav.recover_world(max_actions=3))
        x, y = tab.taps[0]
        self.assertTrue(1200 * .84 - 2 <= x <= 1200 * .89 + 2)


class ChatTiming(unittest.TestCase):
    def agent(self, interval=300):
        agent = object.__new__(pi_agent.Agent)
        agent._last_chat_capture_at = 0.0
        agent.control = unittest.mock.Mock()
        agent.control.setting.return_value = {'chat': {'enabled': True, 'interval_seconds': interval}}
        agent.last_job_detail = ''
        agent._chat_gap = None
        return agent

    def test_full_chat_check_every_four_to_six_minutes(self):
        agent = self.agent()
        nav = unittest.mock.Mock()
        nav.recover_chat.return_value = False
        agent._navigator = lambda: nav
        gaps = []
        clock = [10_000.0]
        with unittest.mock.patch.object(pi_agent.time, 'monotonic', lambda: clock[0]):
            for _ in range(40):
                agent.capture_chat()
                gaps.append(agent._chat_gap)
                clock[0] += 10
        self.assertTrue(all(240 <= g <= 360 for g in gaps))
        self.assertGreater(len(set(round(g) for g in gaps)), 1)
        # 400 seconds of 10-second ticks: opened once at the start, once after the gap.
        self.assertIn(nav.recover_chat.call_count, (1, 2))

    def test_default_interval_is_five_minutes(self):
        from ron_control import DEFAULT_SCHEDULE
        self.assertEqual(DEFAULT_SCHEDULE['chat']['interval_seconds'], 300)


class VersionReport(unittest.TestCase):
    def test_release_tag_is_read_from_the_install(self):
        with tempfile.TemporaryDirectory() as folder:
            tag = Path(folder) / '.release-tag'
            tag.write_text('ron-pi-v2.14.0\n')
            fake = Path(folder) / 'dashboard.py'
            with unittest.mock.patch.object(dashboard, '__file__', str(fake)):
                self.assertEqual(dashboard.pi_release(), 'ron-pi-v2.14.0')
            tag.write_text('junk')
            with unittest.mock.patch.object(dashboard, '__file__', str(fake)), \
                 unittest.mock.patch.object(dashboard, 'Path', side_effect=lambda p: Path(folder) / 'nothing' if str(p).startswith('/opt') else Path(p)):
                self.assertEqual(dashboard.pi_release(), '')


class RescueSwitch(unittest.TestCase):
    def test_dashboard_switch_is_sent_to_hotbot_and_shown(self):
        from ron_control import ControlStore
        with tempfile.TemporaryDirectory() as folder:
            store = ControlStore(Path(folder) / 'c.sqlite3')
            try:
                ctl = object.__new__(dashboard.LocalController)
                ctl.control = store
                ctl.set_rescue(True)
                self.assertTrue(store.setting('rescue_enabled'))
                sent = store.pending(10)
                self.assertEqual([(x['kind'], x['data']['enabled']) for x in sent], [('rescue', True)])
                with self.assertRaises(ValueError):
                    ctl.set_rescue('yes')
            finally:
                store.close()

    def test_hotbot_decides_rescue_mode_for_the_pi(self):
        from ron_control import ControlStore, HotBotLink
        with tempfile.TemporaryDirectory() as folder:
            store = ControlStore(Path(folder) / 'c.sqlite3')
            try:
                link = HotBotLink(store, 'https://example.invalid', 't')
                for reply, expected in (({'rescue': True}, True), ({'rescue': False}, False), ({}, False)):
                    link.request = lambda method, path, payload=None, timeout=30, r=reply: {**r, 'jobs': []}
                    store.seed_event_guides = lambda limit=8: None
                    link.once()
                    self.assertIs(store.setting('rescue_enabled', False), expected)
            finally:
                store.close()


if __name__ == '__main__':
    unittest.main()
