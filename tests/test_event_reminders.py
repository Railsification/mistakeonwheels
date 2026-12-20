# tests/test_event_reminders.py
import json, sys, tempfile, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools' / 'ron_burgundy'))
import event_reminders as er
from ron_control import ControlStore

UTC = timezone.utc
NOW = datetime(2026, 10, 26, 12, 0, tzinfo=UTC)


def row(title, end, start=None, now=NOW):
    return {'title': title, 'status': 'times_from_popup', 'time_evidence': 'detail_popup',
            'duration_source': 'game', 'observed_utc': (now - timedelta(hours=2)).isoformat(),
            'start_utc': (start or end - timedelta(days=3)).isoformat(), 'end_utc': end.isoformat()}


class EndWarnings(unittest.TestCase):
    def test_merc_prestige_24h_then_1h(self):
        end = datetime(2026, 10, 27, 12, 0, tzinfo=UTC)
        r = row('Mercenary Prestige', end)
        cfg = er.config({})
        n24 = er.end_notices(r, {}, cfg, end - timedelta(hours=24) + timedelta(minutes=10))
        self.assertEqual(len(n24), 1)
        self.assertIn('ends in about 24 h', n24[0]['data']['summary'])
        self.assertEqual(n24[0]['data']['title'], 'Mercenary Prestige — ending reminder')
        n1 = er.end_notices(r, {}, cfg, end - timedelta(hours=1) + timedelta(minutes=10))
        self.assertEqual([x['data']['summary'].split('about ')[1][:4] for x in n1], ['1 h '])
        self.assertNotEqual(n24[0]['id'], n1[0]['id'])
        self.assertEqual(er.end_notices(r, {}, cfg, end - timedelta(hours=10)), [])   # between warnings

    def test_adjustable_hours_per_event_and_global(self):
        end = datetime(2026, 10, 27, 12, 0, tzinfo=UTC)
        r = row('Mercenary Prestige', end)
        rules = {er.KEY: {'end_hours': [12]}}
        self.assertEqual(len(er.end_notices(r, rules, er.config(rules), end - timedelta(hours=12) + timedelta(minutes=10))), 1)
        self.assertEqual(er.end_notices(r, rules, er.config(rules), end - timedelta(hours=24) + timedelta(minutes=10)), [])
        rules['Mercenary Prestige'] = {'end_hours': [6, 0.5]}
        got = er.end_notices(r, rules, er.config(rules), end - timedelta(minutes=30) + timedelta(minutes=5))
        self.assertIn('30 min', got[0]['data']['summary'])

    def test_not_selected_or_switched_off_posts_nothing(self):
        end = datetime(2026, 10, 27, 12, 0, tzinfo=UTC)
        when = end - timedelta(hours=24) + timedelta(minutes=10)
        other = row('Lucky Wheel', end)
        self.assertEqual(er.end_notices(other, {}, er.config({}), when), [])
        rules = {'Lucky Wheel': {'end_on': True}}
        self.assertEqual(len(er.end_notices(other, rules, er.config(rules), when)), 1)
        off = {'Mercenary Prestige': {'end_on': False}}
        self.assertEqual(er.end_notices(row('Mercenary Prestige', end), off, er.config(off), when), [])

    def test_unknown_end_never_guessed(self):
        r = {'title': 'Mercenary Prestige', 'observed_utc': (NOW - timedelta(hours=1)).isoformat()}
        self.assertEqual(er.end_notices(r, {}, er.config({}), NOW), [])

    def test_late_notice_is_dropped_not_flooded(self):
        end = datetime(2026, 10, 27, 12, 0, tzinfo=UTC)
        self.assertEqual(er.end_notices(row('Mercenary Prestige', end), {}, er.config({}),
                                        end - timedelta(hours=22)), [])

    def test_bad_saved_values_fall_back_to_defaults(self):
        cfg = er.config({er.KEY: {'end_hours': 'x', 'digest': {'hour': 99, 'minute': -3}, 'selected': 5}})
        self.assertEqual(cfg['end_hours'], [24, 1])
        self.assertEqual((cfg['digest']['hour'], cfg['digest']['minute']), (0, 30))
        self.assertIn('Mercenary Prestige', cfg['selected'])


class Stores(unittest.TestCase):
    def test_frostdragon_store_window_and_one_hour_warning(self):
        end = datetime(2026, 10, 28, 1, 0, tzinfo=UTC)
        r = row('Frostdragon Tyrant', end, start=end - timedelta(hours=217))
        r['observed_utc'] = (end - timedelta(days=5)).isoformat()
        now = end - timedelta(hours=1) + timedelta(minutes=10)
        got = er.end_notices(r, {}, er.config({}), now)
        self.assertEqual(len(got), 1)
        self.assertIn('store closes in about 1 h', got[0]['data']['summary'])
        self.assertIn('Finalise your purchases', got[0]['data']['summary'])
        # 55 h window: open 2 days before the end, not before.
        cfg = er.config({})
        self.assertTrue(er.store_lines([r], {}, cfg, end - timedelta(hours=40)))
        self.assertFalse(er.store_lines([r], {}, cfg, end - timedelta(hours=60)))
        self.assertFalse(er.store_lines([r], {}, cfg, end + timedelta(minutes=1)))

    def test_store_window_adjustable(self):
        end = datetime(2026, 10, 28, 1, 0, tzinfo=UTC)
        r = row('Frostdragon Tyrant', end)
        r['observed_utc'] = (end - timedelta(days=5)).isoformat()
        rules = {'Frostdragon Tyrant': {'shop_window_hours': 30}}
        self.assertFalse(er.store_lines([r], rules, er.config(rules), end - timedelta(hours=40)))
        self.assertTrue(er.store_lines([r], rules, er.config(rules), end - timedelta(hours=20)))

    def test_store_lines_join_daily_reminders(self):
        notes = [{'data': {'summary': 'Check Arena.'}}]
        out = er.with_store_lines(notes, ['Store open: X closes in 5 h.'])
        self.assertIn('Store open: X closes in 5 h.', out[0]['data']['summary'])
        self.assertEqual(er.with_store_lines([{'data': {'summary': 'a'}}], [])[0]['data']['summary'], 'a')

    def test_store_reminders_can_be_switched_off(self):
        end = datetime(2026, 10, 28, 1, 0, tzinfo=UTC)
        r = row('Frostdragon Tyrant', end)
        r['observed_utc'] = (end - timedelta(days=5)).isoformat()
        rules = {er.KEY: {'store': {'on': False}}}
        cfg = er.config(rules)
        self.assertEqual(er.end_notices(r, rules, cfg, end - timedelta(minutes=50)), [])
        self.assertEqual(er.store_lines([r], rules, cfg, end - timedelta(hours=10)), [])


class Briefing(unittest.TestCase):
    def test_daily_briefing_contents_and_window(self):
        now = datetime(2026, 10, 26, 0, 40, tzinfo=UTC)
        merc = row('Mercenary Prestige', datetime(2026, 10, 27, 0, 0, tzinfo=UTC), now=now)
        fdt = row('Frostdragon Tyrant', datetime(2026, 10, 26, 20, 0, tzinfo=UTC), now=now)
        note = er.digest_notice([merc, fdt], {}, er.config({}), now)
        self.assertIsNotNone(note)
        text = note['data']['summary']
        self.assertIn('Ending soon', text)
        self.assertIn('Mercenary Prestige', text)
        self.assertIn('store closes', text)
        self.assertTrue(note['data']['briefing'])
        self.assertEqual(note['data']['title'], 'Event briefing')
        self.assertIsNone(er.digest_notice([merc], {}, er.config({}), datetime(2026, 10, 26, 0, 10, tzinfo=UTC)))  # before time
        self.assertIsNone(er.digest_notice([merc], {}, er.config({}), datetime(2026, 10, 26, 15, 0, tzinfo=UTC)))  # too late in day

    def test_briefing_off_and_empty(self):
        now = datetime(2026, 10, 26, 0, 40, tzinfo=UTC)
        merc = row('Mercenary Prestige', datetime(2026, 10, 27, 0, 0, tzinfo=UTC), now=now)
        off = {er.KEY: {'digest': {'on': False}}}
        self.assertIsNone(er.digest_notice([merc], off, er.config(off), now))
        self.assertIsNone(er.digest_notice([], {}, er.config({}), now))

    def test_custom_time(self):
        rules = {er.KEY: {'digest': {'hour': 6, 'minute': 0}}}
        now = datetime(2026, 10, 26, 6, 5, tzinfo=UTC)
        merc = row('Mercenary Prestige', datetime(2026, 10, 27, 0, 0, tzinfo=UTC), now=now)
        self.assertIsNotNone(er.digest_notice([merc], rules, er.config(rules), now))
        self.assertIsNone(er.digest_notice([merc], rules, er.config(rules), now.replace(hour=0, minute=40)))


class Queueing(unittest.TestCase):
    def test_due_reminders_queues_once_and_survives_second_call(self):
        end = datetime.now(UTC).replace(microsecond=0) + timedelta(hours=1, minutes=-3)
        # inside the 1 h window (jitter is at most 2 minutes)
        with tempfile.TemporaryDirectory() as d:
            store = ControlStore(Path(d) / 'c.sqlite3')
            r = row('Mercenary Prestige', end + timedelta(minutes=0), now=datetime.now(UTC))
            r['end_utc'] = (datetime.now(UTC) + timedelta(hours=1)).replace(microsecond=0).isoformat()
            store.db.execute('INSERT OR REPLACE INTO observed VALUES (?,?,?,?)',
                             ('k1', 'Mercenary Prestige', json.dumps(r), datetime.now(UTC).isoformat()))
            store.db.commit()
            now = datetime.fromisoformat(r['end_utc']) - timedelta(minutes=50)
            first = store.due_reminders(now=now)
            titles = [p['data'].get('title') for p in store.pending(50)]
            self.assertIn('Mercenary Prestige — ending reminder', titles)
            second = store.due_reminders(now=now + timedelta(minutes=1))
            titles2 = [p['data'].get('title') for p in store.pending(50)]
            self.assertEqual(titles2.count('Mercenary Prestige — ending reminder'), 1)
            plan = store.reminder_plan(now=now)
            self.assertTrue(any(x['event'] == 'Mercenary Prestige' for x in plan['upcoming']))
            store.close()

    def test_old_rule_hours_key_is_honoured(self):
        # /ron rule writes reminder_hours_before_end; the Pi used to read only *_minutes_*.
        import inspect, ron_control
        self.assertIn('reminder_hours_before_end', inspect.getsource(ron_control.ControlStore.due_reminders))


if __name__ == '__main__':
    unittest.main()
