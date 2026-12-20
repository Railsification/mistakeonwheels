# tests/test_help_cooldown.py
import sys, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools' / 'ron_burgundy'))
import dashboard


class HelpSpamClick(unittest.TestCase):
    def test_every_frame_gets_a_target_no_cooldown(self):
        obj = object.__new__(dashboard.LocalController)
        obj.conf = {}
        with mock.patch('healer.help_all_target', return_value=[600, 1700]):
            hits = [obj.help_all_press_target(object()) for _ in range(50)]
        self.assertTrue(all(h == [600, 1700] for h in hits))


if __name__ == '__main__':
    unittest.main()
