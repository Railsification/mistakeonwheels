# tests/test_ron_queue_recovery.py
from __future__ import annotations
__version__ = '1.0.4'

import json
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1] / 'tools' / 'ron_burgundy'
sys.path.insert(0, str(ROOT))
from dashboard import LocalController
from ron_control import ControlStore


class DummyTablet:
    def __init__(self):
        self.taps = []
    def screen(self):
        return Image.new('RGB', (1200, 1920), (20, 20, 20))
    def tap(self, x, y):
        self.taps.append((x,y))
    def back(self):
        self.taps.append('back')


class QueueRecoveryTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        conf=json.loads((ROOT/'config.example.json').read_text())
        conf['data_dir']=str(self.root)
        conf['monitor_enabled']=True
        conf['help']['enabled']=True
        config=self.root/'config.json';config.write_text(json.dumps(conf))
        self.tablet=DummyTablet()
        self.ctrl=LocalController(config, tablet=self.tablet)
        self.addCleanup(self.ctrl.control.close)
        self.addCleanup(self.ctrl.journal.close)

    def _state(self, ident):
        # Share the store's lock with the monitor thread (sqlite connection is shared).
        with self.ctrl.control.lock:
            row = self.ctrl.control.db.execute('SELECT status FROM inbound WHERE id=?',(ident,)).fetchone()
        return row[0] if row else None

    def test_other_kind_ocr_does_not_hold_job_open(self):
        frame=self.tablet.screen()
        self.assertTrue(self.ctrl.agent.queue_screenshot('world_chat', frame))
        self.assertEqual(self.ctrl._job_pending_ocr('calendar'),0)
        self.assertEqual(self.ctrl._job_pending_ocr('task_list'),0)
        self.assertEqual(self.ctrl._job_pending_ocr('chat'),0)
        self.assertEqual(self.ctrl._job_pending_ocr('world_chat'),0)
        self.ctrl.control.incoming([{'id':'test_job_abcdef123','kind':'task_list'}])
        ident,_=self.ctrl.control.next_job()
        self.ctrl.control.job_status(ident,'processing')
        self.ctrl._finalize_processed_jobs()
        self.assertEqual(self._state(ident),'completed')

    def test_relevant_pending_ocr_keeps_job_processing(self):
        self.ctrl.agent.queue_screenshot('task_list', self.tablet.screen())
        self.ctrl.control.incoming([{'id':'test_job_abcdef124','kind':'task_list'}])
        ident,_=self.ctrl.control.next_job()
        self.ctrl.control.job_status(ident,'processing')
        self.ctrl._finalize_processed_jobs()
        self.assertEqual(self._state(ident),'processing')

    def test_explicit_task_job_is_serviced_even_when_fast_help_enabled(self):
        self.ctrl.control.incoming([{'id':'test_job_abcdef125','kind':'task_list'}])
        with (patch.object(self.ctrl.agent,'recover_navigation',return_value=True),
              patch.object(self.ctrl.agent,'scheduled',return_value=True) as scheduled,
              patch.object(self.ctrl.agent,'tick') as periodic):
            worker=threading.Thread(target=self.ctrl.monitor_loop,daemon=True)
            worker.start()
            until=time.monotonic()+3
            while time.monotonic()<until:
                if self._state('test_job_abcdef125')=='completed':
                    break
                time.sleep(.03)
            self.ctrl.stop_flag.set()
            worker.join(timeout=3)
        self.assertEqual(self._state('test_job_abcdef125'),'completed')
        scheduled.assert_called_once()
        # Help All parks on the Help page, so background checks wait while it is on.
        periodic.assert_not_called()

    def test_world_preview_forwards_bare_ron_command(self):
        self.ctrl.agent.queue_screenshot('world_chat', self.tablet.screen())
        with patch('dashboard.ocr_image',return_value='[XYZ] Rails: !ron status'):
            worker=threading.Thread(target=self.ctrl.offline_ocr_loop,daemon=True)
            worker.start()
            until=time.monotonic()+3
            while time.monotonic()<until:
                if self.ctrl.journal.db.execute("SELECT COUNT(*) FROM pending_ocr").fetchone()[0]==0:
                    break
                time.sleep(.03)
            self.ctrl.stop_flag.set();worker.join(timeout=3)
        lines=[r[0] for r in self.ctrl.journal.db.execute("SELECT text FROM events WHERE kind='chat'")]
        self.assertEqual(lines,['!ron status'])
        payloads=[json.loads(x[0]) for x in self.ctrl.control.db.execute("SELECT body FROM outbound")]
        self.assertTrue(any(p.get('kind')=='chat' and p.get('data',{}).get('text')=='!ron status' for p in payloads))

    def test_alliance_chat_posts_names_with_what_was_said(self):
        self.ctrl.agent.queue_screenshot('chat', self.tablet.screen())
        text='[APX|dx/dy\n= VIP9[APX|SabakSabak\n=\n@ [APXJAlaska TF 5000\nWa\nHi stinky\n[APX]Phoenix\n!ron status'
        with patch('dashboard.ocr_image',return_value=text):
            worker=threading.Thread(target=self.ctrl.offline_ocr_loop,daemon=True)
            worker.start()
            until=time.monotonic()+3
            while time.monotonic()<until:
                if self.ctrl.journal.db.execute("SELECT COUNT(*) FROM pending_ocr").fetchone()[0]==0:
                    break
                time.sleep(.03)
            self.ctrl.stop_flag.set();worker.join(timeout=3)
        payloads=[json.loads(x[0]) for x in self.ctrl.control.db.execute("SELECT body FROM outbound")]
        sent=[p['data']['text'] for p in payloads if p.get('kind')=='chat']
        self.assertEqual(sent,['[APX]Alaska TF 5000: Hi stinky','!ron status'])

    def test_missing_job_state_returns_none(self):
        self.assertIsNone(self.ctrl.control.job_state('does-not-exist'))

    def test_failed_scan_records_failure_and_services_next_job(self):
        """Regression for AttributeError: ControlStore had no job_state()."""
        self.ctrl.control.incoming([
            {'id':'test_job_failure_001', 'kind':'task_list'},
            {'id':'test_job_failure_002', 'kind':'mail'},
        ])
        from unittest.mock import MagicMock
        nav=MagicMock()
        nav.state.return_value='alliance_notice'
        with (patch.object(self.ctrl.agent,'recover_navigation',return_value=False),
              patch.object(self.ctrl.agent,'_navigator',return_value=nav),
              patch.object(self.ctrl.agent,'tick')):
            thread=threading.Thread(target=self.ctrl.monitor_loop, daemon=True)
            thread.start()
            deadline=time.monotonic()+4
            while time.monotonic()<deadline:
                if all(self._state(id)=='failed' for id in
                    ('test_job_failure_001','test_job_failure_002')):
                    break
                time.sleep(.03)
            self.ctrl.stop_flag.set()
            thread.join(timeout=3)
        self.assertEqual(self._state('test_job_failure_001'), 'failed')
        self.assertEqual(self._state('test_job_failure_002'), 'failed')
        receipts=[json.loads(r[0]) for r in self.ctrl.control.db.execute(
            'SELECT body FROM outbound')]
        self.assertTrue(any(x.get('kind')=='status'
          and x['data'].get('job_id')=='test_job_failure_001'
          and x['data'].get('status')=='failed' for x in receipts))

    def test_uncertain_chat_send_stays_uncertain(self):
        """Never replace an uncertain in-game chat send with failed."""
        from datetime import timedelta
        expiry=(datetime.now(timezone.utc)+timedelta(seconds=120)).isoformat()
        self.ctrl.conf['screens']['chat']['input_tap']=[200,1600]
        self.ctrl.conf['screens']['chat']['send_tap']=[1050,1600]
        self.ctrl.control.incoming([{'id':'test_send_uncertain_001','kind':'chat_send',
            'text':'Test message','expires_utc':expiry}])
        with (patch.object(self.ctrl.agent,'recover_navigation',return_value=True),
              patch.object(self.ctrl.agent,'send_chat',return_value=('uncertain','send unconfirmed')),
              patch.object(self.ctrl.agent,'tick')):
            thread=threading.Thread(target=self.ctrl.monitor_loop,daemon=True)
            thread.start()
            deadline=time.monotonic()+3
            while time.monotonic()<deadline:
                if self._state('test_send_uncertain_001')=='uncertain':break
                time.sleep(.03)
            self.ctrl.stop_flag.set();thread.join(timeout=3)
        self.assertEqual(self._state('test_send_uncertain_001'),'uncertain')

    def test_job_state_survives_reopen(self):
        ident='test_persistent_001'
        self.ctrl.control.incoming([{'id':ident,'kind':'calendar'}])
        self.ctrl.control.job_status(ident,'failed','navigation failed')
        from ron_control import ControlStore
        second=ControlStore(self.root/'ron-control.sqlite3')
        try:
            self.assertEqual(second.job_state(ident),'failed')
        finally:
            second.close()

    def test_unrelated_ocr_remains_durable_across_restart(self):
        self.ctrl.agent.queue_screenshot('world_chat', self.tablet.screen())
        file=self.root/'ron.sqlite3'
        from pi_agent import Journal
        other=Journal(file)
        try:
            self.assertIsNotNone(other.queued_ocr())
        finally:
            other.close()


if __name__=='__main__':unittest.main()
