# tools/ron_map/ron_map_scan.py
"""Ron's whole-map scanner (Raspberry Pi side of `!ron map`).

Runs beside Ron as its own small service and as Ron's own user, so it uses the same
adb program and the same tablet pairing. It never edits Ron's files or settings.

It waits for HotBot to offer a scan (HotBot pauses Ron's monitor first), zooms the map
out, finds a corner, then works along the map row by row. Nothing is calibrated: after
every swipe it measures how far the picture really moved, so it knows where it is, where
the edges are, and when something went wrong. If it is not on a scrolling map it says so,
HotBot lets Ron's monitor bring the tablet back, and the scan starts again. The same goes for
a tablet or adb that stops answering.

It only swipes and pinches. It never taps anything. The pictures stay on the Pi until the end, then go to
HotBot as one ZIP. Touches go through scrcpy's official server (github.com/Genymobile/scrcpy), because
that is the only way this tablet accepts two fingers, and because it is many times faster.
"""
import hashlib
import io
import json
import os
import random
import re
import shutil
import socket
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image

__version__ = '1.8.0'
HOTBOT = os.environ.get('RON_MAP_HOTBOT', 'https://beneficial-enthusiasm-production-ecbe.up.railway.app')
SOURCE = ('https://raw.githubusercontent.com/Railsification/mistakeonwheels/main/'
          'tools/ron_map/ron_map_scan.py')
CONFIG_DIR = Path(os.environ.get('RON_CONFIG_DIR', '/etc/ron-burgundy'))
GAME = 'com.gof.global'
MAX_FRAMES = 1500
MAX_SECONDS = 60 * 60
ZIP_PART = 6 * 1024 * 1024
SCRCPY = ('3.3.3', 'https://github.com/Genymobile/scrcpy/releases/download/v3.3.3/scrcpy-server-v3.3.3',
          '7e70323ba7f259649dd4acce97ac4fefbae8102b2c6d91e2e7be613fd5354be0')
IMAGE_BYTES = 7_500_000
Image.MAX_IMAGE_PIXELS = None


STATE = Path(os.environ.get('STATE_DIRECTORY', '/var/lib/ron-map'))


class TabletError(Exception):
    """adb or the tablet itself is not answering."""


class Lost(Exception):
    """The screen is not a map that scrolls, or it jumped somewhere unknown."""

    def __init__(self, text, shots=()):
        super().__init__(text)
        self.shots = list(shots)     # (caption, picture) to show what Ron was looking at


class TooClose(Lost):
    """On the map, but zoomed in so far that the whole state cannot be photographed."""


class Stopped(Exception):
    pass


# ---- tablet ---------------------------------------------------------------------------

class Tablet:
    def __init__(self):
        self.adb = find_adb()
        self.serial = None
        # adb refuses to start when it cannot write its log, so give it a folder that is ours.
        self.env = {**os.environ, 'TMPDIR': str(STATE)}
        self.env.setdefault('HOME', os.path.expanduser('~'))
        keys = pairing_keys(self.env['HOME'])
        if keys:
            self.env['ADB_VENDOR_KEYS'] = ':'.join(keys)
        self.keys = len(keys)
        self.drag_ok, self.fingers, self.size = True, None, (1200, 1920)
        # An adb server we start is always stopped again, so Ron starts his own his own way.
        self.ours = not server_running(self.env)

    def ask(self, command):
        """A question for the tablet. An empty or unhappy answer is still an answer, not a fault."""
        return self.call('shell', f'{{ {command}\n}} 2>&1; echo', strict=False).decode('utf-8', 'replace')

    def call(self, *args, timeout=30, strict=True):
        cmd = [self.adb] + (['-s', self.serial] if self.serial else []) + list(args)
        try:
            p = subprocess.run(cmd, capture_output=True, timeout=timeout, env=self.env)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise TabletError(f'adb did not answer ({type(e).__name__})')
        if p.returncode and (strict or re.search(rb'(?m)^(adb: |error: )', p.stderr)):
            lines = [l for l in p.stderr.decode('utf-8', 'replace').splitlines() if l.strip() and not l.startswith('*')]
            raise TabletError('adb: ' + (' | '.join(lines)[:300] or f'{args[0]} failed ({p.returncode})'))
        return p.stdout

    def connect(self):
        self.serial = None
        rows = [l.split('\t') for l in self.call('devices').decode().splitlines()[1:] if '\t' in l]
        ready = [r[0] for r in rows if r[1].strip() == 'device']
        if len(ready) != 1:
            state = rows[0][1].strip() if rows else ''
            raise TabletError('No tablet is connected to the Pi' if not rows else
                              'More than one Android device is connected' if ready else
                              f'The tablet refused the Pi (unauthorized, {self.keys} pairing key(s) tried). It may be '
                              'showing an Allow USB debugging box' if state == 'unauthorized' else
                              'The tablet is ' + state)
        self.serial = ready[0]

    def touch(self):
        """Turn on fast touches. False keeps the slow way, which still works."""
        try:
            self.fingers = Fingers(self)
        except (TabletError, OSError, ValueError) as e:
            self.fingers = None
            say('fast touch is not available:', e)
        return bool(self.fingers)

    def finger(self, paths, seconds, hold=.07):
        """Move one or two fingers along straight lines, stop, then lift."""
        n = max(6, int(seconds / .016))
        try:
            for i, (x1, y1, _, _) in enumerate(paths):
                self.fingers.send(0, i + 1, x1, y1, self.size)
            for k in range(1, n + 1):
                part = k / n
                part = part * part * (3 - 2 * part)     # ease in and out like a hand
                for i, (x1, y1, x2, y2) in enumerate(paths):
                    self.fingers.send(2, i + 1, x1 + (x2 - x1) * part, y1 + (y2 - y1) * part, self.size)
                time.sleep(seconds / n)
            time.sleep(hold)
            for i, (_, _, x2, y2) in enumerate(paths):
                self.fingers.send(2, i + 1, x2, y2, self.size)
            for i, (_, _, x2, y2) in reversed(list(enumerate(paths))):
                self.fingers.send(1, i + 1, x2, y2, self.size)
            return True
        except OSError as e:
            say('fast touch dropped out:', e)
            self.fingers.close()
            self.fingers = None
            return False

    def revive(self, attempt):
        """Gentle first, firmer later. Ron's monitor is paused, so nothing else is using adb."""
        steps = (('kill-server',), ('start-server',), ('reconnect', 'offline'), ('reconnect',), ('kill-server',))
        step = steps[min(attempt, len(steps) - 1)]
        try:
            self.serial = None
            self.call(*step)
            if step[0] == 'kill-server':
                self.ours = True     # the next one to start is ours, with every pairing key loaded
        except TabletError as e:
            say('adb revive:', e)

    def close(self):
        if self.fingers:
            self.fingers.close()
            self.fingers = None
        if self.ours:
            try:
                self.serial = None
                self.call('kill-server')
            except TabletError as e:
                say('adb close:', e)

    def awake_in_game(self):
        """Only says no when the tablet clearly shows something else. The scroll test decides the rest."""
        self.ask('input keyevent 224')       # wake; does nothing when the screen is already on
        power = self.ask('dumpsys power | grep -E "mWakefulness=|Display Power: state="')
        if re.search(r'Asleep|Dozing|state=OFF', power):
            return False
        front = self.ask('dumpsys activity activities | grep -E "ResumedActivity"; '
                         'dumpsys window | grep -E "mCurrentFocus|mFocusedApp"')
        seen = re.findall(r'[ {]([a-z][\w]*(?:\.[\w]+)+)/', front)
        say('in front:', ', '.join(dict.fromkeys(seen)) or 'unknown')
        return not seen or GAME in seen

    def screen(self):
        raw = self.call('exec-out', 'screencap')
        if len(raw) > 16:
            w, h, fmt = np.frombuffer(raw[:12], '<u4')
            self.size = (int(w), int(h)) if w < 10000 and h < 10000 else self.size
            size = int(w) * int(h) * 4
            for head in (16, 12):
                if fmt in (1, 2) and 0 < size == len(raw) - head:
                    return np.frombuffer(raw, np.uint8, size, head).reshape(int(h), int(w), 4)[:, :, :3]
        raw = self.call('exec-out', 'screencap', '-p')
        at = raw.find(b'\x89PNG')
        if at < 0:
            raise TabletError('The tablet did not return a screenshot')
        return np.asarray(Image.open(io.BytesIO(raw[at:])).convert('RGB'))

    def swipe(self, x1, y1, x2, y2, ms):
        """Drag and stop before lifting, so the map does not keep gliding. Older tablets get a plain swipe."""
        if self.fingers and self.finger([(x1, y1, x2, y2)], random.uniform(.24, .34)):
            return
        if self.drag_ok:
            n, steps = 7, [f'input motionevent DOWN {int(x1)} {int(y1)}']
            for i in range(1, n + 1):
                part = i / n
                steps.append(f'input motionevent MOVE {int(x1 + (x2 - x1) * part)} {int(y1 + (y2 - y1) * part)}')
            steps += ['sleep 0.2', f'input motionevent MOVE {int(x2)} {int(y2)}', 'sleep 0.1',
                      f'input motionevent UP {int(x2)} {int(y2)}']
            if not re.search('error|unknown|usage|exception', self.ask('\n'.join(steps)), re.I):
                return
            self.drag_ok = False
        self.call('shell', f'input swipe {int(x1)} {int(y1)} {int(x2)} {int(y2)} {int(ms)}')

    def zoom_out(self):
        """Two-finger pinch about the centre. Returns False if this tablet will not allow it."""
        if self.fingers:
            w, h = self.size
            x, y = w * random.uniform(.42, .46), h * random.uniform(.46, .48)
            far, near = h * random.uniform(.15, .17), h * random.uniform(.025, .035)
            if self.finger([(x, y - far, x + 6, y - near), (x + 4, y + far, x - 5, y + near)], .45):
                return True
        info = self.ask('getevent -p 2>/dev/null')
        for block in re.split(r'(?m)^add device \d+: ', info)[1:]:
            dev = block.split()[0]
            codes = {c: (int(a), int(b)) for c, a, b in re.findall(
                r'\b(00[0-9a-f]{2})\s+: value -?\d+, min (-?\d+), max (-?\d+)', block)}
            if re.fullmatch(r'/dev/input/event\d+', dev) and {'002f', '0035', '0036', '0039'} <= codes.keys():
                script = pinch(dev, codes, bool(re.search(r'\b014a\b', block)))
                return not re.search('denied|not permitted|not found|no such', self.ask(script), re.I)
        return False


class Fingers:
    """scrcpy's server, used for touches only: no video, no sound, no clipboard."""

    def __init__(self, tablet):
        version, url, digest = SCRCPY
        jar = STATE / f'scrcpy-server-{version}'
        if not jar.is_file() or hashlib.sha256(jar.read_bytes()).hexdigest() != digest:
            with urllib.request.urlopen(url, timeout=60) as r:
                data = r.read(2_000_000)
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError('the scrcpy download did not match its published fingerprint')
            jar.write_bytes(data)
        self.t, self.sock, self.proc, self.port = tablet, None, None, None
        name = f'{random.randint(1, 0x7fffffff):08x}'
        try:
            tablet.call('push', str(jar), '/data/local/tmp/ron-map-touch.jar')
            self.port = int(tablet.call('forward', 'tcp:0', 'localabstract:scrcpy_' + name).decode().strip())
            self.proc = subprocess.Popen(
                [tablet.adb, '-s', tablet.serial, 'shell', 'CLASSPATH=/data/local/tmp/ron-map-touch.jar',
                 'app_process', '/', 'com.genymobile.scrcpy.Server', version, 'scid=' + name, 'tunnel_forward=true',
                 'video=false', 'audio=false', 'control=true', 'cleanup=false', 'clipboard_autosync=false',
                 'send_device_meta=false'],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=tablet.env)
            end = time.time() + 12
            while True:
                s = socket.create_connection(('127.0.0.1', self.port), timeout=3)
                try:
                    if s.recv(1):           # one byte means the tablet's side is really there
                        self.sock = s
                        s.settimeout(5)
                        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                        break
                except OSError:
                    pass
                s.close()
                if time.time() > end or self.proc.poll() is not None:
                    raise ValueError('the tablet did not start it')
                time.sleep(.2)
        except BaseException:
            self.close()
            raise

    def send(self, action, finger, x, y, size):
        w, h = size
        self.sock.sendall(struct.pack('>BBqiiHHHii', 2, action, finger, min(w - 1, max(0, round(x))),
                                      min(h - 1, max(0, round(y))), w, h, 0 if action == 1 else 0xffff, 0, 0))

    def close(self):
        if self.sock:
            self.sock.close()
        if self.proc:
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        if self.port:
            try:
                self.t.call('forward', '--remove', f'tcp:{self.port}')
            except TabletError:
                pass
        self.sock = self.proc = self.port = None


def pairing_keys(home):
    """Where Ron's tablet pairing is kept. adb reads the files itself; they are never copied or sent."""
    places = [Path(home) / '.android/adbkey', Path('/root/.android/adbkey'),
              Path('/etc/ron-burgundy/adbkey')] + sorted(Path('/home').glob('*/.android/adbkey'))
    for base in ('/var/lib/ron-burgundy', '/etc/ron-burgundy', '/opt/ron-burgundy'):
        for depth in ('', '*/', '*/*/', '*/*/*/'):
            try:
                places += sorted(Path(base).glob(depth + '.android/adbkey')) + sorted(Path(base).glob(depth + 'adbkey'))
            except OSError:
                pass
    found = []
    for p in places:
        try:
            if p.is_file() and os.access(p, os.R_OK) and str(p.resolve()) not in found:
                found.append(str(p.resolve()))
        except OSError:
            pass
    return found


def server_running(env):
    port = env.get('ANDROID_ADB_SERVER_PORT', '5037')
    try:
        socket.create_connection(('127.0.0.1', int(port)), timeout=2).close()
        return True
    except (OSError, ValueError):
        return False


def find_adb():
    places = [shutil.which('adb'), '/usr/bin/adb', '/usr/lib/android-sdk/platform-tools/adb']
    places += [str(p) for p in Path('/opt/ron-burgundy').glob('current/**/adb')]
    for p in places:
        if p and os.access(p, os.X_OK) and Path(p).is_file():
            return p
    raise TabletError("Ron's adb program was not found on the Pi")


def pinch(dev, codes, button):
    (x0, x1), (y0, y1) = codes['0035'], codes['0036']
    jx, jy = random.uniform(-.015, .015), random.uniform(-.015, .015)

    def pos(r, side):
        return (round(x0 + (x1 - x0) * (.5 + jx + side * r * .8)),
                round(y0 + (y1 - y0) * (.5 + jy + side * r * .5)))
    out, tid = [f'e(){{ sendevent {dev} $1 $2 $3 2>&1; }}'], random.randint(1000, 30000)
    for slot, side in ((0, 1), (1, -1)):
        x, y = pos(.36, side)
        out += [f'e 3 47 {slot}', f'e 3 57 {tid + slot}', f'e 3 53 {x}', f'e 3 54 {y}']
        for code, dec in (('0030', 48), ('003a', 58)):
            if code in codes:
                lo, hi = codes[code]
                out.append(f'e 3 {dec} {max(1, round(lo + (hi - lo) * .2))}')
    if button:
        out.append('e 1 330 1')
    out.append('e 0 0 0')
    for i in range(1, 13):
        for slot, side in ((0, 1), (1, -1)):
            x, y = pos(.36 - .29 * i / 12, side)
            out += [f'e 3 47 {slot}', f'e 3 53 {x}', f'e 3 54 {y}']
        out.append('e 0 0 0')
    for slot in (0, 1):  # always lift both fingers
        out += [f'e 3 47 {slot}', 'e 3 57 4294967295']
    if button:
        out.append('e 1 330 0')
    return '\n'.join(out + ['e 0 0 0'])


# ---- measuring how far the map moved ----------------------------------------------------

def crop_box(w, h):
    """The middle of the screen, clear of the game's buttons and chat bar."""
    return int(w * .10), int(h * .22), int(w * .90), int(h * .76)


def small(rgb, step=4):
    x0, y0, x1, y1 = crop_box(rgb.shape[1], rgb.shape[0])
    g = rgb[y0:y1, x0:x1].astype(np.float32).mean(2)
    g = g[:g.shape[0] // step * step, :g.shape[1] // step * step]
    return g.reshape(g.shape[0] // step, step, -1, step).mean((1, 3))


def overlap(a, b, dx, dy):
    """Match score of b against a when the view moved by (dx, dy)."""
    h, w = a.shape
    pa = a[max(0, dy):h + min(0, dy), max(0, dx):w + min(0, dx)]
    pb = b[max(0, -dy):h + min(0, -dy), max(0, -dx):w + min(0, -dx)]
    if pa.size < .12 * a.size:
        return -1.0
    pa, pb = pa - pa.mean(), pb - pb.mean()
    n = float(np.sqrt((pa ** 2).sum() * (pb ** 2).sum()))
    return float((pa * pb).sum()) / n if n > 1e-3 else -1.0


def agrees(dx, dy, want):
    """Did it move roughly the way it was pushed?"""
    size = want[0] ** 2 + want[1] ** 2
    along = dx * want[0] + dy * want[1]
    return .3 * size < along < 2.2 * size and abs(dx * want[1] - dy * want[0]) < .25 * size


def shift(a, b, want=None, thorough=True):
    """(dx, dy, score): how the view moved from a to b, in small() pixels."""
    h, w = a.shape
    best = (0, 0, overlap(a, b, 0, 0))

    def trial(dx, dy):
        nonlocal best
        s = overlap(a, b, dx, dy)
        if s > best[2] + .01:
            best = (dx, dy, s)

    def sure():
        return best[2] >= .6 or (want and best[2] >= .4 and agrees(best[0], best[1], want))
    win = np.hanning(h)[:, None] * np.hanning(w)[None, :]
    for k in (1, win):
        fa, fb = np.fft.rfft2((a - a.mean()) * k), np.fft.rfft2((b - b.mean()) * k)
        cross = fa * np.conj(fb)
        corr = np.fft.irfft2(cross / (np.abs(cross) + 1e-6), (h, w))
        for _ in range(5):
            y, x = np.unravel_index(int(corr.argmax()), corr.shape)
            for dy in {int(y), int(y) - h}:
                for dx in {int(x), int(x) - w}:
                    trial(dx, dy)
            if sure():
                return best
            corr[max(0, y - 2):y + 3, max(0, x - 2):x + 3] = -1
    if not thorough:
        return best
    # Slow and certain: try every shift much smaller, then sharpen the best few.
    f = max(3, round(max(h, w) / 45))
    sa, sb = (v[:h // f * f, :w // f * f].reshape(h // f, f, w // f, f).mean((1, 3)) for v in (a, b))
    top = sorted(((overlap(sa, sb, dx, dy), dx, dy) for dy in range(-h * 2 // f // 3, h * 2 // f // 3 + 1)
                  for dx in range(-w * 2 // f // 3, w * 2 // f // 3 + 1)), reverse=True)[:4]
    for _, cx, cy in top:
        for dy in range(cy * f - f, cy * f + f + 1, 2):
            for dx in range(cx * f - f, cx * f + f + 1, 2):
                trial(dx, dy)
    cx, cy, _ = best
    for dy in range(cy - 1, cy + 2):
        for dx in range(cx - 1, cx + 2):
            trial(dx, dy)
    return best


# ---- the scan -----------------------------------------------------------------------------

class Scan:
    GOOD = .55          # certain on its own
    FAIR = .35          # enough when it also moved the way it was pushed
    CLIMB = 150          # swipes allowed to find the top; a map this big needs zooming out first
    BLIND = 5           # moves in a row without a reading before giving up

    def __init__(self, tablet, folder, report, sleep=time.sleep):
        self.t, self.folder, self.report, self.sleep = tablet, Path(folder), report, sleep
        self.frames, self.pos, self.began, self.zoomed = [], [0.0, 0.0], time.time(), True
        self.scrolled, self.told, self.doing, self.moves = False, time.time(), '', 0
        self.pinches = []
        self.fast = False
        self.reach, self.blind, self.unsure, self.log, self.zooms = .42, 0, False, [], 0

    def started(self, rgb):
        pass

    def look(self):
        rgb = self.t.screen()
        return rgb, small(rgb)

    def start(self):
        if not self.t.awake_in_game():
            raise Lost('The game was not open on the tablet')
        self.report('Zooming the map out')
        self.rgb, self.view = self.look()
        self.fast = self.t.touch()
        still = 0
        for _ in range(14):
            if not self.t.zoom_out():
                self.zoomed = False
                break
            self.zooms += 1
            self.sleep(random.uniform(.6, .8))
            rgb, view = self.look()
            same = overlap(self.view, view, 0, 0)
            self.rgb, self.view = rgb, view
            self.pinches.append(f'{same:.2f}')
            still = still + 1 if same > .97 else 0
            if still == 3:       # one pinch can miss, three in a row means it is all the way out
                break
        self.sleep(1)
        self.rgb, self.view = self.look()
        if not any(self.move(dx, dy) for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0))):
            raise Lost('The screen did not scroll, so the tablet was not on the map' + self.story(),
                       [('What Ron was looking at', self.rgb)])
        self.scrolled = True
        self.started(self.rgb)

    def story(self):
        h, w = self.rgb.shape[:2]
        return (f' (screen {w}x{h}, zoom steps {" ".join(self.pinches) or "refused"}, {self.moves} swipes, '
                f'{len(self.frames)} kept, last readings '
                + (' '.join(self.log[-6:]) or 'none') + ')')

    def read(self, want, view, thorough=True):
        """How far the view really moved, or None when the reading cannot be trusted."""
        mx, my, score = shift(self.view, view, want, thorough)
        self.log.append(f'{score:.2f}')
        if score >= self.GOOD or (score >= self.FAIR and agrees(mx, my, want)):
            return mx * 4, my * 4
        return None

    def move(self, dx, dy, probe=False):
        """Move the view one step. True if it moved, False at the edge of the map."""
        self.moves += 1
        if time.time() - self.told > 40:
            self.told = time.time()
            self.report(f'{self.doing or "Scrolling"}: {self.moves} swipes, {len(self.frames)} screenshots, '
                        f'at {self.pos[0]:.0f},{self.pos[1]:.0f}, readings {" ".join(self.log[-3:])}')
        h, w = self.rgb.shape[:2]
        x0, y0, x1, y1 = crop_box(w, h)
        for attempt in range(1 if probe else 3):
            fx, fy = (x1 - x0) * self.reach * random.uniform(.94, 1.06), (y1 - y0) * self.reach * random.uniform(.94, 1.06)
            cx = (x0 + x1) / 2 + random.uniform(-.06, .06) * w
            cy = (y0 + y1) / 2 + random.uniform(-.06, .06) * h
            self.t.swipe(cx + dx * fx / 2, cy + dy * fy / 2, cx - dx * fx / 2, cy - dy * fy / 2,
                         random.randint(750, 1050))
            want = (dx * fx / 4, dy * fy / 4)
            for n, wait in enumerate((random.uniform(.15, .3), .5, 1.5, 3)):   # land may still be loading in
                self.sleep(wait)
                rgb, view = self.look()
                moved = self.read(want, view, n > 0)
                if moved:
                    break
            if not moved:
                if self.relocate(rgb, view):
                    self.blind = 0
                    return True
                self.blind += 1
                if self.blind > self.BLIND:
                    raise Lost('Ron lost his place on the map' + self.story(),
                               [('The last view Ron knew', self.rgb), ('What he saw next', rgb)])
                # Keep going on the distance he pushed, in smaller steps. Neighbouring rows correct it later.
                self.reach = max(.22, self.reach * .8)
                self.pos = [self.pos[0] + dx * fx, self.pos[1] + dy * fy]
                self.rgb, self.view, self.unsure = rgb, view, True
                return True
            self.rgb, self.view, self.blind = rgb, view, 0
            self.pos = [self.pos[0] + moved[0], self.pos[1] + moved[1]]
            if moved[0] * dx + moved[1] * dy > .25 * (fx if dx else fy):
                self.unsure = False
                return True
        if self.unsure and not probe:
            # After a jump, "stuck" may mean a popup instead of the edge. A map still scrolls some other way.
            if not any(self.move(a, b, True) for a, b in ((-dx, -dy), (dy, dx), (-dy, -dx))):
                raise Lost('Something opened over the map' + self.story(), [('What Ron was looking at', self.rgb)])
            self.unsure = False
        return False

    def relocate(self, rgb, view):
        """Find this view among the pictures already taken."""
        for f in sorted(self.frames, key=lambda f: abs(f['x'] - self.pos[0]) + abs(f['y'] - self.pos[1]))[:12]:
            mx, my, score = shift(f['view'].astype(np.float32), view, None, False)
            if score >= self.GOOD:
                self.pos, self.rgb, self.view = [f['x'] + mx * 4, f['y'] + my * 4], rgb, view
                return True
        return False

    def keep(self):
        """Save this view and pull its position into line with neighbouring rows."""
        h, w = self.rgb.shape[:2]
        x0, y0, x1, y1 = crop_box(w, h)
        near = [f for f in self.frames[:-1] if abs(f['x'] - self.pos[0]) < (x1 - x0) * .45
                and abs(f['y'] - self.pos[1]) < (y1 - y0) * .55]
        fixes = []
        for f in sorted(near, key=lambda f: abs(f['x'] - self.pos[0]) + abs(f['y'] - self.pos[1]))[:2]:
            want = ((self.pos[0] - f['x']) / 4, (self.pos[1] - f['y']) / 4)
            mx, my, score = shift(f['view'].astype(np.float32), self.view, want if any(want) else None, False)
            at = (f['x'] + mx * 4, f['y'] + my * 4)
            if score > .75 and abs(at[0] - self.pos[0]) < 120 and abs(at[1] - self.pos[1]) < 120:
                fixes.append(at)
        if fixes:
            self.pos = [sum(f[0] for f in fixes) / len(fixes), sum(f[1] for f in fixes) / len(fixes)]
        path = self.folder / f'{len(self.frames):04d}.jpg'
        Image.fromarray(np.ascontiguousarray(self.rgb[y0:y1, x0:x1])).save(path, quality=80)
        self.frames.append({'x': self.pos[0], 'y': self.pos[1], 'path': path, 'view': self.view.astype(np.uint8),
                            'w': x1 - x0, 'h': y1 - y0})
        if len(self.frames) % 25 == 1:
            self.report(f'{len(self.frames)} screenshots taken')

    def full(self):
        return len(self.frames) >= MAX_FRAMES or time.time() - self.began > MAX_SECONDS

    def run_to_edge(self, dx, dy, keep=False, limit=400):
        for _ in range(limit):
            if self.full() or not self.move(dx, dy):
                return
            if not self.frames and self.moves > self.CLIMB:
                raise TooClose('The map is still zoomed in too close to photograph the whole state' + self.story(),
                               [('This is as far out as Ron got', self.rgb)])
            if keep:
                self.keep()

    def go_to_x(self, x):
        for _ in range(200):
            gap = x - self.pos[0]
            if abs(gap) < .3 * self.rgb.shape[1] or not self.move(1 if gap > 0 else -1, 0):
                return

    def run(self):
        """Corner first, then left and right along each row until nothing is left below."""
        self.start()
        self.doing = 'Finding the top of the map'
        self.report(self.doing)
        for _ in range(4):           # the map may be a diamond, so climb along its edge
            y = self.pos[1]
            self.run_to_edge(0, -1)
            self.run_to_edge(-1, 0, limit=3)
            self.run_to_edge(0, -1)
            self.run_to_edge(1, 0, limit=6)
            self.run_to_edge(0, -1)
            if self.pos[1] > y - .1 * self.rgb.shape[0]:
                break
        self.doing = 'Photographing the map'
        self.keep()
        side = -1
        while not self.full():
            self.run_to_edge(side, 0, keep=True)
            a = self.pos[0]
            self.run_to_edge(-side, 0, keep=True)
            b = self.pos[0]
            side = -side
            for part in (0, .25, .5, .75, 1):      # step down from wherever the map allows it
                self.go_to_x(b + (a - b) * part)
                if self.move(0, 1):
                    self.keep()
                    break
            else:
                break
        return self.frames


# ---- pictures -------------------------------------------------------------------------------

def jpeg(img):
    for scale in (1, .85, .7, .55, .4):
        part = img if scale == 1 else img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))))
        for q in (88, 78, 66):
            out = io.BytesIO()
            part.save(out, 'JPEG', quality=q)
            if out.tell() <= IMAGE_BYTES:
                return out.getvalue()
    raise ValueError('Picture too large')


def mosaic(frames, box, scale):
    """Everything inside box (map pixels), drawn at scale."""
    x0, y0, x1, y1 = box
    out = Image.new('RGB', (max(1, round((x1 - x0) * scale)), max(1, round((y1 - y0) * scale))), (12, 34, 39))
    for f in frames:
        if f['x'] + f['w'] <= x0 or f['x'] >= x1 or f['y'] + f['h'] <= y0 or f['y'] >= y1:
            continue
        with Image.open(f['path']) as im:
            size = (max(1, round(f['w'] * scale) + 1), max(1, round(f['h'] * scale) + 1))
            out.paste(im.resize(size) if scale != 1 else im.copy(),
                      (round((f['x'] - x0) * scale), round((f['y'] - y0) * scale)))
    return out


def pictures(frames):
    """(name, caption, jpeg): the whole map first, then sharper sections if it is big."""
    x0, y0 = min(f['x'] for f in frames), min(f['y'] for f in frames)
    x1, y1 = max(f['x'] + f['w'] for f in frames), max(f['y'] + f['h'] for f in frames)
    w, h = x1 - x0, y1 - y0
    scale = min(1, 5000 / max(w, h))
    yield 'map-whole.jpg', f'Whole map, {len(frames)} screenshots', jpeg(mosaic(frames, (x0, y0, x1, y1), scale))
    if scale == 1:
        return
    n = min(4, int(np.ceil(max(w, h) / 4500)))
    part = min(1, 4500 / (max(w, h) / n))
    for r in range(n):
        for c in range(n):
            box = (x0 + w * c / n, y0 + h * r / n, x0 + w * (c + 1) / n, y0 + h * (r + 1) / n)
            if any(f['x'] + f['w'] > box[0] and f['x'] < box[2] and f['y'] + f['h'] > box[1] and f['y'] < box[3]
                   for f in frames):
                yield f'map-r{r + 1}-c{c + 1}.jpg', f'Row {r + 1}, column {c + 1} of {n}', jpeg(mosaic(frames, box, part))


# ---- HotBot -----------------------------------------------------------------------------------

def walk(o, key=''):
    if isinstance(o, dict):
        for k, v in o.items():
            yield from walk(v, str(k))
    elif isinstance(o, list):
        for v in o:
            yield from walk(v, key)
    elif isinstance(o, str):
        yield key, o


def ron_keys():
    """Ron's own HotBot key from his settings, the likeliest name first. Only ever sent to HotBot."""
    found = [('RON_BRIDGE_SECRET', os.environ.get('RON_BRIDGE_SECRET', ''))]
    for f in sorted(CONFIG_DIR.glob('*')):
        try:
            text = f.read_text('utf-8')
        except (OSError, UnicodeDecodeError):
            continue
        if f.suffix == '.json':
            try:
                found += list(walk(json.loads(text)))
            except ValueError:
                pass
        else:
            found += re.findall(r'(?m)^\s*(?:export\s+)?([A-Za-z_]+)\s*=\s*["\']?([^"\'\s]+)', text)
    found = [(k.lower(), v) for k, v in found if len(v) >= 12 and not v.startswith('http')
             and re.search(r'bridge|secret', k, re.I)]
    return list(dict.fromkeys(v for k, v in sorted(found, key=lambda kv: 'bridge' not in kv[0])))


class HotBot:
    def __init__(self):
        self.key, self.latest = None, ''

    def call(self, path, data=None, kind='application/json', key=None, timeout=60):
        req = urllib.request.Request(HOTBOT + path, data=data, headers={
            'Authorization': 'Bearer ' + (key or self.key), 'Content-Type': kind,
            'User-Agent': 'ron-map-scan/' + __version__})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())

    def job(self):
        for key in ([self.key] if self.key else ron_keys()):
            try:
                reply = self.call('/ron/map/next', key=key)
                self.key, self.latest = key, str(reply.get('latest') or '')
                return reply.get('job')
            except urllib.error.HTTPError as e:
                if e.code != 401:
                    raise
        self.key = None
        raise PermissionError("HotBot did not accept a key from Ron's settings")

    def status(self, ident, state, detail=''):
        body = json.dumps({'id': ident, 'state': state, 'detail': detail}).encode()
        for wait in (3, 10, 30, 60, None):
            try:
                return self.call('/ron/map/status', body)
            except (OSError, ValueError) as e:
                say('status not delivered:', e)
                if wait is None:
                    return {}
                if state == 'running':
                    return {}
                time.sleep(wait)

    def send_zip(self, ident, path):
        size = path.stat().st_size
        parts = max(1, -(-size // ZIP_PART))
        with path.open('rb') as f:
            for part in range(parts):
                data = f.read(ZIP_PART)
                q = urllib.parse.urlencode({'id': ident, 'part': part, 'parts': parts})
                for wait in (3, 10, 30, 60, None):
                    try:
                        self.call('/ron/map/zip?' + q, data, 'application/octet-stream', timeout=180)
                        break
                    except (OSError, ValueError) as e:
                        say('ZIP part not delivered:', part, e)
                        if wait is None:
                            raise
                        time.sleep(wait)

    def picture(self, ident, name, caption, data):
        q = urllib.parse.urlencode({'id': ident, 'name': name, 'caption': caption})
        for wait in (5, 15, 45, 90, None):
            try:
                return self.call('/ron/map/image?' + q, data, 'image/jpeg', timeout=180)
            except (OSError, ValueError) as e:
                say('picture not delivered:', name, e)
                if wait is None:
                    raise
                time.sleep(wait)


def say(*a):
    print(*a, flush=True)


def pack(frames, extras, target):
    """Everything in one ZIP: the joined map, every screenshot, and where each one sits."""
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_STORED) as z:
        if frames:
            z.writestr('map-whole.jpg', next(pictures(frames))[2])
            x0, y0 = min(f['x'] for f in frames), min(f['y'] for f in frames)
            z.writestr('positions.json', json.dumps([
                {'file': 'screenshots/' + f['path'].name, 'x': round(f['x'] - x0), 'y': round(f['y'] - y0),
                 'w': f['w'], 'h': f['h']} for f in frames]))
            for f in frames:
                z.write(f['path'], 'screenshots/' + f['path'].name)
        for i, (caption, rgb) in enumerate(extras):
            name = re.sub('[^a-z0-9]+', '-', caption.lower())
            z.writestr(f'what-ron-saw/{i + 1}-{name}.jpg', jpeg(Image.fromarray(np.ascontiguousarray(rgb))))
    return target


def show(hot, ident, e):
    for i, (caption, rgb) in enumerate(getattr(e, 'shots', ())):
        try:
            img = Image.fromarray(np.ascontiguousarray(rgb))
            hot.picture(ident, f'view-{int(time.time())}-{i}.jpg', caption, jpeg(img))
        except (OSError, ValueError) as bad:
            say('could not show the screen:', bad)


def do_job(hot, ident, tablet=None, sleep=time.sleep):
    folder = Path(os.environ.get('STATE_DIRECTORY', str(STATE))) / 'frames'
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    bundle, seen, frames = folder.parent / 'ron-map.zip', [], []
    bundle.unlink(missing_ok=True)

    def report(text):
        say(text)
        if hot.status(ident, 'running', text).get('stop'):
            raise Stopped
    try:
        report('Connecting to the tablet')
        tablet = tablet or Tablet()
        for attempt in range(6):
            try:
                tablet.connect()
                break
            except TabletError as e:
                say('connect:', e)
                if attempt == 5:
                    raise
                tablet.revive(attempt)
                sleep(8)
        for go in range(3):
            scan = Scan(tablet, folder, report, sleep)
            scan.started = lambda rgb: seen.append(('Starting view', rgb))
            try:
                frames = scan.run()
                break
            except Lost as e:
                if go == 2 or not scan.scrolled or isinstance(e, TooClose):
                    raise
                # Still in the game, so start over on the spot instead of waiting for Ron's monitor.
                say('starting over:', e)
                seen += e.shots
                for old in folder.glob('*.jpg'):
                    old.unlink()
                report('Lost his place, starting over')
        took = int(time.time() - scan.began)
        report(f'Packing {len(frames)} screenshots into a ZIP')
        hot.send_zip(ident, pack(frames, seen, bundle))
        note = f'{len(frames)} screenshots in {took // 60} min {took % 60} s.'
        if not scan.zoomed:
            note += ' The tablet refused the zoom, so it was scanned at the zoom it was on.'
        if scan.full():
            note += ' It hit the size limit before the end, so part of the map is missing.'
        end = 'completed', note
    except Stopped:
        end = 'failed', 'Stopped'
    except (Lost, TabletError) as e:
        end = 'failed' if isinstance(e, TooClose) else 'lost', str(e)
        seen += getattr(e, 'shots', [])
        if seen:
            try:
                hot.send_zip(ident, pack([], seen, bundle))
            except (OSError, ValueError) as bad:
                say('could not send what Ron saw:', bad)
    except Exception as e:
        say('scan failed:', repr(e))
        end = 'failed', f'Scanner error: {type(e).__name__}'
    finally:
        if tablet:
            tablet.close()      # before HotBot hands the tablet back to Ron
        shutil.rmtree(folder, ignore_errors=True)
        bundle.unlink(missing_ok=True)
    hot.status(ident, *end)


def newer(text):
    m = re.search(r"(?m)^__version__ = '(\d+(?:\.\d+)*)'", text)
    return bool(m) and tuple(map(int, m.group(1).split('.'))) > tuple(map(int, __version__.split('.')))


def update():
    """Pick up a newer scanner from GitHub. Ron's own updater is separate and untouched."""
    me = Path(__file__).resolve()
    try:
        with urllib.request.urlopen(f'{SOURCE}?t={int(time.time())}', timeout=30) as r:
            text = r.read(400_000).decode()
        if not newer(text):
            return
        new = me.with_name('new_scan.py')
        new.write_text(text)
        ok = subprocess.run([sys.executable, str(new), '--check'], capture_output=True, timeout=60).returncode == 0
        if not ok:
            say('newer scanner failed its check, keeping', __version__)
            new.unlink()
            return
        new.replace(me)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        say('update check failed:', e)
        return
    say('updated from', __version__)
    os.execv(sys.executable, [sys.executable, str(me)])


def check():
    """Used by the installer and the updater: the maths works on this Pi."""
    rng = np.random.default_rng(1)
    big = np.repeat(np.repeat(rng.random((60, 60)), 8, 0), 8, 1).astype(np.float32)
    dx, dy, score = shift(big[100:300, 100:260], big[130:330, 80:240])
    return (dx, dy) == (-20, 30) and score > .99


def main():
    hot, checked, fault = HotBot(), 0.0, ''
    say('ron-map-scan', __version__)
    while True:
        if time.time() - checked > 1800:
            checked = time.time()
            update()
        try:
            job = hot.job()
            fault = ''
            if newer(f"__version__ = '{hot.latest}'") and time.time() - checked > 60:
                checked = time.time()
                update()
            if job:
                do_job(hot, job['id'])
                checked = 0.0   # a fix may be waiting on GitHub
        except (OSError, ValueError) as e:
            if str(e) != fault:
                fault = str(e)
                say('waiting for HotBot:', fault)
            time.sleep(15)
        time.sleep(5)


if __name__ == '__main__':
    if '--check' in sys.argv:
        sys.exit(0 if check() else 1)
    main()
