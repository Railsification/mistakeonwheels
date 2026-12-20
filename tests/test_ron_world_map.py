# tests/test_ron_world_map.py
from __future__ import annotations

__version__ = "1.0.2"

import json
import queue
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1] / 'tools' / 'ron_burgundy'
sys.path.insert(0, str(ROOT))
from dashboard import LocalController
from healer import help_all_target
from pi_agent import Journal, validate_config


class FakeTablet:
    def __init__(self, image=None):
        self.image = image or Image.new('RGB', (1200, 1920), '#111111')
        self.taps = []

    def screen(self):
        return self.image.copy()

    def tap(self, x, y):
        self.taps.append((x, y))


class WorldMapTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
        conf = json.loads((ROOT / 'config.example.json').read_text())
        conf['data_dir'] = str(self.path)
        conf['monitor_enabled'] = True
        conf['help']['enabled'] = True
        self.config = self.path / 'config.json'
        self.config.write_text(json.dumps(conf))
        self.tablet = FakeTablet()
        self.controller = LocalController(self.config, self.tablet)
        self.addCleanup(self.controller.control.close)
        self.addCleanup(self.controller.journal.close)

    def test_config_is_backward_compatible(self):
        older = json.loads(self.config.read_text())
        del older['world_chat_preview']
        validate_config(older)
        self.assertTrue(self.controller.conf['world_chat_preview']['enabled'])

    def test_watch_world_chat_without_opening_chat(self):
        frame = self.tablet.screen()
        self.assertTrue(self.controller.watch_world_chat_preview(frame))
        self.assertFalse(self.controller.watch_world_chat_preview(frame))
        self.assertEqual(self.tablet.taps, [])
        # The capture is already the preview crop, not a full-screen OCR job.
        cropped = self.controller._preview_queue.get_nowait()
        self.assertLess(cropped.height, frame.height // 5)
        self.controller._preview_queue.task_done()
        self.assertEqual(self.tablet.taps, [])

    def test_help_all_fast_path(self):
        frame = Image.new('RGB', (1200, 1920), (15, 55, 110))
        painter = ImageDraw.Draw(frame)
        painter.rectangle((70, 280, 850, 520), fill=(235, 195, 75))
        painter.rectangle((320, 1710, 940, 1830), fill=(45, 184, 40))
        self.assertIsNotNone(help_all_target(frame))
        self.controller.conf['help']['spam_seconds'] = 1
        self.assertEqual(self.controller.fast_help_step(frame), 'pressed')
        self.assertGreaterEqual(len(self.tablet.taps), 1)
        self.assertGreater(int(self.controller.journal.run_key('__help_press_count')), 0)

    def test_automatic_chat_menu_visit_is_skipped_with_preview_enabled(self):
        from unittest.mock import patch
        agent = self.controller.agent
        with (patch.object(agent, 'recover_navigation', return_value=True),
              patch.object(agent, 'check_schedule'),
              patch.object(agent, 'check_help'),
              patch.object(agent, 'check_task_banner'),
              patch.object(agent, 'capture_chat') as visit_chat,
              patch.object(agent, 'flush'),
              patch.object(agent, 'process_jobs')):
            # The strip is read constantly; full chat is still checked every 4-6
            # minutes (capture_chat throttles itself), with the strip on or off.
            agent.tick()
            visit_chat.assert_called_once_with()
            agent.conf['world_chat_preview']['enabled'] = False
            agent.tick()
            self.assertEqual(visit_chat.call_count, 2)

    def test_offline_preview_routes_exclamation_to_persistent_chat(self):
        frame = self.tablet.screen().crop((50, 1700, 1100, 1840))
        self.assertTrue(self.controller.agent.queue_screenshot('world_chat', frame))
        # One persistent worker iteration; intercept OCR to avoid requiring
        # installed Tesseract or real user screenshots for this unit test.
        with patch('dashboard.ocr_image', return_value='[ABC] member: !TESTCODE'):
            t = threading.Thread(target=self.controller.offline_ocr_loop, daemon=True)
            t.start()
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                with self.controller.lock:
                    remaining = self.controller.journal.db.execute(
                        'SELECT COUNT(*) FROM pending_ocr').fetchone()[0]
                if remaining == 0:
                    break
                time.sleep(.025)
            self.controller.stop_flag.set()
            t.join(timeout=3)
        self.assertEqual(remaining, 0)
        self.assertTrue(any('!TESTCODE' in text for (text,) in self.controller.journal.db.execute(
            "SELECT text FROM events WHERE kind='chat'")))
        self.assertEqual(self.controller.journal.db.execute(
            'SELECT COUNT(*) FROM pending_ocr').fetchone()[0], 0)
        # Outbox records survive service recreation; no duplicate event IDs.
        before = self.controller.journal.db.execute(
            "SELECT COUNT(*) FROM events WHERE kind='chat'").fetchone()[0]
        new_journal = Journal(self.path / 'ron.sqlite3')
        try:
            after = new_journal.db.execute(
                "SELECT COUNT(*) FROM events WHERE kind='chat'").fetchone()[0]
            self.assertEqual(after, before)
        finally:
            new_journal.close()

    def test_calibration_persists_across_restart(self):
        self.controller.set_world_chat_region([60, 1700, 1000, 170])
        conf = json.loads(self.config.read_text())
        self.assertEqual(conf['world_chat_preview']['region'], [60, 1700, 1000, 170])
        validate_config(conf)


if __name__ == '__main__':
    unittest.main()
