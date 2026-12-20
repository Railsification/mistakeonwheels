# tests/test_ron_fast_popup_watch.py
from __future__ import annotations

__version__ = '1.0.0'

import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1] / 'tools' / 'ron_burgundy'
sys.path.insert(0, str(ROOT))
from dashboard import LocalController
from navigation import NavigationEngine
from test_ron_world_popup_recovery import Tablet, frame, reader


class StopAfterOne:
    def __init__(self):
        self.waits = 0

    def is_set(self):
        return self.waits > 0

    def wait(self, _duration):
        self.waits += 1
        return True


def controller_with_tablet(tablet):
    obj = LocalController.__new__(LocalController)
    obj.tablet = tablet
    obj.lock = threading.RLock()
    obj.conf = {'game_package': 'com.gof.global',
                'monitor_enabled': True,
                'world_chat_preview': {'enabled': True},
                'help': {'enabled': True, 'fast_only': True, 'fast_interval_ms': 300}}
    obj.recording = ''
    obj._next_world_popup_probe = 0.0
    obj._fast_scan_previous_start = None
    obj._fast_scan_cycle_ms = None
    obj._fast_scan_last_ms = None
    obj.error = ''
    obj.last_tick = 'Never'
    obj.journal_keys = {}
    obj.journal = SimpleNamespace(mark_run=lambda key, value: obj.journal_keys.__setitem__(key, value))
    obj.agent = SimpleNamespace(_navigator=lambda: NavigationEngine(
        tablet, sleep=lambda _: None, read_text=reader))
    obj.fast_help_step = lambda _: 'idle'
    obj.preview_checks = []
    obj.watch_world_chat_preview = lambda shot: obj.preview_checks.append(shot)
    obj.stop_flag = StopAfterOne()
    return obj


class FastPopupWatchTests(unittest.TestCase):
    def test_help_watcher_dismisses_popup_without_queued_job(self):
        tab = Tablet(popup=True)
        ctl = controller_with_tablet(tab)
        ctl.help_loop()
        self.assertEqual(tab.backs, 1)
        self.assertFalse(tab.popup)
        self.assertIn('__world_popup_recovered_utc', ctl.journal_keys)
        self.assertEqual(ctl.preview_checks, [])  # no stale popup preview sent for OCR
        self.assertEqual(ctl.stop_flag.waits, 1)

    def test_blocked_help_icon_cannot_be_tapped_beneath_popup(self):
        tab = Tablet(popup=True)
        ctl = controller_with_tablet(tab)
        ctl.fast_help_step = lambda _: tab.tap(777, 777) or 'opened'
        ctl.help_loop()
        self.assertEqual(tab.taps, [])
        self.assertEqual(tab.backs, 1)

    def test_monitor_off_never_touches_popup(self):
        tab = Tablet(popup=True)
        ctl = controller_with_tablet(tab)
        ctl.conf['monitor_enabled'] = False
        ctl.help_loop()
        self.assertTrue(tab.popup)
        self.assertEqual(tab.backs, 0)

    def test_world_map_does_not_trigger_recovery(self):
        tab = Tablet(popup=False)
        ctl = controller_with_tablet(tab)
        self.assertFalse(ctl.recover_world_popup_fast(frame(False)))
        self.assertEqual(tab.backs, 0)
        self.assertEqual(ctl.journal_keys, {})

    def test_unsupported_other_app_does_not_receive_back(self):
        tab = Tablet(popup=True, package='com.android.settings')
        ctl = controller_with_tablet(tab)
        self.assertFalse(ctl.recover_world_popup_fast(frame(True)))
        self.assertEqual(tab.backs, 0)

    def test_failed_dismissal_cooldown_prevents_back_spam(self):
        tab = Tablet(popup=True, close_on_back=False)
        ctl = controller_with_tablet(tab)
        self.assertFalse(ctl.recover_world_popup_fast(frame(True)))
        self.assertEqual(tab.backs, 1)
        self.assertFalse(ctl.recover_world_popup_fast(frame(True)))
        self.assertEqual(tab.backs, 1)

    def test_successful_recovery_allows_future_popup(self):
        tab = Tablet(popup=True)
        ctl = controller_with_tablet(tab)
        self.assertTrue(ctl.recover_world_popup_fast(frame(True)))
        tab.popup = True
        self.assertTrue(ctl.recover_world_popup_fast(frame(True)))
        self.assertEqual(tab.backs, 2)


if __name__ == '__main__':
    unittest.main()
