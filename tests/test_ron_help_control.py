# tests/test_ron_help_control.py
from __future__ import annotations

__version__ = '1.1.0'

import json
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1] / 'tools' / 'ron_burgundy'
sys.path.insert(0, str(ROOT))
import pi_agent
from dashboard import LocalController
from navigation import NavigationEngine
from ron_control import ControlStore


def world():
    picture = Image.new('RGB', (1200, 1920), (105, 120, 132))
    ImageDraw.Draw(picture).rectangle((0, 1840, 1200, 1920), fill=(80, 122, 173))
    return picture


def help_page():
    picture = Image.new('RGB', (1200, 1920), (20, 60, 120))
    ImageDraw.Draw(picture).rectangle((0, 280, 1200, 520), fill=(240, 200, 80))
    return picture


def unknown():
    return Image.new('RGB', (1200, 1920), (200, 40, 40))


class Tab:
    """Scripted tablet: Back on the Help page returns to the World Map."""
    def __init__(self, shown):
        self.shown, self.backs, self.taps = shown, 0, []

    def screen(self):
        return {'world': world, 'help': help_page, 'unknown': unknown}[self.shown]()

    def back(self):
        self.backs += 1
        if self.shown == 'help':
            self.shown = 'world'

    def tap(self, x, y):
        self.taps.append((x, y))

    def foreground_package(self):
        return 'com.gof.global'


class Typing(unittest.TestCase):
    def test_android_text_is_shell_quoted(self):
        calls = []
        tablet = pi_agent.Tablet(['adb'])
        tablet.adb = lambda *a, **k: calls.append(a)
        tablet.enter_text('Rally (all in)! #1?')
        self.assertEqual(calls[0][:3], ('shell', 'input', 'text'))
        self.assertEqual(calls[0][3], "'Rally%s(all%sin)!%s#1?'")

    def test_unsupported_characters_still_refused(self):
        with self.assertRaises(ValueError):
            pi_agent.Tablet(['adb']).enter_text("it's; rm -rf")


class HelpControlJobs(unittest.TestCase):
    def test_store_accepts_valid_and_rejects_malformed_help_control(self):
        with tempfile.TemporaryDirectory() as d:
            store = ControlStore(Path(d) / 'c.sqlite3')
            future = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()
            store.incoming([
                {'id': 'help_good', 'kind': 'help_control', 'enabled': True, 'expires_utc': future},
                {'id': 'help_bad1', 'kind': 'help_control', 'enabled': 'yes', 'expires_utc': future},
                {'id': 'help_bad2', 'kind': 'help_control', 'enabled': False},
            ])
            self.assertEqual(store.next_job(), ('help_good', 'help_control'))
            self.assertEqual(store.job_payload('help_good'), {'enabled': True, 'expires_utc': future})
            self.assertIsNone(store.job_state('help_bad1'))
            self.assertIsNone(store.job_state('help_bad2'))
            store.close()


def controller(conf, tablet=None):
    obj = LocalController.__new__(LocalController)
    obj.conf, obj.tablet, obj.lock = conf, tablet, threading.RLock()
    obj.marks, obj.reported = {}, []
    obj.journal = SimpleNamespace(mark_run=lambda k, v: obj.marks.__setitem__(k, v),
                                  run_key=lambda k: obj.marks.get(k))
    obj.saved = []
    obj.save = lambda: obj.saved.append(json.dumps(conf, sort_keys=True))
    obj.report_capabilities = lambda force=False: obj.reported.append(force)
    nav = NavigationEngine(tablet, sleep=lambda _: None, calibration=conf.get('calibration', {}))
    obj.agent = SimpleNamespace(_navigator=lambda: nav)
    return obj


class HelpAllApply(unittest.TestCase):
    def future(self, minutes=5):
        return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()

    def test_remote_on_persists_and_reports_even_when_help_page_is_closed(self):
        conf = {'help': {'enabled': False, 'interval_seconds': 600}, 'calibration': {'buttons': {}}}
        ctl = controller(conf, Tab('world'))
        ok, detail = ctl.apply_help_control({'enabled': True, 'expires_utc': self.future()})
        self.assertTrue(ok)
        self.assertTrue(conf['help']['enabled'])
        self.assertTrue(ctl.saved)
        self.assertEqual(ctl.reported, [True])
        # Ron never parks on the Help page any more; it answers Help from the World Map.
        self.assertIn('World Map', detail)
        self.assertEqual(ctl.tablet.taps, [])  # nothing is tapped when switching on

    def test_remote_off_and_expired_and_malformed(self):
        conf = {'help': {'enabled': True}, 'calibration': {'buttons': {}}}
        ctl = controller(conf, Tab('world'))
        self.assertEqual(ctl.apply_help_control({'enabled': False, 'expires_utc': self.future()})[0], True)
        self.assertFalse(conf['help']['enabled'])
        ctl.saved.clear()
        self.assertFalse(ctl.apply_help_control({'enabled': True, 'expires_utc': self.future(-5)})[0])
        self.assertFalse(ctl.apply_help_control({'enabled': 'on'})[0])
        self.assertEqual(ctl.saved, [])
        self.assertFalse(conf['help']['enabled'])

    def test_help_page_already_open_needs_no_navigation(self):
        conf = {'help': {'enabled': False}, 'calibration': {'buttons': {}}}
        ctl = controller(conf, Tab('help'))
        ok, detail = ctl.apply_help_control({'enabled': True, 'expires_utc': self.future()})
        self.assertTrue(ok)
        self.assertIn('World Map', detail)
        self.assertEqual(ctl.tablet.backs, 0)


class Navigation(unittest.TestCase):
    def test_help_page_is_recognised_and_left_with_one_verified_back(self):
        tab = Tab('help')
        nav = NavigationEngine(tab, sleep=lambda _: None)
        self.assertEqual(nav.state(help_page()), 'help_panel')
        self.assertTrue(nav.recover_world())
        self.assertEqual(tab.backs, 1)

    def test_world_map_is_not_mistaken_for_help_page(self):
        self.assertEqual(NavigationEngine(Tab('world'), sleep=lambda _: None).state(world()), 'world')

    def test_unknown_back_budget_is_replenished_instead_of_failing_forever(self):
        tab = Tab('unknown')
        nav = NavigationEngine(tab, sleep=lambda _: None)
        nav.budget_reset_seconds = 0.0
        for _ in range(6):
            nav.recover_world()
        self.assertGreater(tab.backs, 3)  # old code stopped at 3 for ever

    def test_budget_still_limits_back_presses_within_the_cooldown(self):
        tab = Tab('unknown')
        nav = NavigationEngine(tab, sleep=lambda _: None)
        nav.budget_reset_seconds = 3600.0
        for _ in range(6):
            nav.recover_world()
        self.assertEqual(tab.backs, 3)

    def test_reopen_help_requires_taught_buttons_and_never_guesses(self):
        tab = Tab('world')
        self.assertFalse(NavigationEngine(tab, sleep=lambda _: None).reopen_help_panel())
        self.assertEqual(tab.taps, [])


class DashboardLink(unittest.TestCase):
    def test_link_has_lan_address_port_and_key_or_is_omitted(self):
        import dashboard
        with tempfile.TemporaryDirectory() as d:
            original = dashboard.KEY_PATH
            dashboard.KEY_PATH = Path(d) / 'dashboard.key'
            try:
                link = dashboard.lan_dashboard_url(8765)
            finally:
                dashboard.KEY_PATH = original
        if link is not None:  # a sandbox without a network route legitimately returns None
            self.assertRegex(link, r'^http://(\d{1,3}\.){3}\d{1,3}:8765/\?token=[A-Za-z0-9_-]{10,}$')
            self.assertFalse(link.startswith('http://127.'))


    def test_page_has_switches_and_checklist_at_the_top(self):
        import dashboard
        page = dashboard.PAGE
        self.assertLess(page.index('id="switches"'), page.index('id="checklist"'))
        self.assertNotIn('id="teachpanel"', page)
        self.assertNotIn('id="advancedpanel"', page)
        for step in ('alliance_help_button', 'help_all_button', 'help_icon'):
            self.assertIn(step, page)
        self.assertIn('!ron dashboard', page)


class CalibrationSafetyNet(unittest.TestCase):
    def test_backup_then_restore_fills_only_missing_values(self):
        with tempfile.TemporaryDirectory() as d:
            template = Path(d) / 'alliance_help_template.png'
            Image.new('RGB', (30, 30)).save(template)
            good = {'data_dir': d, 'screens': {'chat': {'input_tap': [10, 20], 'send_tap': [30, 40]}},
                    'help': {'template': str(template), 'region': [1, 2, 30, 30], 'tap': [5, 6], 'enabled': False},
                    'calibration': {'buttons': {'chat_preview': {'rect': [1, 2, 3, 4]}}, 'routes': {}, 'calendar_icons': {}},
                    'world_chat_preview': {'region': [0, 1500, 600, 100]}}
            first = controller(json.loads(json.dumps(good)))
            first.save = lambda: None
            self.assertTrue(first._backup_calibration())
            self.assertFalse(first._backup_calibration())  # unchanged -> no duplicate

            wiped = {'data_dir': d, 'screens': {'chat': {}}, 'help': {'enabled': True},
                     'calibration': {'buttons': {'mail_button': {'rect': [9, 9, 9, 9]}}}}
            second = controller(wiped)
            second.calibration_notes = []
            notes = second._restore_missing_calibration()
            self.assertTrue(notes)
            self.assertEqual(wiped['screens']['chat']['send_tap'], [30, 40])
            self.assertEqual(wiped['help']['tap'], [5, 6])
            self.assertTrue(wiped['help']['enabled'])  # on/off choice untouched
            self.assertIn('chat_preview', wiped['calibration']['buttons'])
            self.assertEqual(wiped['calibration']['buttons']['mail_button']['rect'], [9, 9, 9, 9])  # not overwritten
            self.assertEqual(wiped['world_chat_preview']['region'], [0, 1500, 600, 100])

    def test_empty_configuration_never_creates_a_backup(self):
        with tempfile.TemporaryDirectory() as d:
            ctl = controller({'data_dir': d, 'screens': {'chat': {}}, 'help': {}, 'calibration': {}})
            self.assertFalse(ctl._backup_calibration())


if __name__ == '__main__':
    unittest.main()


class WizardAndInstallerTests(unittest.TestCase):
    def test_wizard_present_and_old_guides_gone(self):
        import dashboard
        for needle in ('wizStart', 'wizSave', 'SETUP COMPLETE', 'SETUP INCOMPLETE', 'Save this'):
            self.assertIn(needle, dashboard.PAGE)
        self.assertNotIn('guideWorldChat', dashboard.PAGE)

    def test_installer_cleans_operator_leftovers_safely(self):
        from pathlib import Path
        text = (Path(__file__).resolve().parents[1] / 'tools' / 'ron_burgundy' / 'install.sh').read_text()
        self.assertIn('ron_burgundy_pi_v[0-9]*.zip', text)
        self.assertIn('ron-v[0-9]*.[0-9]*.[0-9]*', text)
        self.assertIn('tools/ron_burgundy/install.sh', text)
        self.assertNotIn('rm -rf -- /home', text)


def dashboard_time():
    import dashboard
    return dashboard.time


class HelpIconWhileNavigating(unittest.TestCase):
    def test_navigation_calls_hook_on_world_map_and_rechecks(self):
        tablet = Tab('world')
        seen = []
        nav = NavigationEngine(tablet, sleep=lambda _: None, help_hook=lambda im: seen.append(1) or len(seen) == 1)
        self.assertEqual(nav.state(), 'world')
        self.assertEqual(len(seen), 2)  # handled once, then re-evaluated without recursion

    def test_hook_error_does_not_break_navigation(self):
        def boom(_):
            raise RuntimeError('x')
        nav = NavigationEngine(Tab('world'), sleep=lambda _: None, help_hook=boom)
        self.assertEqual(nav.state(), 'world')

    def test_hook_not_called_off_world_map(self):
        calls = []
        nav = NavigationEngine(Tab('help'), sleep=lambda _: None, help_hook=lambda im: calls.append(1))
        nav.state()
        self.assertEqual(calls, [])

    def test_dashboard_hook_taps_icon_presses_help_all_and_leaves_help_page(self):
        import dashboard, healer
        tablet = Tab('world')
        conf = {'help': {'enabled': True, 'tap': [10, 20]}, 'monitor_enabled': True,
                'calibration': {'buttons': {}}}
        ctl = controller(conf, tablet)
        ctl._last_nav_help = 0.0
        orig = (healer.active_world_icon, healer.help_all_target)
        shown = {'help_open': False}
        real_tap = tablet.tap

        def tap(x, y):
            real_tap(x, y)
            if (x, y) == (10, 20):
                tablet.shown = 'help'
            if (x, y) == (600, 1700):
                tablet.helped = True       # the game greys Help All out once used
        tablet.tap = tap
        healer.active_world_icon = lambda im, cfg: True
        healer.help_all_target = lambda im: ([600, 1700] if tablet.shown == 'help'
                                             and not getattr(tablet, 'helped', False) else None)
        try:
            with unittest.mock.patch.object(dashboard.time, 'sleep', lambda _: None):
                self.assertTrue(ctl.navigation_help_hook(world()))
                self.assertFalse(ctl.navigation_help_hook(world()))  # cooldown
        finally:
            healer.active_world_icon, healer.help_all_target = orig
        self.assertIn((10, 20), tablet.taps)
        self.assertIn((600, 1700), tablet.taps)
        self.assertEqual(tablet.shown, 'world')
        self.assertIn(ctl.marks.get('__help_press_count'), ('1', '2'))

    def test_help_all_switch_off_never_touches_help(self):
        import healer
        tablet = Tab('world')
        ctl = controller({'help': {'enabled': False, 'tap': [10, 20], 'template': 'x'}, 'monitor_enabled': True,
                          'calibration': {'buttons': {}}}, tablet)
        ctl._last_nav_help = 0.0
        orig = healer.active_world_icon
        healer.active_world_icon = lambda im, cfg: True
        try:
            self.assertEqual(ctl.fast_help_step(world()), 'disabled')
            self.assertFalse(ctl.navigation_help_hook(world()))
        finally:
            healer.active_world_icon = orig
        self.assertEqual(tablet.taps, [])

    def test_switch_on_opens_spams_help_all_and_returns_to_world_map(self):
        import healer
        tablet = Tab('world')
        ctl = controller({'help': {'enabled': True, 'tap': [10, 20], 'template': 'x'}, 'monitor_enabled': True,
                          'calibration': {'buttons': {}}}, tablet)
        orig = (healer.active_world_icon, healer.help_all_target)
        real_tap = tablet.tap
        presses = {'left': 3}               # three requests waiting, each press helps one

        def tap(x, y):
            real_tap(x, y)
            if (x, y) == (10, 20):
                tablet.shown = 'help'
            if (x, y) == (600, 1700):
                presses['left'] -= 1
        tablet.tap = tap
        healer.active_world_icon = lambda im, cfg: tablet.shown == 'world'
        healer.help_all_target = lambda im: ([600, 1700] if tablet.shown == 'help'
                                             and presses['left'] > 0 else None)
        try:
            with unittest.mock.patch.object(dashboard_time(), 'sleep', lambda _: None):
                self.assertEqual(ctl.fast_help_step(world()), 'pressed')
        finally:
            healer.active_world_icon, healer.help_all_target = orig
        self.assertEqual(tablet.taps.count((600, 1700)), 3)   # pressed until nobody was left
        self.assertEqual(tablet.shown, 'world')               # straight back to the World Map
        self.assertEqual(ctl.marks.get('__help_press_count'), '3')

    def test_nothing_happens_when_monitor_is_off(self):
        ctl = controller({'help': {'enabled': False, 'tap': [1, 2]}, 'monitor_enabled': False}, Tab('world'))
        ctl._last_nav_help = 0.0
        self.assertFalse(ctl.navigation_help_hook(world()))

    def test_help_check_reports_panel_state(self):
        ctl = controller({'help': {}}, Tab('help'))
        result = ctl.help_check()
        self.assertTrue(result['panel'])
        self.assertIn('__help_page_verified_utc', ctl.marks)
        ctl2 = controller({'help': {}}, Tab('world'))
        self.assertFalse(ctl2.help_check()['panel'])


class TaughtHelpAllFallback(unittest.TestCase):
    def test_taught_button_used_on_help_page_when_green_not_detected_and_spam_clicked(self):
        import calibration
        conf = {'calibration': {'buttons': {}}}
        calibration.save_button(conf, 'help_all_button', [500, 1600, 200, 100], (1200, 1920))
        ctl = controller(conf, Tab('help'))
        frame = help_page()
        first = ctl.help_all_press_target(frame)
        self.assertEqual(first, [600, 1650])
        self.assertEqual(ctl.help_all_press_target(frame), [600, 1650])  # no cooldown: spam-click
        self.assertIsNone(controller(conf, Tab('world')).help_all_press_target(world()))

    def test_no_taught_button_means_no_fallback(self):
        ctl = controller({'calibration': {'buttons': {}}}, Tab('help'))
        self.assertIsNone(ctl.help_all_press_target(help_page()))


class HelpDoctorAndSettings(unittest.TestCase):
    def make(self, shown='world', cfg=None):
        conf = {'help': cfg or {}, 'monitor_enabled': False, 'calibration': {'buttons': {}}}
        ctl = controller(conf, Tab(shown))
        ctl._fast_scan_last_ms = None
        return ctl

    def test_doctor_explains_every_blocker(self):
        result = self.make().help_icon_test()
        text = '\n'.join(result['lines'])
        self.assertIn('FIX Monitor is OFF', text)
        self.assertIn('OK  Help All switch is OFF', text)
        self.assertIn('FIX Help icon NOT taught', text)
        self.assertFalse(result['match'])

    def test_doctor_reports_non_world_screen(self):
        result = self.make('unknown').help_icon_test()
        self.assertIn('not recognised as the World Map', '\n'.join(result['lines']))

    def test_settings_validated_and_saved(self):
        ctl = self.make()
        ctl.set_help_settings({'max_error': .2, 'fast_interval_ms': 600})
        self.assertEqual(ctl.conf['help']['max_error'], .2)
        self.assertEqual(ctl.conf['help']['fast_interval_ms'], 600)
        for bad in ({'max_error': 0.9}, {'fast_interval_ms': 50}, {'max_error': 'x'}):
            with self.assertRaises(ValueError):
                ctl.set_help_settings(bad)

    def test_recent_jobs_and_bulk_alerts(self):
        with tempfile.TemporaryDirectory() as d:
            store = ControlStore(Path(d) / 'c.sqlite3')
            store.incoming([{'id': 'chat_aaaaaaaaaaaa', 'kind': 'chat', 'created_utc': datetime.now(timezone.utc).isoformat()}])
            self.assertIsInstance(store.recent_jobs(), list)
            store.set_all_alerts(False, ['Hero Rally', 'Power Up'])
            self.assertFalse(store.enabled('Hero Rally'))
            store.set_all_alerts(True, ['Hero Rally'])
            self.assertTrue(store.enabled('Hero Rally'))
            store.close()


class MonitorFromDiscord(unittest.TestCase):
    def make(self, enabled):
        with tempfile.TemporaryDirectory() as d:
            pass
        d = tempfile.mkdtemp()
        store = ControlStore(Path(d) / 'c.sqlite3')
        ctl = controller({'monitor_enabled': enabled, 'help': {}}, Tab('world'))
        ctl.control, ctl.recording, ctl.stop_flag = store, '', threading.Event()
        ctl.is_ready = lambda: True
        return ctl, store

    def job(self, store, enabled, minutes=5):
        future = (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()
        store.incoming([{'id': 'mon_%012d' % abs(hash((enabled, minutes))), 'kind': 'monitor_control',
                         'enabled': enabled, 'expires_utc': future}])
        return store.next_monitor_job()[0]

    def test_discord_can_stop_and_start_even_when_monitor_is_off(self):
        ctl, store = self.make(True)
        ident = self.job(store, False)
        self.assertIsNone(store.next_job())          # never handed to the normal job runner
        ctl.handle_monitor_jobs()
        self.assertIs(ctl.conf['monitor_enabled'], False)
        self.assertEqual(store.job_state(ident), 'completed')
        ident2 = self.job(store, True)
        ctl.handle_monitor_jobs()
        self.assertIs(ctl.conf['monitor_enabled'], True)
        self.assertEqual(store.job_state(ident2), 'completed')
        store.close()

    def test_stop_does_not_wait_for_a_busy_lock(self):
        ctl, store = self.make(True)
        started = threading.Event()
        release = threading.Event()

        def hold():
            with ctl.lock:
                started.set()
                release.wait(5)
        t = threading.Thread(target=hold)
        t.start()
        started.wait(2)
        try:
            began = time.monotonic()
            result = ctl.set_monitor(False)
            self.assertLess(time.monotonic() - began, 1.5)
            self.assertIs(ctl.conf['monitor_enabled'], False)
            self.assertEqual(result, 'Monitor is OFF')
        finally:
            release.set()
            t.join()
        store.close()

    def test_expired_request_fails(self):
        ctl, store = self.make(False)
        ident = self.job(store, True, minutes=-5)
        ctl.handle_monitor_jobs()
        self.assertEqual(store.job_state(ident), 'failed')
        self.assertIs(ctl.conf['monitor_enabled'], False)
        store.close()


class ScheduleOverrides(unittest.TestCase):
    def test_dashboard_schedule_choice_survives_hotbot_resync(self):
        from ron_control import DEFAULT_SCHEDULE
        with tempfile.TemporaryDirectory() as d:
            store = ControlStore(Path(d) / 'c.sqlite3')
            store.put_setting('schedules', json.loads(json.dumps(DEFAULT_SCHEDULE)))  # HotBot says help is off
            self.assertFalse(store.setting('schedules', DEFAULT_SCHEDULE)['help']['enabled'])
            store.override_schedule('help', enabled=True, interval_seconds=120)
            store.put_setting('schedules', json.loads(json.dumps(DEFAULT_SCHEDULE)))  # next sync overwrites
            merged = store.setting('schedules', DEFAULT_SCHEDULE)
            self.assertTrue(merged['help']['enabled'])
            self.assertEqual(merged['help']['interval_seconds'], 120)
            self.assertTrue(merged['calendar']['enabled'])
            store.close()


class HumanLikeInput(unittest.TestCase):
    def test_tablet_taps_vary_and_use_a_press_length(self):
        calls = []
        tablet = pi_agent.Tablet(['adb'])
        tablet.adb = lambda *a, **k: calls.append(a)
        tablet.jitter_px, tablet.hold_ms = 6, (45, 130)
        for _ in range(40):
            tablet.tap(600, 900)
        points = {(c[3], c[4]) for c in calls}
        self.assertGreater(len(points), 10)
        for c in calls:
            self.assertEqual(c[:3], ('shell', 'input', 'swipe'))
            self.assertTrue(594 <= int(c[3]) <= 606 and 894 <= int(c[4]) <= 906)
            self.assertEqual(c[3:5], c[5:7])
            self.assertTrue(45 <= int(c[7]) <= 130)

    def test_plain_tap_when_humanising_is_off(self):
        calls = []
        tablet = pi_agent.Tablet(['adb'])
        tablet.adb = lambda *a, **k: calls.append(a)
        tablet.tap(5, 6)
        self.assertEqual(calls, [('shell', 'input', 'tap', '5', '6')])

    def test_taught_buttons_are_tapped_at_varying_points_inside_them(self):
        import calibration
        conf = {'calibration': {'buttons': {}}}
        calibration.save_button(conf, 'alliance_button', [400, 1700, 200, 100], (1200, 1920))
        spots = {tuple(calibration.button_point(conf, 'alliance_button', (1200, 1920))) for _ in range(60)}
        self.assertGreater(len(spots), 15)
        for x, y in spots:
            self.assertTrue(400 <= x <= 600 and 1700 <= y <= 1800)

    def test_human_settings_are_validated_and_applied(self):
        tablet = Tab('world')
        ctl = controller({'timing': {}}, tablet)
        ctl.apply_human_settings = lambda: None
        ctl.set_human_settings({'tap_jitter_px': 4, 'reaction_min_seconds': 3, 'reaction_max_seconds': 2})
        self.assertEqual(ctl.conf['timing']['reaction_max_seconds'], 3)
        for bad in ({'tap_jitter_px': 99}, {'nope': 1}, {'wait_jitter_seconds': 'x'}):
            with self.assertRaises(ValueError):
                ctl.set_human_settings(bad)
