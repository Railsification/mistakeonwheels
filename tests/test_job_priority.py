# tests/test_job_priority.py
import sys, unittest, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools' / 'ron_burgundy'))
import ron_control


class Priority(unittest.TestCase):
    def test_chat_send_jumps_queue(self):
        import inspect
        src = inspect.getsource(ron_control.ControlStore.next_job)
        self.assertIn("WHEN 'chat_send' THEN 0", src)
        self.assertIn("WHEN 'help_control' THEN 1", src)


if __name__ == '__main__':
    unittest.main()
