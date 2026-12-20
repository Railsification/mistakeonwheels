# tests/test_help_preempts_scans.py
import sys, threading, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools' / 'ron_burgundy'))
import dashboard
from pi_agent import ScanPreempted, Tablet


class Preempt(unittest.TestCase):
    def test_scan_thread_is_interrupted_other_threads_are_not(self):
        t = Tablet(['true'])
        t.preempt_event = threading.Event()
        t.preempt_thread = threading.get_ident()
        t.adb('shell', 'true')                      # fine while not set
        t.preempt_event.set()
        with self.assertRaises(ScanPreempted):
            t.adb('shell', 'true')
        out = []
        def other():
            try:
                t.adb('shell', 'true'); out.append('ok')
            except BaseException as e:
                out.append(repr(e))
        th = threading.Thread(target=other); th.start(); th.join()
        self.assertEqual(out, ['ok'])               # Help thread itself is never interrupted

    def test_not_swallowed_by_except_exception(self):
        try:
            try:
                raise ScanPreempted()
            except Exception:
                self.fail('swallowed')
        except ScanPreempted:
            pass

    def test_peek_sets_flag_only_for_preemptible_scan_with_icon(self):
        c = object.__new__(dashboard.LocalController)
        c.conf = {'monitor_enabled': True}
        c._preempt = threading.Event(); c._last_preempt_peek = 0.0; c._last_preempt_set = 0.0
        c.tablet = mock.Mock(); c.journal = mock.Mock()
        cfg = {'template': 'x'}
        with mock.patch('healer.active_world_icon', return_value=True):
            c._preemptible = False
            c.peek_for_help_while_busy(cfg); self.assertFalse(c._preempt.is_set())   # chat send: never
            c._preemptible = True
            c.peek_for_help_while_busy(cfg); self.assertTrue(c._preempt.is_set())    # scan: yields


if __name__ == '__main__':
    unittest.main()
