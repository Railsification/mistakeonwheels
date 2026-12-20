# tests/test_ron_rescue.py
"""Rescue watchdog in tools/ron_map/ron_map_scan.py, against a scripted fake tablet.

Simulated only: it does not prove behaviour on the real game or tablet.
"""
__version__ = '1.6.0'

import importlib.util
import unittest
from pathlib import Path

try:
    import numpy as np  # noqa: F401
    import PIL  # noqa: F401
except ImportError:
    raise unittest.SkipTest('numpy and Pillow are needed')

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SHOTS = {name: np.asarray(Image.open(ROOT / 'tests/fixtures' / f'rescue_{file}.jpg').convert('RGB'))
         for name, file in (('quit', 'quit_box'), ('city', 'city'), ('chat', 'chat'))}
spec = importlib.util.spec_from_file_location('ron_map_scan_rescue', ROOT / 'tools/ron_map/ron_map_scan.py')
scan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scan)
scan.time.sleep = lambda s: None


class FakeDigits:
    def __init__(self, tablet):
        self.tablet = tablet

    def coordinates(self, rgb):
        return (500, 500) if self.tablet.on_map else None


class Tab:
    def __init__(self, world):
        self.w = world
        self.digits = FakeDigits(world)

    def connect(self):
        if self.w.gone:
            raise scan.TabletError('No tablet is connected to the Pi')

    def ask(self, command):
        self.w.commands.append(command)
        if command.startswith('input tap') and self.w.screen_name == 'chat':
            self.w.screen_name = 'city'
        elif command.startswith('input tap') and self.w.screen_name == 'quit':
            self.w.screen_name = 'city'
        elif command.startswith('input tap') and self.w.screen_name == 'city' and self.w.world_works:
            self.w.screen_name, self.w.on_map = None, True
        if 'dumpsys power' in command:
            return 'mWakefulness=Asleep' if self.w.asleep else 'mWakefulness=Awake'
        if 'dumpsys activity' in command:
            return ' ResumedActivity: ActivityRecord{1 u0 ' + self.w.front + '/.Main t1}'
        return ''

    def screen(self):
        if self.w.screen_name in SHOTS:
            return SHOTS[self.w.screen_name]
        return np.full((100, 60, 3), 160 if self.w.bright else 55, np.uint8)

    def abroad(self, rgb):
        return False

    def close(self):
        self.w.closed += 1


class World:
    def __init__(self):
        self.asleep, self.front, self.on_map, self.gone = False, scan.GAME, True, False
        self.bright, self.screen_name, self.world_works = True, None, False
        self.commands, self.closed = [], 0


class Hot:
    def __init__(self):
        self.told, self.looks, self.pictures = [], [], []

    def rescue_picture(self, data):
        self.pictures.append(data)
        return {'ok': True}

    def rescue(self, stage, detail):
        if stage == 'look':
            self.looks.append(detail)
        else:
            self.told.append(stage)
        return {'ok': True}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class RescueTests(unittest.TestCase):
    def setUp(self):
        self.world, self.hot, self.clock = World(), Hot(), Clock()
        self.r = scan.Rescue(self.hot, lambda: Tab(self.world), self.clock)

    def look(self):
        self.clock.t += 400
        return self.r.look()

    def test_never_touches_the_map(self):
        for _ in range(20):
            self.assertEqual(self.look(), 'home')
        self.assertFalse(any('keyevent 4' in c or 'force-stop' in c or 'monkey' in c for c in self.world.commands))
        self.assertEqual(self.hot.told, [])

    def test_wakes_a_sleeping_tablet(self):
        self.world.asleep = True
        self.assertEqual(self.look(), 'woke')
        self.assertTrue(any('keyevent 224' in c for c in self.world.commands))

    def test_opens_the_game_when_something_else_is_in_front(self):
        self.world.front = 'com.sec.android.app.launcher'
        self.assertEqual(self.look(), 'opened')
        self.assertTrue(any('monkey -p ' + scan.GAME in c for c in self.world.commands))
        self.assertEqual(self.hot.told, ['opened'])

    def test_real_screens_are_told_apart(self):
        self.assertTrue(scan.quit_box(SHOTS['quit']))
        self.assertFalse(scan.quit_box(SHOTS['city']))
        self.assertFalse(scan.dimmed(SHOTS['city']))
        self.assertTrue(scan.dimmed(SHOTS['quit']))
        self.assertTrue(scan.city_screen(SHOTS['city']))
        self.assertTrue(scan.chat_screen(SHOTS['chat']))
        for other in ('quit', 'chat'):
            self.assertFalse(scan.city_screen(SHOTS[other]))
        for other in ('quit', 'city'):
            self.assertFalse(scan.chat_screen(SHOTS[other]))

    def test_chat_gets_closed_then_world_then_home(self):
        self.world.on_map, self.world.screen_name, self.world.world_works = False, 'chat', True
        self.assertEqual([self.look(), self.look()], ['waiting', 'home'])
        taps = [c for c in self.world.commands if c.startswith('input tap')]
        h, w = SHOTS['chat'].shape[:2]
        x, y = map(int, taps[0].split()[2:])
        self.assertTrue(.05 * w - 3 <= x <= .13 * w and .018 * h - 3 <= y <= .038 * h)   # chat's back arrow
        self.assertEqual(len(taps), 2)
        self.assertFalse(any('keyevent 4' in c for c in self.world.commands))

    def test_quit_box_gets_cancel_then_world_then_home(self):
        self.world.on_map, self.world.screen_name, self.world.world_works = False, 'quit', True
        self.assertEqual([self.look(), self.look()], ['waiting', 'home'])
        taps = [c for c in self.world.commands if c.startswith('input tap')]
        self.assertEqual(len(taps), 2)
        h, w = SHOTS['quit'].shape[:2]
        x, y = map(int, taps[0].split()[2:])
        self.assertTrue(.22 * w - 3 <= x <= .40 * w and .607 * h - 3 <= y <= .628 * h)   # Cancel
        x, y = map(int, taps[1].split()[2:])
        self.assertTrue(.835 * w - 3 <= x <= .89 * w and .945 * h - 3 <= y <= .965 * h)  # World
        self.assertFalse(any('keyevent 4' in c for c in self.world.commands))
        self.assertEqual(self.hot.told, ['home'])

    def test_city_that_will_not_leave_gets_restart_then_stuck(self):
        self.world.on_map, self.world.screen_name = False, 'city'
        done = [self.look() for _ in range(7)]
        self.assertEqual(done, ['waiting', 'world', 'world', 'world', 'world', 'world', 'restarted'])
        taps = [c for c in self.world.commands if c.startswith('input tap')]
        self.assertEqual(len(taps), 15)                # three steps a look
        self.assertGreater(len(set(taps)), 1)          # a different spot each time
        self.assertFalse(any('keyevent 4' in c for c in self.world.commands))   # never Back on the city
        done = [self.look() for _ in range(9)]
        self.assertEqual(done.count('restarted'), 0)
        self.assertEqual(self.hot.told.count('stuck'), 1)
        self.clock.t += 2 * 60 * 60
        self.assertEqual(self.look(), 'restarted')

    def test_unknown_bright_screen_gets_back_not_a_tap(self):
        self.world.on_map = False
        self.assertEqual([self.look(), self.look()], ['waiting', 'back'])
        self.assertFalse(any(c.startswith('input tap') for c in self.world.commands))

    def test_dimmed_box_gets_back(self):
        self.world.on_map, self.world.bright = False, False
        self.assertEqual([self.look(), self.look()], ['waiting', 'back'])
        self.assertTrue(any(c == 'input keyevent 4' for c in self.world.commands))
        self.assertFalse(any(c.startswith('input tap') for c in self.world.commands))
        self.assertEqual(self.hot.told, ['back'])

    def test_sends_pictures_of_the_stuck_screen(self):
        self.world.on_map = False
        for _ in range(9):
            self.look()
        # Back, Back again, and one "stuck" (the restart look itself takes none).
        self.assertGreaterEqual(len(self.hot.pictures), 2)
        self.assertTrue(all(p.startswith(b'\xff\xd8') for p in self.hot.pictures))

    def test_reports_home_and_resets(self):
        self.world.on_map = False
        for _ in range(3):
            self.look()
        self.world.on_map = True
        self.assertEqual(self.look(), 'home')
        self.assertEqual(self.hot.told, ['back', 'home'])
        self.world.on_map = False
        self.assertEqual(self.look(), 'waiting')

    def test_no_tablet_is_not_a_crash(self):
        self.world.gone = True
        self.assertEqual(self.look(), 'no tablet')
        self.assertEqual(self.world.closed, 1)

    def test_report_failure_does_not_stop_the_rescue(self):
        def broken(stage, detail):
            raise OSError('offline')
        self.hot.rescue = broken
        self.world.front = 'com.sec.android.app.launcher'
        self.assertEqual(self.look(), 'opened')

    def test_every_look_is_logged(self):
        self.look()
        self.look()
        self.assertEqual(len(self.hot.looks), 2)
        self.assertTrue(self.hot.looks[0].startswith('home'))

    def test_two_frozen_scans_reopen_the_game(self):
        self.assertFalse(self.r.frozen())
        self.assertFalse(any('force-stop' in c for c in self.world.commands))
        self.assertTrue(self.r.frozen())
        self.assertTrue(any('force-stop ' + scan.GAME in c for c in self.world.commands))
        self.assertEqual(self.hot.told, ['restarted'])
        # Not again within two hours.
        self.assertFalse(self.r.frozen())
        self.assertFalse(self.r.frozen())
        self.assertEqual(sum('force-stop' in c for c in self.world.commands), 1)
        self.clock.t += 2 * 60 * 60 + 1
        self.r.lost = 1
        self.assertTrue(self.r.frozen())

    def test_looks_are_spread_at_random(self):
        gaps = set()
        for _ in range(5):
            before = self.clock.t + 400
            self.look()
            gaps.add(round(self.r.next_look - before))
        self.assertTrue(all(180 <= g <= 360 for g in gaps))
        self.assertGreater(len(gaps), 1)


class RescueModeTests(unittest.TestCase):
    def test_scanner_follows_hotbots_rescue_mode_and_is_off_by_default(self):
        hot = scan.HotBot()
        self.assertFalse(hot.rescue_on)
        hot.key = 'k'
        for reply, expected in (({'job': None, 'latest': '1.23.0', 'rescue': True}, True),
                                ({'job': None, 'latest': '1.23.0', 'rescue': False}, False),
                                ({'job': None, 'latest': '1.23.0'}, False)):     # older HotBot: OFF
            hot.call = lambda path, data=None, kind=None, key=None, timeout=60, r=reply: r
            hot.job()
            self.assertIs(hot.rescue_on, expected)


if __name__ == '__main__':
    unittest.main()
