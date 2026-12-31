# tests/test_ron_map_scan.py
"""Runs the Pi map scanner against a simulated tablet showing a diamond-shaped map.

Simulated only: it does not prove behaviour on the real game or tablet.
"""
import importlib.util
import io
import json
import random
import socket
import struct
import tempfile
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

try:
    import numpy as np
    from PIL import Image
except ImportError:
    raise unittest.SkipTest('numpy and Pillow are needed')

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('ron_map_scan', ROOT / 'tools/ron_map/ron_map_scan.py')
scan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scan)

W, H = 600, 960
find_box = scan.mini_box
scan.mini_box = lambda rgb, tall=None: None      # the simulated tablet has no mini-map


class FakeTablet:
    """A world bigger than the screen. The view centre is kept inside a diamond, like the game."""

    def __init__(self, size=(2600, 2000), diamond=True, seed=1):
        self.rng = np.random.default_rng(seed)
        self.rand = random.Random(seed)
        self.size, self.diamond = size, diamond
        ww, wh = size[0] + W, size[1] + H
        base = self.rng.integers(90, 220, (wh // 24 + 2, ww // 24 + 2, 3)).astype(np.uint8)
        self.world = np.asarray(Image.fromarray(base).resize((ww, wh), Image.BICUBIC)).copy()
        for _ in range(ww * wh // 9000):
            y, x = self.rng.integers(0, wh - 14), self.rng.integers(0, ww - 14)
            self.world[y:y + 14, x:x + 14] = self.rng.integers(0, 255, 3)
        self.c = [size[0] * .6, size[1] * .4]
        self.swipes = self.zooms = 0
        self.popup_at = None
        self.ratio = .55                       # the real map moves about half as far as the finger
        self.frozen = False

    def connect(self):
        pass

    read_rate = .9

    def where(self, rgb):
        if self.popup_at and self.swipes >= self.popup_at or self.far > 6:
            return None
        if self.rand.random() > self.read_rate:
            return None if self.read_rate < 0 else self.rand.choice([None, (self.rand.randrange(1200), self.rand.randrange(1200))])
        a, b = self.size
        u, v = self.c[0] / a, self.c[1] / b
        if self.diamond:
            u, v = u - v + .5, 1.5 - u - v
        return round(min(1, max(0, u)) * 1199), round(min(1, max(0, v)) * 1199)

    def touch(self):
        return True

    def revive(self, attempt):
        self.revived = getattr(self, 'revived', 0) + 1

    def close(self):
        self.closed = True

    def awake_in_game(self):
        return True

    state = None
    far = 0                              # how far out: past 6 the coordinates are gone, at 9 it stops

    def zoom(self, out=True):
        self.zooms += 1
        self.far = min(9, max(0, self.far + (1 if out else -1)))
        return True

    def my_city(self, rgb):
        self.homes = getattr(self, 'homes', 0) + 1
        return False

    def inside(self, x, y):
        a, b = self.size
        return 0 <= x <= a and 0 <= y <= b and (
            not self.diamond or abs(x - a / 2) / (a / 2) + abs(y - b / 2) / (b / 2) <= 1)

    def swipe(self, x1, y1, x2, y2, ms):
        self.swipes += 1
        if self.frozen:
            return
        fling = self.rand.uniform(.95, 1.12) * self.ratio   # the game never moves exactly as far as the finger
        dx, dy = (x1 - x2) * fling, (y1 - y2) * fling
        for _ in range(60):
            if self.inside(self.c[0] + dx / 60, self.c[1] + dy / 60):
                self.c = [self.c[0] + dx / 60, self.c[1] + dy / 60]

    def screen(self):
        x, y = int(self.c[0]), int(self.c[1])
        view = self.world[y:y + H, x:x + W].copy()
        view = np.clip(view.astype(int) + self.rng.integers(-6, 7, view.shape), 0, 255).astype(np.uint8)
        view[:130] = 40                        # fixed game bars and a fixed button inside the map area
        view[-200:] = 60
        view[300:360, 470:530] = 250
        if self.popup_at and self.swipes >= self.popup_at:
            view[:] = self.rng.integers(0, 255, view.shape)
        return view


class FakeHot:
    def __init__(self, stop_after=None):
        self.states, self.zips, self.stop_after = [], [], stop_after

    def status(self, ident, state, detail=''):
        self.states.append((state, detail))
        return {'stop': self.stop_after is not None and len(self.states) >= self.stop_after}

    def live(self, ident, rgb, n=0):
        self.views = getattr(self, 'views', 0) + 1

    def send_zip(self, ident, path):
        with zipfile.ZipFile(path) as z:
            assert z.testzip() is None
            self.zips.append({n: z.read(n) for n in z.namelist()})


class ScanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        scan.os.environ['STATE_DIRECTORY'] = self.tmp.name
        random.seed(7)

    def tearDown(self):
        self.tmp.cleanup()

    def coverage(self, t, frames):
        """Share of reachable map area photographed, and the worst position error."""
        x0, y0, x1, y1 = scan.crop_box(W, H)
        step, seen, total = 40, 0, 0
        for cy in range(0, t.size[1], step):
            for cx in range(0, t.size[0], step):
                if not t.inside(cx, cy):
                    continue
                total += 1
                px, py = cx + W / 2, cy + (y0 + y1) / 2
                seen += any(f['true'][0] + x0 <= px < f['true'][0] + x1 and f['true'][1] + y0 <= py < f['true'][1] + y1
                            for f in frames)
        ox, oy = frames[0]['true'][0] - frames[0]['x'], frames[0]['true'][1] - frames[0]['y']
        err = max(max(abs(f['true'][0] - f['x'] - ox), abs(f['true'][1] - f['y'] - oy)) for f in frames)
        return seen / total, err

    def scan_world(self, read_rate=.9, **kw):
        t = FakeTablet(**kw)
        t.read_rate = read_rate
        s = scan.Scan(t, self.tmp.name, lambda text: None, sleep=lambda n: None)
        keep = s.keep

        def spy():
            keep()
            s.frames[-1]['true'] = tuple(t.c)
        s.keep = spy
        s.run()
        return t, s

    def test_diamond_map_is_fully_covered(self):
        for seed in (1, 2, 3):
            t, s = self.scan_world(seed=seed)
            cover, err = self.coverage(t, s.frames)
            self.assertGreater(cover, .97, seed)
            self.assertLess(err, 45, seed)

    def test_without_coordinates_it_feels_for_the_edges(self):
        t, s = self.scan_world(read_rate=-1, size=(1800, 1400))
        self.assertGreater(self.coverage(t, s.frames)[0], .95)

    def test_large_map_is_swept_without_waste(self):
        t, s = self.scan_world(size=(9000, 5000), seed=6)
        cover, err = self.coverage(t, s.frames)
        self.assertGreater(cover, .97)
        self.assertLess(len(s.frames), s.need * 1.5)

    def test_square_map_is_fully_covered(self):
        t, s = self.scan_world(diamond=False, size=(1800, 1500))
        self.assertGreater(self.coverage(t, s.frames)[0], .98)

    def test_job_posts_pictures(self):
        hot = FakeHot()
        scan.do_job(hot, 'map_1', FakeTablet(size=(1500, 1200)), lambda n: None)
        self.assertEqual(hot.states[-1][0], 'completed', hot.states[-1])
        self.assertEqual(len(hot.zips), 1)
        z = hot.zips[0]
        where = json.loads(z['positions.json'])
        self.assertIn('map-whole.jpg', z)
        self.assertTrue(any(n.startswith('what-ron-saw/') for n in z))
        self.assertEqual({w['file'] for w in where}, {n for n in z if n.startswith('screenshots/')})
        self.assertGreater(len(where), 3)
        self.assertEqual(list(Path(self.tmp.name).glob('*.zip')), [])       # nothing left behind on the Pi

    def test_not_on_the_map_is_reported_lost(self):
        t, hot = FakeTablet(), FakeHot()
        t.frozen = True
        scan.do_job(hot, 'map_1', t, lambda n: None)
        self.assertEqual(hot.states[-1][0], 'lost')
        self.assertEqual(len(hot.zips[0]), 1)       # shows what was on the screen
        self.assertEqual(Image.open(io.BytesIO(*hot.zips[0].values())).size, (W, H))

    def test_screen_change_mid_scan_is_reported_lost(self):
        t, hot = FakeTablet(), FakeHot()
        t.popup_at = 30
        scan.do_job(hot, 'map_1', t, lambda n: None)
        self.assertEqual(hot.states[-1][0], 'lost')

    def test_tablet_that_never_answers_asks_for_recovery(self):
        t, hot = FakeTablet(), FakeHot()

        def connect():
            raise scan.TabletError('adb: no')
        t.connect = connect
        scan.do_job(hot, 'map_1', t, lambda n: None)
        self.assertEqual(hot.states[-1], ('lost', 'adb: no'))
        self.assertEqual(t.revived, 5)
        self.assertTrue(t.closed)

    def test_tablet_that_drops_out_mid_scan_asks_for_recovery(self):
        t, hot = FakeTablet(), FakeHot()
        real = t.screen

        def screen():
            if t.swipes > 20:
                raise scan.TabletError('adb: device offline')
            return real()
        t.screen = screen
        scan.do_job(hot, 'map_1', t, lambda n: None)
        self.assertEqual(hot.states[-1][0], 'lost')

    def test_adb_gets_a_writable_log_folder(self):
        fake = Path(self.tmp.name) / 'adb'
        fake.write_text('#!/bin/sh\necho "List of devices attached"\nprintf "%s\\tdevice\\n" "$TMPDIR"\n')
        fake.chmod(0o755)
        old, scan.find_adb = scan.find_adb, lambda: str(fake)
        try:
            t = scan.Tablet()
            t.connect()
            self.assertEqual(t.serial, str(scan.STATE))
        finally:
            scan.find_adb = old

    def real_adb_run(self, focus, power='mWakefulness=Awake', deny=False):
        """The real Tablet class against a stand-in adb program with real-style output and exit codes."""
        t, hot, calls = FakeTablet(size=(700, 600)), FakeHot(), []
        getevent = ('add device 1: /dev/input/event3\n  events:\n    KEY (0001): 014a\n    ABS (0003): '
                    + '\n'.join(f'{c}  : value 0, min 0, max {m}, fuzz 0' for c, m in
                                (('002f', 9), ('0035', 599), ('0036', 959), ('0039', 65535))) + '\n')

        def fake_run(cmd, **kw):
            args = cmd[3:] if cmd[1] == '-s' else cmd[1:]
            text, out, code, err = ' '.join(args), b'', 0, b''
            calls.append(text)
            if args[0] == 'devices':
                out = b'List of devices attached\nTAB\tdevice\n\n'
            elif 'screencap' in text:
                v = t.screen()
                rgba = np.dstack([v, np.full(v.shape[:2], 255, np.uint8)])
                out = np.array([W, H, 1, 0], '<u4').tobytes() + rgba.tobytes()
            elif 'motionevent' in text:
                if deny:
                    out, code = b'Error: Unknown command: motionevent\n', 1
                else:
                    down = text.split('DOWN ')[1].split()[:2]
                    t.swipe(*map(int, down), *map(int, text.split('UP ')[1].split()[:2]), 0)
            elif text.startswith('shell input swipe'):
                t.swipe(*map(int, text.split()[3:]))
            elif 'sendevent' in text:
                out, code = (b'/dev/input/event3: Permission denied\n', 1) if deny else (b'', 0)
            elif 'getevent' in text:
                out, code = getevent.encode(), 1
            elif 'dumpsys power' in text:
                out, code = power.encode(), 0 if power else 1
            elif 'dumpsys' in text:
                out, code = focus.encode(), 0 if focus else 1
            return scan.subprocess.CompletedProcess(cmd, code, out, err)
        def no_scrcpy(tablet):
            raise scan.TabletError('not here')
        old = scan.subprocess.run, scan.find_adb, scan.Fingers
        scan.subprocess.run, scan.find_adb, scan.Fingers = fake_run, lambda: '/usr/bin/adb', no_scrcpy
        try:
            scan.do_job(hot, 'map_1', None, lambda n: None)
        finally:
            scan.subprocess.run, scan.find_adb, scan.Fingers = old
        return hot, calls

    def test_whole_job_through_adb_commands(self):
        game = '  mResumedActivity: ActivityRecord{1 u0 com.gof.global/com.unity3d.player.MyMainPlayerActivity t1}\n'
        for focus, power in ((game, 'mWakefulness=Awake'), ('', '')):    # tablets that answer nothing still scan
            hot, calls = self.real_adb_run(focus, power)
            self.assertEqual(hot.states[-1][0], 'completed', hot.states[-1])
            self.assertIn('map-whole.jpg', hot.zips[0])
            self.assertTrue(any('sendevent' in c for c in calls))
            self.assertFalse(any('input tap' in c for c in calls))

    def test_refused_zoom_still_scans(self):
        hot, _ = self.real_adb_run('', deny=True)
        self.assertEqual(hot.states[-1][0], 'completed')
        self.assertIn('refused the zoom', hot.states[-1][1])

    def test_other_app_or_sleeping_tablet_asks_for_recovery(self):
        home = 'mCurrentFocus=Window{1 u0 com.sec.android.app.launcher/com.sec.Launcher}'
        self.assertEqual(self.real_adb_run(home)[0].states[-1][0], 'lost')
        self.assertEqual(self.real_adb_run('', 'mWakefulness=Asleep')[0].states[-1][0], 'lost')

    def test_scrcpy_touches_match_its_protocol(self):
        """A stand-in for scrcpy's server: refuses until it is up, then decodes every touch message."""
        srv, got, dials = socket.create_server(('127.0.0.1', 0)), bytearray(), []

        def serve():
            while True:
                c, _ = srv.accept()
                dials.append(1)
                if len(dials) < 3:          # adb accepts before the tablet's side exists, then hangs up
                    c.close()
                    continue
                c.sendall(b'\0')
                while part := c.recv(4096):
                    got.extend(part)
                return
        worker = threading.Thread(target=serve, daemon=True)
        worker.start()
        calls = []

        class T(scan.Tablet):
            def __init__(self):
                self.adb, self.serial, self.env, self.size, self.drag_ok, self.ours = 'x', 'TAB', {}, (1200, 1920), True, False
                self.fingers = None

            def call(self, *a, **k):
                calls.append(a)
                return str(srv.getsockname()[1]).encode() if a[:2] == ('forward', 'tcp:0') else b''

        class Proc:
            def poll(self): return None
            def wait(self, timeout=None): return 0
        jar, digest = b'jar', scan.hashlib.sha256(b'jar').hexdigest()
        old = scan.SCRCPY, scan.STATE, scan.subprocess.Popen
        scan.SCRCPY, scan.STATE = ('3.3.3', 'http://unused.invalid', digest), Path(self.tmp.name)
        scan.subprocess.Popen = lambda cmd, **k: calls.append(tuple(cmd)) or Proc()
        (scan.STATE / 'scrcpy-server-3.3.3').write_bytes(jar)
        try:
            t = T()
            self.assertTrue(t.touch())
            self.assertTrue(t.zoom_out())
            t.swipe(600, 1000, 600, 400, 0)
            t.close()
            worker.join(5)
        finally:
            scan.SCRCPY, scan.STATE, scan.subprocess.Popen = old
        self.assertEqual(len(got) % 32, 0)
        msgs = [struct.unpack('>BBqiiHHHii', got[i:i + 32]) for i in range(0, len(got), 32)]
        self.assertTrue(all(m[0] == 2 and m[5:7] == (1200, 1920) and 0 <= m[3] < 1200 and 0 <= m[4] < 1920 for m in msgs))
        down = {}
        most, gaps = 0, []
        for _, action, finger, x, y, *_ in msgs:
            if action == 0:
                self.assertNotIn(finger, down)
                down[finger] = (x, y)
            elif action == 2:
                self.assertIn(finger, down)
                down[finger] = (x, y)
            else:
                down.pop(finger)
            most = max(most, len(down))
            if len(down) == 2:
                gaps.append(abs(down[1][1] - down[2][1]))
        self.assertEqual((down, most), ({}, 2))            # two fingers, and every finger lifted again
        self.assertLess(gaps[-1], gaps[0] / 3)             # they came together, which zooms out
        self.assertIn(('forward', '--remove', f'tcp:{srv.getsockname()[1]}'), calls)
        srv.close()

    def test_wrong_scrcpy_download_is_never_used(self):
        page = Path(self.tmp.name) / 'evil'
        page.write_bytes(b'something else')
        old = scan.SCRCPY, scan.STATE
        scan.SCRCPY, scan.STATE = ('9.9.9', page.as_uri(), '00'), Path(self.tmp.name)
        try:
            with self.assertRaises(ValueError):
                scan.Fingers(None)
            self.assertFalse((scan.STATE / 'scrcpy-server-9.9.9').exists())
        finally:
            scan.SCRCPY, scan.STATE = old

    def test_finds_rons_pairing_key(self):
        key = Path(self.tmp.name) / '.android/adbkey'
        self.assertNotIn(str(key.resolve()), scan.pairing_keys(self.tmp.name))
        key.parent.mkdir()
        key.write_text('x')
        self.assertEqual(scan.pairing_keys(self.tmp.name)[0], str(key.resolve()))

    def test_zoomed_in_map_stops_early_with_a_picture(self):
        t, hot = FakeTablet(size=(600, 90000), diamond=False), FakeHot()
        t.c = [300, 89000]
        t.read_rate = -1
        scan.do_job(hot, 'map_1', t, lambda n: None)
        self.assertEqual(hot.states[-1][0], 'failed')
        self.assertIn('zoomed in too close', hot.states[-1][1])
        self.assertEqual(len(hot.zips[0]), 2)
        self.assertLess(t.swipes, scan.Scan.CLIMB + 10)

    def test_bad_readings_are_worked_through(self):
        """Now and then the map jumps much too far or a flash hides it; the scan still finishes."""
        t = FakeTablet(size=(2000, 1600), seed=4)
        real_swipe, real_screen, rnd = t.swipe, t.screen, random.Random(5)

        def swipe(x1, y1, x2, y2, ms):
            k = 3.2 if rnd.random() < .08 else 1
            real_swipe(x1, y1, x1 + (x2 - x1) * k, y1 + (y2 - y1) * k, ms)

        def screen():
            return np.full((H, W, 3), 245, np.uint8) if rnd.random() < .05 else real_screen()
        t.swipe, t.screen = swipe, screen
        s = scan.Scan(t, self.tmp.name, lambda text: None, sleep=lambda n: None)
        keep = s.keep

        def spy():
            keep()
            s.frames[-1]['true'] = tuple(t.c)
        s.keep = spy
        s.run()
        self.assertGreater(self.coverage(t, s.frames)[0], .85)

    def test_still_popup_is_not_mistaken_for_the_edge(self):
        t, hot = FakeTablet(), FakeHot()
        real, still = t.screen, t.rng.integers(0, 255, (H, W, 3)).astype(np.uint8)
        t.popup_at = 25
        t.screen = lambda: still if t.swipes >= 25 else real()
        scan.do_job(hot, 'map_1', t, lambda n: None)
        self.assertEqual(hot.states[-1][0], 'lost', hot.states[-1])
        self.assertIn('did not scroll', hot.states[-1][1])   # it started over first, then asked for help

    def test_stop_is_obeyed(self):
        hot = FakeHot(stop_after=4)
        scan.do_job(hot, 'map_1', FakeTablet(), lambda n: None)
        self.assertEqual(hot.states[-1], ('failed', 'Stopped'))

    def test_big_map_gets_sections(self):
        path = Path(self.tmp.name) / 'a.jpg'
        Image.new('RGB', (900, 900), (10, 200, 90)).save(path)
        frames = [{'x': i * 800, 'y': j * 800, 'w': 900, 'h': 900, 'path': path} for i in range(12) for j in range(9)]
        names = [n for n, _, data in scan.pictures(frames) if len(data) <= scan.IMAGE_BYTES]
        self.assertEqual(names[0], 'map-whole.jpg')
        self.assertIn('map-r1-c1.jpg', names)

    def test_version_compare(self):
        self.assertTrue(scan.newer("__version__ = '99.0.0'"))
        self.assertFalse(scan.newer(f"__version__ = '{scan.__version__}'"))
        self.assertFalse(scan.newer('<html>'))

    def test_finds_rons_key_and_only_uses_the_one_that_works(self):
        seen = []

        class Server(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append(self.headers['Authorization'])
                ok = self.headers['Authorization'] == 'Bearer the-real-bridge-key'
                body = json.dumps({'job': None}).encode()
                self.send_response(200 if ok else 401)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        srv = HTTPServer(('127.0.0.1', 0), Server)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        (Path(self.tmp.name) / 'config.json').write_text(json.dumps(
            {'dashboard_token': 'do-not-send-this-one', 'hotbot': {'bridge_secret': 'the-real-bridge-key'}}))
        old = scan.HOTBOT, scan.CONFIG_DIR
        scan.HOTBOT, scan.CONFIG_DIR = f'http://127.0.0.1:{srv.server_port}', Path(self.tmp.name)
        try:
            hot = scan.HotBot()
            self.assertIsNone(hot.job())
            self.assertEqual(hot.key, 'the-real-bridge-key')
            self.assertNotIn('Bearer do-not-send-this-one', seen)
        finally:
            scan.HOTBOT, scan.CONFIG_DIR = old
            srv.shutdown()



class Numbers(unittest.TestCase):
    """The number reader, on a drawn 1200x1920 screen made from the stored digit shapes."""

    def write(self, page, text, x, y, high, shapes, gap=5):
        for ch in text:
            if ch == ' ':
                x += high // 2
                continue
            if ch == ':':
                a = np.zeros((high, 3), np.uint8)
                a[int(high * .42):int(high * .96)] = 255
            elif ch == '-':
                a = np.zeros((high, 8), np.uint8)
                a[high // 2:high // 2 + 3] = 255
            elif ch in shapes:
                a = np.asarray(Image.fromarray((shapes[ch] * 255).astype(np.uint8)).resize((high, high), Image.BICUBIC))
                on = np.flatnonzero((a > 120).any(0))
                a = a[:, on[0]:on[-1] + 1]
            else:                                     # a letter: any solid mark will do
                a = np.full((high, high * 2 // 3), 255, np.uint8)
            page[y:y + high, x:x + a.shape[1]] = np.maximum(page[y:y + high, x:x + a.shape[1]], a[..., None])
            x += a.shape[1] + gap

    def page(self, shapes, x, y, clock=''):
        page = np.full((1920, 1200, 3), 60, np.uint8)
        self.write(page, f'#2414 X:{x}', 420, 1591, 23, shapes, 3)
        self.write(page, f'Y:{y}', 655, 1591, 23, shapes, 3)
        self.write(page, clock, 264, 26, 23, shapes, 2)
        return page

    def test_reads_every_kind_of_coordinate(self):
        d = scan.Digits()
        rand = random.Random(4)
        for _ in range(60):
            x, y = rand.choice((rand.randint(0, 9), rand.randint(10, 99), rand.randint(100, 1199))), rand.randint(0, 1199)
            self.assertEqual(d.coordinates(self.page(d.known, x, y)), (x, y), d.last)
            self.assertEqual(d.state, 2414)

    def test_no_coordinates_reads_as_nothing(self):
        d = scan.Digits()
        self.assertIsNone(d.coordinates(np.zeros((1920, 1200, 3), np.uint8)))
        self.assertIsNone(d.coordinates(np.random.default_rng(1).integers(0, 255, (1920, 1200, 3)).astype(np.uint8)))

    def test_learns_five_and_eight_from_the_clock(self):
        d = scan.Digits()
        real = dict(d.known)
        real['5'], real['8'] = real['2'][:, ::-1].copy(), np.maximum(real['3'], real['6'])   # not what Ron guessed
        utc = scan.datetime(2026, 12, 16, 1, 2, 30, tzinfo=scan.timezone.utc)
        for sec in range(0, 1800, 7):
            now = utc + scan.timedelta(seconds=sec)
            text = (now + scan.timedelta(seconds=9)).strftime('UTC%m-%d%H:%M:%S')           # the game is 9 s ahead
            d.watch_clock(self.page(real, 1, 1, text), now)
        self.assertEqual(d.learned, {'5', '8'})
        self.assertEqual(d.coordinates(self.page(real, 585, 858)), (585, 858))



class MiniMap(unittest.TestCase):
    def setUp(self):
        self.old, scan.mini_box = scan.mini_box, find_box

    def tearDown(self):
        scan.mini_box = self.old

    def screen(self, x, y, tall, seed=1):
        from PIL import ImageDraw
        img = np.random.default_rng(seed).integers(90, 200, (1920, 1200, 3)).astype(np.uint8)
        img = Image.fromarray(img)
        ImageDraw.Draw(img).rounded_rectangle([x - tall * .295 - 2, y - tall / 2 - 2, x + tall * .295 + 2, y + tall / 2 + 2],
                                              9, outline=(255, 255, 255), width=5)
        return np.asarray(img)

    def test_finds_the_view_box(self):
        for x, y, tall in ((968, 145, 92), (992, 40, 92), (845, 125, 112), (1090, 130, 62), (968, 226, 92)):
            at = find_box(self.screen(x, y, tall), tall if y < 60 else None)   # Ron knows the size before he gets near the top
            self.assertIsNotNone(at, (x, y, tall))
            for got, want in zip(at, (x, y, tall)):
                self.assertLess(abs(got - want), 3.1, (x, y, tall, at))
            self.assertIsNotNone(find_box(self.screen(x, y, tall), at[2]))

    def test_adb_dropping_out_does_not_end_the_scan(self):
        t = scan.Tablet.__new__(scan.Tablet)
        t.fingers, t.wants_fast, calls = None, False, []
        t.revive, t.connect = (lambda n: calls.append(n)), (lambda: calls.append('connect'))
        old, scan.time.sleep = scan.time.sleep, lambda s: None
        try:
            tries = iter([scan.TabletError('gone'), scan.TabletError('gone'), 'picture'])

            def work():
                got = next(tries)
                if isinstance(got, Exception):
                    raise got
                return got
            self.assertEqual(t.again(work), 'picture')
            self.assertEqual(calls, [0, 'connect', 1, 'connect'])

            def dead():
                raise scan.TabletError('gone')
            self.assertRaises(scan.TabletError, t.again, dead)
        finally:
            scan.time.sleep = old

    def test_resources_filter_is_switched_off(self):
        t, pressed = scan.Tablet.__new__(scan.Tablet), []
        t.press = lambda x, y: pressed.append((round(x), round(y)))
        page = np.full((1920, 1200, 3), 40, np.uint8)
        page[215:240, 92:115] = (60, 220, 60)                  # Threats ticked: leave it
        self.assertFalse(t.plain_map(page))
        page[215:240, 92:115] = 40
        page[290:315, 92:115] = (60, 220, 60)                  # Resources ticked: go back to Threats
        self.assertTrue(t.plain_map(page))
        self.assertEqual(pressed, [(103, 228)])

    def test_knows_when_the_map_is_in_another_state(self):
        t, pressed = scan.Tablet.__new__(scan.Tablet), []
        t.press = lambda x, y: pressed.append((x, y))
        t.fingers, t.call = None, lambda *a: pressed.append(a)
        page = np.full((1920, 1200, 3), (110, 150, 230), np.uint8)
        self.assertFalse(t.abroad(page))
        self.assertFalse(t.my_city(page))
        page[1395:1480, 430:515] = (20, 92, 150)
        self.assertFalse(t.abroad(page))                       # blue ground without the white house
        page[1420:1450, 455:490] = 250
        self.assertTrue(t.abroad(page))
        self.assertTrue(t.my_city(page))
        self.assertEqual(len(pressed), 1)

    def test_white_label_does_not_steal_the_box(self):
        page = self.screen(960, 150, 62).copy()
        other = self.screen(900, 110, 62)
        hit = np.abs(other.astype(int) - 255).max(2) == 0
        page[hit] = 255                                        # a second, equally good box
        for near, want in (((962, 148), (960, 150)), ((898, 113), (900, 110))):
            at = find_box(page, 62, near=near)
            self.assertLess(max(abs(at[0] - want[0]), abs(at[1] - want[1])), 2)
        self.assertIsNone(find_box(self.screen(960, 150, 62), 62, near=(880, 100)))

    def test_colour_key_means_too_far_out(self):
        t = scan.Tablet.__new__(scan.Tablet)
        page = np.full((1920, 1200, 3), (40, 60, 100), np.uint8)
        self.assertFalse(t.colour_key(page))
        page[380:425, 305:355] = (160, 205, 90)
        self.assertFalse(t.colour_key(page))
        page[480:525, 100:152] = (125, 175, 55)
        self.assertTrue(t.colour_key(page))

    def test_no_box_is_none(self):
        self.assertIsNone(find_box(np.random.default_rng(2).integers(0, 255, (1920, 1200, 3)).astype(np.uint8)))
        self.assertIsNone(find_box(np.full((1920, 1200, 3), 255, np.uint8)))
        self.assertIsNone(find_box(np.zeros((960, 600, 3), np.uint8)))


if __name__ == '__main__':
    unittest.main()


class BannerSweepPlanTests(unittest.TestCase):
    def test_targets_cover_only_cells_with_land(self):
        off = [[.02, .02], [-.02, .02]]           # tiles from screen pixels, turned 45 degrees like the game
        pts = scan.sweep_targets([[50, 50, 52]], off, (1920, 1200, 3))
        self.assertTrue(pts)
        self.assertTrue(all(400 < x < 620 and 400 < y < 620 for x, y in pts))
        self.assertEqual(scan.sweep_targets([], off, (1920, 1200, 3)), [])


class BannerSweepRunTests(unittest.TestCase):
    def test_sweep_runs_end_to_end_on_a_fake_tablet(self):
        import tempfile

        class T:
            size, state, fingers = (600, 960), 2222, True

            def __init__(self):
                self.x, self.y, self.z = 300.0, 300.0, 0

            def awake_in_game(self): return True
            def touch(self): return True
            def my_city(self, rgb): return False

            def zoom(self, out=True):
                self.z = max(-12, self.z + (1 if out else -1))
                return True

            def screen(self):
                return np.random.default_rng(int(self.x * 7 + self.y * 13)).integers(0, 255, (960, 600, 3), dtype=np.uint8)

            def where(self, rgb):
                return (int(self.x), int(self.y)) if self.z <= -10 else None

            def swipe(self, x1, y1, x2, y2, ms):
                dx, dy = x1 - x2, y1 - y2
                self.x += .04 * dx + .04 * dy
                self.y += -.04 * dx + .04 * dy
        t = T()
        sc = scan.Scan(t, tempfile.mkdtemp(), lambda *a, **k: None, lambda n: None)
        sent = []

        def read(rgb, at, off):
            sent.append(at)
            return {'labels': 2 if t.z == -11 else 0}
        got = sc.banners([[48, 48, 50]], read)
        self.assertGreater(got, 0)
        self.assertGreater(len(sent), 3)
        self.assertTrue(callable(sc.go_to_tile))

    def test_sweep_takes_screenshots_while_the_map_moves(self):
        import tempfile
        import time as clock

        class T:
            size, state, fingers = (600, 960), 2222, True

            def __init__(self):
                self.x, self.y, self.z = 300.0, 300.0, 0

            def awake_in_game(self): return True
            def touch(self): return True
            def my_city(self, rgb): return False

            def zoom(self, out=True):
                self.z = max(-12, self.z + (1 if out else -1))
                return True

            def screen(self):
                self.shots = getattr(self, 'shots', 0) + 1
                img = np.random.default_rng(int(self.x * 7 + self.y * 13)).integers(0, 255, (960, 600, 3), dtype=np.uint8)
                img[0, 0, :2], img[0, 1, :2] = divmod(int(self.x) + 3000, 256), divmod(int(self.y) + 3000, 256)
                return img

            def where(self, rgb):
                return (int(self.x), int(self.y)) if self.z <= -10 else None

            def move(self, dx, dy):
                self.x += .04 * dx + .04 * dy
                self.y += -.04 * dx + .04 * dy

            def swipe(self, x1, y1, x2, y2, ms):
                self.move(x1 - x2, y1 - y2)

            def finger(self, paths, seconds, hold=.07):
                (x1, y1, x2, y2), = paths
                for _ in range(6):
                    self.move((x1 - x2) / 6, (y1 - y2) / 6)
                    start, until = getattr(self, 'shots', 0), clock.monotonic() + 2
                    while getattr(self, 'shots', 0) == start and clock.monotonic() < until:
                        clock.sleep(.005)     # like the real finger, the drag lasts while screenshots are taken
                self.drags = getattr(self, 'drags', 0) + 1
                return True
        t = T()
        said = []
        sc = scan.Scan(t, tempfile.mkdtemp(), said.append, lambda n: None)
        spots = []

        def read(rgb, at, off):
            spot = (int(rgb[0, 0, 0]) * 256 + int(rgb[0, 0, 1]) - 3000, int(rgb[0, 1, 0]) * 256 + int(rgb[0, 1, 1]) - 3000)
            spots.append(spot)
            return {'labels': 2 if t.z == -11 else 0, 'spot': list(spot)}
        got = sc.banners([[48, 46, 52], [49, 46, 52]], read)
        self.assertGreater(got, 0)
        self.assertTrue(any('sweeping without stopping' in line for line in said), said)
        self.assertTrue(any(line.startswith('Pass ') for line in said))
        self.assertGreater(getattr(t, 'drags', 0), 3)
        # the views reached the cells asked for: tiles 460-530 across, 480-500 down
        self.assertTrue(any(455 <= x <= 535 and 475 <= y <= 505 for x, y in spots), spots[-10:])

    def test_long_moves_keep_telling_hotbot_ron_is_going(self):
        import tempfile

        class T:
            size, fingers = (600, 960), True

            def __init__(self):
                self.x, self.y = 100.0, 100.0

            def screen(self):
                return np.zeros((960, 600, 3), np.uint8)

            def where(self, rgb):
                return None                      # the X:Y never reads: Ron goes on his own drags

            def swipe(self, x1, y1, x2, y2, ms):
                self.x += .01 * (x1 - x2)
        said = []
        sc = scan.Scan(T(), tempfile.mkdtemp(), said.append, lambda n: None)
        now = [0.0]

        def clock():
            now[0] += 30                         # every step of the move takes 30 seconds
            return now[0]
        sc.clock, sc.said = clock, 0.0
        sc.rgb, sc.view = sc.look()
        sc.here, sc.off = (100, 100), [[.01, 0], [0, .01]]
        sc.doing = 'View 5 of 9: moving to 1000:100'
        sc.go_to_tile((1000, 100), 40)
        self.assertGreaterEqual(said.count('View 5 of 9: moving to 1000:100'), 3)

    def test_hotbots_reading_puts_ron_back_where_he_really_is(self):
        import tempfile
        sc = scan.Scan(object(), tempfile.mkdtemp(), lambda *a: None, lambda n: None)
        sc.off, sc.here, sc.blind = [[.01, 0], [0, .01]], (500, 500), 7
        sc.px_total = np.array([300.0, -100.0])
        sc.fix = ((410, 200), np.array([100.0, 0.0]))   # read off a view taken 200 px of drags ago
        sc.use_fix()
        self.assertEqual(sc.here, (412, 199))
        self.assertEqual(sc.blind, 0)
        self.assertIsNone(sc.fix)
        sc.use_fix()                                     # nothing new: Ron stays put
        self.assertEqual(sc.here, (412, 199))

    def test_scattered_views_are_visited_nearest_first(self):
        import random
        rnd = random.Random(4)
        spots = [(rnd.randint(20, 1180), rnd.randint(20, 1180)) for _ in range(300)]
        off, shape = [[.0086, .0086], [-.0086, .0086]], (1920, 1200, 3)
        order = scan.nearest_first(spots, off, shape, (491, 488))
        self.assertEqual(sorted(order), sorted(spots))
        walk = lambda seq: sum(max(abs(a[0] - b[0]), abs(a[1] - b[1])) for a, b in zip(seq, seq[1:]))
        self.assertLess(walk(order), walk(spots) / 4)


class AdbRetryTests(unittest.TestCase):
    def test_a_screenshot_adb_times_out_on_is_asked_for_again(self):
        import subprocess
        from unittest import mock
        t = scan.Tablet.__new__(scan.Tablet)
        t.adb, t.serial, t.env = 'adb', None, {}
        ok = subprocess.CompletedProcess([], 0, b'x' * 20, b'')
        calls = [subprocess.TimeoutExpired('adb', 12), ok]
        with mock.patch.object(scan.subprocess, 'run', side_effect=lambda *a, **k: (lambda r: (_ for _ in ()).throw(r) if isinstance(r, Exception) else r)(calls.pop(0))), \
                mock.patch.object(scan.time, 'sleep'):
            self.assertEqual(t.call('exec-out', 'screencap', timeout=12), b'x' * 20)

    def test_a_tap_adb_times_out_on_is_not_sent_twice(self):
        import subprocess
        from unittest import mock
        t = scan.Tablet.__new__(scan.Tablet)
        t.adb, t.serial, t.env = 'adb', None, {}
        run = mock.Mock(side_effect=subprocess.TimeoutExpired('adb', 30))
        with mock.patch.object(scan.subprocess, 'run', run):
            with self.assertRaises(scan.TabletError):
                t.call('shell', 'input', 'tap', '1', '2')
        self.assertEqual(run.call_count, 1)


class PiReadingTests(unittest.TestCase):
    def test_names_are_read_on_the_pi_and_only_the_names_go_to_hotbot(self):
        from unittest import mock
        hot = scan.HotBot.__new__(scan.HotBot)
        sent = {}

        def call(path, data=None, kind='application/json', key=None, timeout=60):
            sent.update(path=path, data=data, kind=kind)
            return {'labels': 1}
        hot.call = call
        found = [('APX', 'Banner', 600.0, 960.0)]
        with mock.patch.object(scan, 'read_view', return_value=(found, (1200, 1920), ['[APX]Alliance'], (491, 488))):
            self.assertEqual(hot.read('job1', np.zeros((1920, 1200, 3), np.uint8), (490, 487), [[.02, 0], [0, .02]]), {'labels': 1})
        self.assertEqual(sent['kind'], 'application/json')
        body = json.loads(sent['data'])
        self.assertEqual(body['found'], [['APX', 'Banner', 600.0, 960.0]])
        self.assertEqual(body['spot'], [491, 488])
        self.assertLess(len(sent['data']), 2000)          # names, not a picture

    def test_the_pi_reader_finds_a_banner_name(self):
        import shutil
        if not shutil.which('tesseract'):
            self.skipTest('tesseract is not installed here')
        from PIL import ImageDraw, ImageFont
        img = scan.Image.new('RGB', (1200, 1920), (40, 60, 90))
        d = ImageDraw.Draw(img)
        try:
            font = ImageFont.truetype('DejaVuSans-Bold.ttf', 34)
        except OSError:
            font = ImageFont.load_default()
        d.text((400, 900), '[APX]Alliance Banner', fill=(255, 255, 255), font=font)
        d.text((420, 1700), '#2222 X:494 Y:507', fill=(255, 255, 255), font=font)
        found, size, seen, spot = scan.read_view(np.asarray(img))
        self.assertEqual(size, (1200, 1920))
        self.assertTrue(any(f[0] == 'APX' and f[1] == 'Banner' for f in found), found)
        self.assertEqual(spot, (494, 507))

    def test_the_cells_no_view_showed_are_found_for_going_back(self):
        off, size = [[.02, .02], [-.02, .02]], (1200, 1920)
        seen = scan.covered_cells((500, 500), off, size)
        self.assertIn('50,50', seen)
        left = scan.cells_still_to_do([[50, 40, 60]], seen)
        self.assertTrue(left)
        self.assertFalse(any(r[1] <= 50 <= r[2] for r in left))
        self.assertEqual(scan.cells_still_to_do([[50, 50, 50]], {'50,50'}), [])
