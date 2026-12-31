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

It swipes and pinches. The one button it presses is the game's own My City arrow, to get back to Ron's
state when the map is somewhere else. The pictures stay on the Pi until the end, then go to
HotBot as one ZIP.

1.19.0: between scans it also watches the tablet for Ron (the rescue watchdog). Every few minutes, at
a random time, it looks once. If the screen is asleep it wakes it; if the game is not in front it opens
it. If the game is open but has not shown the World Map for a long stretch it presses Back, then later
Back again, then closes and reopens the game, and tells HotBot (which posts in Ron's Discord channel).
Ron's own monitor then takes the tablet from the World Map as usual.
1.19.1: the watchdog looks straight after every scan attempt ends (a lost scan is the moment the tablet
most needs it) and counts a lost scan as time away from the map, so Back and reopening come sooner.
1.19.2: two scans in a row that cannot move the map at all mean the game is frozen or covered, even if the
map coordinates still show underneath, so the watchdog reopens the game (still at most once every two hours).
Every look is also logged to HotBot (not posted) so a failed rescue can be seen from Railway.
1.19.3: each Back press and each "stuck" report also sends HotBot a picture of what the tablet shows, which
HotBot posts in Ron's channel, so the screen Ron cannot get past can be seen.
1.20.0: Back on the city screen opens "Quit game?", which is how 1.19.x left the game stuck. Now, off the map
for two looks in a row: if the screen is dimmed (a popup or the Quit game? box is open) it presses Back to
close it; otherwise (the city, or any undimmed screen) it taps the World button, at a random spot inside it.
It never presses Back on an undimmed screen.
1.21.0: the "Quit game?" box ignores Back, so the rescue now spots it (orange Cancel, blue Confirm) and taps
Cancel. One look also carries on step by step (Cancel, then World, then check) instead of waiting minutes
between steps.
1.22.0: the World button is tapped only when the city screen is recognised (its bottom bar and the World
icon). On the chat screen that spot is Send, so chat is now recognised (dark title bar, light text box,
grey Send) and closed with its own back arrow. Any other screen gets Back.
1.23.0: the rescue watchdog only runs while rescue mode is ON in HotBot (`!ron rescue on` or the Pi
dashboard switch). It is OFF by default, so normally the scanner never touches the tablet between scans. Touches go through scrcpy's official server (github.com/Genymobile/scrcpy), because
that is the only way this tablet accepts two fingers, and because it is many times faster.
"""
import base64
import hashlib
import io
import itertools
import json
import threading
import queue
import os
import random
import re
import shutil
import socket
import struct
import subprocess
import sys
import time
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
from PIL import Image

__version__ = '1.30.1'
HOTBOT = os.environ.get('RON_MAP_HOTBOT', 'https://beneficial-enthusiasm-production-ecbe.up.railway.app')
SOURCE = ('https://raw.githubusercontent.com/Railsification/mistakeonwheels/main/'
          'tools/ron_map/ron_map_scan.py')
CONFIG_DIR = Path(os.environ.get('RON_CONFIG_DIR', '/etc/ron-burgundy'))
GAME = 'com.gof.global'
MAX_FRAMES = 5000
MAX_SECONDS = 3 * 60 * 60
BEAT_SECONDS = 120               # HotBot gives up on a scan that is quiet for 12 minutes
MOVE_SECONDS = 1.3              # one drag across most of the screen while recording
SEND_EVERY = .55                # send HotBot a screenshot each time the map has moved this much of the screen
READERS = 4                     # views HotBot reads at once
SWEEP_SECONDS = 14 * 60 * 60   # one run; HotBot posts what is done and the next run carries on
MAP_SIZE = 1199              # X and Y both run from 0 to this
ZIP_ROOM = 180 * 1024 * 1024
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
        self.digits, self.state, self.wants_fast = Digits(), None, False
        # An adb server we start is always stopped again, so Ron starts his own his own way.
        self.ours = not server_running(self.env)

    def ask(self, command):
        """A question for the tablet. An empty or unhappy answer is still an answer, not a fault."""
        return self.call('shell', f'{{ {command}\n}} 2>&1; echo', strict=False).decode('utf-8', 'replace')

    def call(self, *args, timeout=30, strict=True):
        cmd = [self.adb] + (['-s', self.serial] if self.serial else []) + list(args)
        tries = 3 if args[:2] == ('exec-out', 'screencap') else 1   # a screenshot is safe to ask for again
        for k in range(tries):
            try:
                p = subprocess.run(cmd, capture_output=True, timeout=timeout, env=self.env)
                break
            except subprocess.TimeoutExpired as e:
                if k + 1 == tries:
                    raise TabletError(f'adb did not answer ({type(e).__name__})')
                time.sleep(3)               # adb hiccups now and then on a long sweep: ask again
            except OSError as e:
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
            self.wants_fast = True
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
        raw = self.call('exec-out', 'screencap', timeout=12)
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

    def where(self, rgb):
        """The X and Y the game itself prints at the bottom of the map, or None. Other states do not count."""
        tile = self.digits.coordinates(rgb)
        return tile if not self.state or self.digits.state in (None, self.state) else None

    def again(self, work):
        """Do it, and when adb stops answering, bring adb back and carry on from the same spot."""
        for n in range(5):
            try:
                return work()
            except TabletError as e:
                if n == 4:
                    raise
                say('adb dropped out, bringing it back:', e)
                fast = bool(self.fingers) or self.wants_fast
                if self.fingers:
                    self.fingers.close()
                    self.fingers = None
                time.sleep(2 + 3 * n)
                self.revive(n)
                time.sleep(2)
                try:
                    self.connect()
                    if fast:
                        self.touch()
                except TabletError as bad:
                    say('not back yet:', bad)

    def press(self, x, y):
        if not (self.fingers and self.finger([(x, y, x + 1, y + 1)], .08, .02)):
            self.call('shell', f'input tap {int(x)} {int(y)}')

    def plain_map(self, rgb):
        """The overview's Resources filter paints the land green over the territories. Switch it back to Threats."""
        h, w = rgb.shape[:2]

        def ticked(y):
            p = rgb[int(h * (y - .011)):int(h * (y + .011)), int(w * .068):int(w * .103)].astype(int)
            return float(((p[..., 1] > 170) & (p[..., 0] < 145) & (p[..., 2] < 145)).mean()) > .06
        if not ticked(.158):
            return False
        self.press(w * .0855, h * (.158 if ticked(.119) else .119))
        return True

    def resource_map(self, rgb):
        """Tick the Resources filter. True when it was pressed, False when it is already on or not on screen."""
        h, w = rgb.shape[:2]

        def green(y):
            p = rgb[int(h * (y - .011)):int(h * (y + .011)), int(w * .068):int(w * .103)].astype(int)
            return float(((p[..., 1] > 170) & (p[..., 0] < 145) & (p[..., 2] < 145)).mean()) > .06
        if green(.158) or not green(.119):
            return False
        self.press(w * .0855, h * .158)
        return True

    def colour_key(self, rgb):
        """The Resources panel lists land levels in greens, so the map is still too far out for the nodes."""
        h, w = rgb.shape[:2]
        for x, y in ((.275, .209), (.105, .262)):
            p = rgb[int(h * (y - .004)):int(h * (y + .004)), int(w * (x - .006)):int(w * (x + .006))].reshape(-1, 3)
            r, g, b = np.median(p, 0).astype(int)
            if g - b < 50 or g < 110:
                return False
        return True

    def abroad(self, rgb):
        """The game's My City arrow only shows when the map is in another state: a blue disc, always in one place."""
        h, w = rgb.shape[:2]
        for x, y in ((.394, .729), (.363, .747), (.424, .747), (.394, .766)):
            r, g, b = (int(v) for v in rgb[int(h * y), int(w * x)])
            if not (b > 115 and b - r > 80 and 60 < g < 125 and r < 60):
                return False
        # Land at night can be that blue, but it has no white house drawn on it.
        house = rgb[int(h * .737):int(h * .758), int(w * .377):int(w * .411)].min(2) > 190
        return .25 < float(house.mean()) < .75

    def my_city(self, rgb):
        """Press the game's My City arrow if it is showing: a blue disc, always in the same place."""
        if not self.abroad(rgb):
            return False
        h, w = rgb.shape[:2]
        x, y = w * random.uniform(.46, .53), h * random.uniform(.744, .751)
        if not (self.fingers and self.finger([(x, y, x + 1, y + 1)], .08, .02)):
            self.call('shell', f'input tap {int(x)} {int(y)}')
        return True

    def zoom(self, out=True):
        """A small zoom step about the centre. Returns False if this tablet will not allow it."""
        if self.fingers:
            w, h = self.size
            x, y = w * random.uniform(.42, .46), h * random.uniform(.46, .48)
            far = h * random.uniform(.15, .16)
            near = far * random.uniform(.64, .68)
            a, b = (far, near) if out else (near, far)
            if self.finger([(x, y - a, x + 4, y - b), (x + 4, y + a, x, y + b)], .35):
                return True
        return out and self.zoom_out()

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


# ---- reading the game's numbers ------------------------------------------------------------

DIGITS = (
    'eNqFlklok1EQx+dLjKmx2qAHRW3NQamo2IIgwf0ogrQKnlwPXoqiRW9qietBUVvw7oKe6pLqQQShaQ+Ch0oUXECrnwrinq/umjYZ'
    '38y8raD4DukvL2+Z5T/zCgDB9vDjRZCxGdW4zjiWEKvNxCsUhIj9xHmsrFwU4Q/iCO8DLMdhhQmspnlTBmAc/lYzQYRbAWrxG60s'
    'YA/ARPxCnMM+gDrhLaN4iHhI+AXxfeF7xK9krzpnAn4VS7oAxuMvhbEI2wFqjA3K6DGI18g2moEiVo+2If6kXS3sFx0JkPR8hE3O'
    'd4C23sFDGmHyvui1xmAXsrc04ioiI5pjHsNct4aML1ue7s0nR7Hdq6yv/JX9NTX/POf/59f8k727Iv9exwnPl+CUCVXj5ejTjQzj'
    'ao7nW/ld4txFfEaYlbDhTgayyAqRscu7YQZWLae8+emepcs44zJycqZOwTnDU7GSccc/MDgFq62Gz6LJKUzDars5pCjWaz08chnF'
    '4W2zSCexvPjyhvITCVc8JjuD/c8GBkqDAxKh7K3nT3frc3jRQeZOXl5Oi5JLJfWFrZhzJA1rtD45kCG+tP52UllY7vN879KrZ6tY'
    'ayfn0QU6DjuJ9fx8kxdav+oqSjXxt6KXlwVe/BsQLS/3+CwrItbxZM+kHZJfqgoaPcQSE85F0Inu2vjeu9H73fYU2HjladrqTceB'
    'U4c2p5HjFDrmaj4gxkfOx1p0rPR10nABXyY0x9VftYW5ntpZQc7hriLM3UytIW4ir8fIvQXqMMqKz9IlL8SUbyNrVVsyo9JaZxmH'
    '3Dz2xY93d3dfoqZz2soZv9s8Rhw3LcthE5NsOHJYY4fzV46VWtCilELGx62NYVn6NqUwyz6iNFbt+jlX047V1i+QWGeDfAXxtoum'
    'LDSOlYUrzbCYE1YrMirSopTIl/t5UrY1ESfEBp6HkI8osojV+/JwfYc4ltAXNDu/JD7J0NNw/ASWRUBLKZgRnjci0fVouKqftZKZ'
    'DxZmyGSr80C/ZTy8Wgsiq0Nlk+snqVEl8tVrRf1eyR6wWyP9vEj/NylVJv20W/PytulKtscota00XO81wBbPgpxnfM5rFPM/2FuT'
    'eSzrqI0NrXyC0KaR8o7mhwbN3zlRKqxzpafl9SdyaOnXmZwjeVXreLOUep4zrj7fHesV0Uy0pcBOWdbvhVZgVlWGSzC541h1grQL'
    'Lht98mYzLEF2n3pGQb/p2hfOl/wLI8GVN+h32kQc73BG/wBfvEFw')     # 0 1 2 3 4 6 7 9 as the game draws them, 24x24 each


class Digits:
    """Reads the map coordinates with nothing but numpy.

    5 and 8 start out built from the other digits. The game's UTC clock is in the same lettering
    and Ron knows the time, so he swaps in the real ones the first time the clock shows them.
    """

    def __init__(self):
        raw = np.frombuffer(zlib.decompress(base64.b64decode(''.join(DIGITS))), np.uint8)
        cells = (np.stack([raw >> 4, raw & 15], 1).ravel() / 15).astype(np.float32).reshape(8, 24, 24)
        self.known = dict(zip('01234679', cells))
        three, six, seven = (self.known[k] for k in '367')
        five, x = np.zeros((24, 24), np.float32), int(np.flatnonzero(three.max(0) > .5)[0]) + 1
        five[:5] = seven[:5]
        five[2:12, x:x + max(3, int((seven[2] > .5).sum() * .28))] = 1
        five[9:14] = np.maximum(five[9:14], six[9:14] * (np.arange(24) >= x))
        five[13:] = three[13:]
        self.known.update({'5': five, '8': np.maximum(three, three[:, ::-1])})
        self.learned, self.offsets, self.last, self.state = set(), [], '', None

    @staticmethod
    def shapes(rgb, box, level):
        """Every separate mark in a strip of text, left to right: (left, right, height share, 24x24 shape)."""
        h, w = rgb.shape[:2]
        part = rgb[int(h * box[1]):int(h * box[3]), int(w * box[0]):int(w * box[2])]
        img = Image.fromarray(np.ascontiguousarray(part)).convert('L')
        m = np.asarray(img.resize((img.width * 3, img.height * 3), Image.BICUBIC)) > level
        on = np.flatnonzero(np.diff(np.r_[0, m.any(0).astype(np.int8), 0]))
        out = []
        for a, b in zip(on[::2], on[1::2]):
            rows = np.flatnonzero(m[:, a:b].any(1))
            sub = m[rows[0]:rows[-1] + 1, a:b]
            if sub.size < 30:
                continue
            width = min(24, max(3, round(sub.shape[1] * 24 / sub.shape[0])))
            cell = np.zeros((24, 24), np.float32)
            left = (24 - width) // 2
            cell[:, left:left + width] = np.asarray(
                Image.fromarray((sub * 255).astype(np.uint8)).resize((width, 24), Image.BOX)) / 255
            out.append((int(a), int(b), sub.shape[0], cell))
        return out

    def digit(self, cell):
        b, best = cell - cell.mean(), ('', -1.0)
        for k, t in self.known.items():
            c = t - t.mean()
            for dx in (-1, 0, 1):
                s = np.roll(c, dx, 1)
                score = float((b * s).sum() / np.sqrt((b * b).sum() * (s * s).sum() + 1e-9))
                if score > best[1]:
                    best = (k, score)
        return best

    def number(self, marks, top=MAP_SIZE):
        read = [self.digit(m[3]) for m in marks]
        if not 1 <= len(read) <= 4 or min(s for _, s in read) < .7:
            return None
        n = int(''.join(k for k, _ in read))
        return n if n <= top else None

    def coordinates(self, rgb):
        self.watch_clock(rgb)
        for level in (190, 170, 210, 225):
            marks = self.shapes(rgb, (.29, .8235, .655, .846), level)
            if len(marks) < 6:
                continue
            tall = float(np.median([m[2] for m in marks if m[2] > 25] or [0]))
            dots = [i for i, m in enumerate(marks) if .35 * tall < m[2] < .75 * tall and m[1] - m[0] < .3 * tall]
            for one, two in zip(dots, dots[1:]):
                end = two + 1
                while end < len(marks) and abs(marks[end][2] - tall) < .2 * tall and marks[end][0] - marks[end - 1][1] < .6 * tall:
                    end += 1
                x, y = self.number(marks[one + 1:two - 1]), self.number(marks[two + 1:end])
                self.last = f'{x}:{y}'
                if x is not None and y is not None:
                    at = one - 1                       # the X; the state number is just before it
                    while at > 0 and one - 1 - at < 4 and abs(marks[at - 1][2] - tall) < .2 * tall \
                            and self.digit(marks[at - 1][3])[1] > .75:
                        at -= 1
                    self.state = self.number(marks[at:one - 1], 9999) if at < one - 1 else None
                    return x, y
            self.last = f'{len(marks)} marks, {len(dots)} colons'
        return None

    def watch_clock(self, rgb, now=None):
        """Learn the real 5 and 8 from the clock at the top of the screen."""
        if len(self.learned) == 2:
            return
        now = now or datetime.now(timezone.utc)
        marks = [m for m in self.shapes(rgb, (.2167, .0104, .4625, .0271), 190) if m[2] > 45]
        if len(marks) != 13:              # U T C, then MMDDHHMMSS
            return
        cells = [m[3] for m in marks[3:]]
        text = ''.join(self.digit(c)[0] for c in cells)

        def shown(t):
            return t.strftime('%m%d%H%M%S')
        if not set(text) & {'5', '8'}:
            near = [o for o in range(-90, 91) if shown(now + timedelta(seconds=o)) == text]
            if near:
                self.offsets.append(near[0])
        if len(self.offsets) < 2:
            return
        off = float(np.median(self.offsets))
        real = shown(now + timedelta(seconds=off))
        if any(a != b for a, b in zip(text, real) if b not in '58'):
            return                        # between two seconds; wait for a clean one
        for cell, k in zip(cells, real):
            if k in '58' and k not in self.learned:
                self.known[k] = cell
                self.learned.add(k)


# ---- the state overview ---------------------------------------------------------------------
# Zoomed out, the game hides the coordinates but draws a mini-map of the state with a white box for
# the view. All numbers are for a 1200 pixel wide screen.

MINI = (968.2, 128.6, 130.2, 98.4)      # centre of the state's diamond, half its width, half its height
MINI_AREA = (740, 1200, 0, 290)         # where the box can be: left, right, top, bottom
MINI_TALL = (86, 103)                   # box height at the zoom that fills every territory with its colour

NODE_SCALE = 113.8                       # screen pixels for each mini-map pixel when that box is 62 high
NODE_TALL = (57, 76)                     # box height at the zoom that shows alliance resource nodes


def mini_box(rgb, tall=None, score_too=False, near=None):
    """(x, y, height) of the view box on the mini-map, or None. Give its height once known."""
    h, w = rgb.shape[:2]
    x0, x1, y0, y1 = MINI_AREA
    part = np.ascontiguousarray(rgb[:int(y1 * w / 1200), int(x0 * w / 1200):])
    img = Image.fromarray(part)
    if w != 1200:
        img = img.resize((x1 - x0, y1), Image.BILINEAR)
    white = (np.asarray(img).min(2) > 222).astype(np.float32)
    pad = 80                            # near the top of the state the box runs off the screen
    m = np.full((white.shape[0] + pad, white.shape[1]), np.nan, np.float32)
    m[pad:] = white
    known = np.pad(np.cumsum(np.cumsum(~np.isnan(m), 0), 1), ((1, 0), (1, 0)))
    total = np.pad(np.cumsum(np.cumsum(np.nan_to_num(m), 0, np.float64), 1), ((1, 0), (1, 0)))
    H, W = m.shape
    best = (0, None)
    for t in ([tall] if tall else range(56, 192, 4)):
        for wide in (round(t * .59),):
            nh, nw = H - t - 4, W - wide - 4
            if nh < 1 or nw < 1:
                continue

            def line(dy, dx, hh, ww):
                def add(a):
                    a = a[dy:, dx:]
                    return a[hh:hh + nh, ww:ww + nw] - a[:nh, ww:ww + nw] - a[hh:hh + nh, :nw] + a[:nh, :nw]
                n = add(known)
                return np.where(n > 0, add(total) / np.maximum(n, 1), np.nan)
            c = max(7, t // 8)              # the corners are round
            edges = np.stack([line(1, c, 3, wide - 2 * c), line(t + 1, c, 3, wide - 2 * c),
                              line(c, 1, t - 2 * c, 3), line(c, wide + 1, t - 2 * c, 3)])
            inner = np.stack([line(9, c, 3, wide - 2 * c), line(t - 8, c, 3, wide - 2 * c),
                              line(c, 9, t - 2 * c, 3), line(c, wide - 7, t - 2 * c, 3)])
            seen = (~np.isnan(edges)).sum(0)
            score = np.where(seen >= 3, np.nansum(np.nan_to_num(edges) - np.nan_to_num(inner), 0) / np.maximum(seen, 1), 0)
            if near:                        # one swipe only moves the box a little; white labels elsewhere are not it
                gx = np.abs(np.arange(nw) + 2 + wide / 2 + x0 - near[0]) < 14
                gy = np.abs(np.arange(nh) + 2 + t / 2 - pad - near[1]) < 14
                score = np.where(gy[:, None] & gx[None, :], score, 0)
            k = int(score.argmax())
            if score.flat[k] > best[0]:
                y, x = divmod(k, nw)
                best = float(score.flat[k]), (x + 2 + wide / 2 + x0, y + 2 + t / 2 - pad, t)
    if not tall and best[1]:               # found roughly; now the exact size
        t = best[1][2]
        near = [mini_box(rgb, t + d, True) for d in (-2, 0, 2)]
        best = max((n for n in near if n), key=lambda n: n[0], default=best)
    if score_too:
        return best
    if best[0] <= .5:
        return None
    x, y, t = best[1]
    if tall:                                # settle it to a fraction of a pixel on the outline itself
        glow = np.zeros((H, W), np.float32)
        glow[pad:] = np.clip(np.asarray(img).min(2).astype(np.float32) - 190, 0, 60)
        cx, cy, half = x - x0, y + pad, t * .295
        a, b = int(cy - t * .3), int(cy + t * .3)
        c, d = int(cx - half * .5), int(cx + half * .5)

        def middle(v, at):
            lo = max(0, int(round(at)) - 5)
            v = v[lo:lo + 11]
            v = np.clip(v - v.max(initial=0) * .4, 0, None)
            return lo + float((v * np.arange(len(v))).sum() / v.sum()) if v.sum() > 0 else at
        # medians across the line, so the icons and dots under the box do not pull it sideways
        cols, rows = np.median(glow[max(pad, a):b], 0), np.median(glow[:, c:d], 1)
        x = (middle(cols, cx - half) + middle(cols, cx + half)) / 2 + x0
        low = middle(rows, cy + t / 2)
        y = (low - t / 2 if cy - t / 2 - 4 < pad else (middle(rows, cy - t / 2) + low) / 2) - pad
    return x, y, t


# ---- the scan -----------------------------------------------------------------------------

class Scan:
    GOOD = .55          # certain on its own
    FAIR = .35          # enough when it also moved the way it was pushed
    CLIMB = 150          # swipes allowed to find the top; a map this big needs zooming out first
    BLIND = 5           # moves in a row without a reading before giving up

    def __init__(self, tablet, folder, report, sleep=time.sleep):
        self.t, self.folder, self.sleep = tablet, Path(folder), sleep
        self.said, self.doing, self.clock = time.monotonic(), 'Moving across the map', time.monotonic

        def say_it(text):                  # every report also tells HotBot Ron is still going
            self.said = self.clock()
            report(text)
        self.report = say_it
        self.frames, self.pos, self.began, self.zoomed = [], [0.0, 0.0], time.time(), True
        self.scrolled, self.told, self.doing, self.moves = False, time.time(), '', 0
        self.pinches, self.need, self.walked, self.reads = [], 0, 0, [0, 0]
        self.fast, self.mini, self.tall, self.scale = False, None, 0, 0
        self.free, self.away, self.at, self.fit, self.panel = False, False, None, '', False
        self.gain = [1.0, 1.0]       # how far the map moves for each pixel of finger, sideways and up/down
        self.seen, self.grid, self.checked, self.shrink = [], None, 0, 1
        self.reach, self.blind, self.unsure, self.log, self.zooms = .42, 0, False, [], 0

    def started(self, rgb):
        pass

    def shown(self, rgb):
        pass

    def look(self):
        again = getattr(self.t, 'again', lambda work: work())
        rgb = again(self.t.screen)
        view = small(rgb)
        if self.mini:            # buttons and the event bubble stay put while the map moves, so they must not count
            h, w = view.shape
            calm = view.mean()
            for x0, y0, x1, y1 in ((.10, .465, .24, .57), (.34, .715, .67, .76), (.76, .715, .90, .76)) + (
                    ((.10, .22, .35, .30), (.10, .61, .24, .71)) if self.panel else ()):
                view[int((y0 - .22) / .54 * h):int(np.ceil((y1 - .22) / .54 * h)), int((x0 - .1) / .8 * w):int(np.ceil((x1 - .1) / .8 * w))] = calm
        return rgb, view

    def start(self):
        if not self.t.awake_in_game():
            raise Lost('The game was not open on the tablet')
        self.report('Zooming the map out')
        self.rgb, self.view = self.look()
        self.fast = self.t.touch()
        self.home()
        if not self.overview():
            self.furthest()
        self.sleep(1)
        self.rgb, self.view = self.look()
        if not any(self.move(dx, dy) for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0))):
            raise Lost('The screen did not scroll, so the tablet was not on the map' + self.story(),
                       [('What Ron was looking at', self.rgb)])
        self.scrolled = True
        self.report(f'On the map, zoom steps {" ".join(self.pinches) or "refused"}')
        self.started(self.rgb)

    def overview(self):
        """Go to the zoom that shows every alliance's territory filled in. False if there is no mini-map."""
        tried = []
        for n in range(24):
            at = mini_box(self.rgb)
            tried.append(str(at[2]) if at else 'x')
            if at and MINI_TALL[0] <= at[2] <= MINI_TALL[1]:
                self.mini, self.tall = (at[0], at[1]), at[2]
                plain = getattr(self.t, 'plain_map', None)
                for _ in range(3):
                    if not plain or not plain(self.rgb):
                        break
                    self.sleep(1.5)
                    self.rgb, self.view = self.look()
                self.shown(self.rgb)
                self.report(f'State overview ready, box {" ".join(tried)}')
                return True
            if tried[-10:] == ['x'] * 10:       # fully out by now, and still no mini-map
                break
            if not self.t.zoom(not at or at[2] < MINI_TALL[0]):
                break
            self.zooms += 1
            self.sleep(random.uniform(.7, .9))
            self.rgb, self.view = self.look()
            self.shown(self.rgb)
        self.report(f'No state overview, box {" ".join(tried)}')
        return False

    def mini_grid(self):
        """Tie the sums to the mini-map: X grows up and to the right, Y up and to the left."""
        cx, cy, hw, hh = MINI
        p = np.array(self.seen, float)
        scale = 50.6 * (93 / self.tall) ** 1.25          # screen pixels for each mini-map pixel
        d = p - p.mean(0)
        if np.ptp(p[:, 0]) + np.ptp(p[:, 1]) > 1500:
            fit = float((d[:, :2] * d[:, 2:]).sum() / max(1e-6, (d[:, 2:] ** 2).sum()))
            if .6 * scale < fit < 1.7 * scale:
                scale = fit
        off = p[-40:, :2].mean(0) - scale * p[-40:, 2:].mean(0)
        n = MAP_SIZE + 1
        to_px = np.array([[scale * hw / n, -scale * hw / n, scale * cx + off[0]],
                          [-scale * hh / n, -scale * hh / n, scale * (cy + hh) + off[1]]])
        inv = np.linalg.inv(to_px[:, :2])
        self.grid, self.scale = (np.c_[inv, -inv @ to_px[:, 2]], to_px), scale

    def locate_mini(self, trust):
        at = mini_box(self.rgb, self.tall)
        self.reads[bool(at)] += 1
        if not at:
            return False
        if self.grid is not None:
            cx, cy, hw, hh = MINI
            a, b = (at[0] - cx) / hw, (cy - at[1]) / hh          # -1..1 across the state
            n = MAP_SIZE + 1
            real = self.grid[1] @ np.array([n * (1 + a + b) / 2, n * (1 - a + b) / 2, 1.0])
            off = float(np.abs(real - self.pos).max())
            if off > 2500:
                return False             # the mini-map switched to the state next door
            far = np.ptp(np.array(self.seen)[:, :2], axis=0).sum()
            if trust or (off > 220 and far > 4000):       # the scale is well known by then
                self.pos = [float(real[0]), float(real[1])]
                return True
        self.seen.append((*self.pos, at[0], at[1]))
        self.mini_grid()
        return True

    def snap(self, what):
        """Look again and keep the picture for whoever is watching."""
        self.rgb, self.view = self.look()
        self.shown(self.rgb)
        tile = self.t.where(self.rgb)
        self.pinches.append(f'{what}:' + (f'{tile[0]},{tile[1]}' if tile else 'x'))
        return tile

    def home(self):
        """Back to Ron's own city, so the scan is always of his state and not the one next door."""
        for _ in range(2):
            if not self.t.my_city(self.rgb):
                break
            self.sleep(3)
            if self.snap('city'):
                break

    def furthest(self):
        """The furthest zoom that still prints the coordinates. One step further the game hides every territory."""
        def step(out):
            before = self.view
            if not self.t.zoom(out):
                return None
            self.zooms += 1
            self.sleep(random.uniform(.7, .9))
            tile = self.snap('out' if out else 'in')
            return tile, overlap(before, self.view, 0, 0) > .97
        tile = self.snap('start')
        for _ in range(12):              # far out already: come in until the coordinates show
            if tile:
                break
            got = step(False)
            if got is None:              # only the plain pinch works here, so go out as far as it will
                self.zoomed = any([step(True) for _ in range(4)])
                return
            tile = got[0]
        if not tile:
            return
        digits = getattr(self.t, 'digits', None)
        if digits and digits.state:
            self.t.state = digits.state
        still = 0
        for _ in range(16):
            got = step(True)
            if got is None:
                self.zoomed = False
                return
            tile, same = got
            if not tile:
                tile = self.snap('again')        # one look can miss
            if not tile:
                break
            still = still + 1 if same else 0
            if still == 3:
                return
        for _ in range(8):
            if tile:
                return
            tile = (step(False) or (None, 0))[0]

    def nodes(self, route):
        """Photograph the land along a route of map tiles at the zoom that shows every alliance resource node."""
        self.start()
        if not self.mini:
            raise Lost('The state overview did not open' + self.story(), [('What Ron was looking at', self.rgb)])
        self.mini = None
        if self.t.resource_map(self.rgb):
            self.sleep(2)
        tried, at, far = [], None, True
        for _ in range(14):
            self.rgb, self.view = self.look()
            at = mini_box(self.rgb)
            tried.append(str(at[2]) if at else 'x')
            far = getattr(self.t, 'colour_key', lambda rgb: at and at[2] > 70)(self.rgb)
            if at and NODE_TALL[0] <= at[2] <= NODE_TALL[1] and not far:
                break
            if not self.t.zoom(bool(at) and at[2] < NODE_TALL[0]):
                break
            self.sleep(random.uniform(1.0, 1.3))
        if not at or far or not NODE_TALL[0] <= at[2] <= NODE_TALL[1]:
            raise Lost('The resource node zoom was not found, box ' + ' '.join(tried), [('What Ron was looking at', self.rgb)])
        self.mini, self.tall, self.seen, self.grid, self.panel = (at[0], at[1]), at[2], [], None, True
        self.rgb, self.view = self.look()
        self.shown(self.rgb)
        self.report('Resource nodes are showing, box ' + ' '.join(tried))
        # The scale at this zoom is known, so one look at the mini-map says exactly where he is.
        self.scale = NODE_SCALE * (62 / self.tall) ** 2
        at = mini_box(self.rgb, self.tall) or at
        self.pos, self.at = [self.scale * at[0], self.scale * at[1]], (at[0], at[1])
        cx, cy, hw, hh = MINI
        size = MAP_SIZE + 1
        to_px = self.scale * np.array([[hw / size, -hw / size, cx], [-hh / size, -hh / size, cy + hh]])
        inv = np.linalg.inv(to_px[:, :2])
        self.grid = np.c_[inv, -inv @ to_px[:, 2]], to_px
        self.reach, self.free = .5, True
        stops = []
        for line in route:
            for a, b in zip(line, line[1:] or line):
                n = max(1, int(np.ceil(max(abs(b[0] - a[0]), abs(b[1] - a[1])) / 40)))
                stops += [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(n)]
            stops.append(tuple(line[-1]))
        done = []
        for n, p in enumerate(stops):
            if any(max(abs(p[0] - q[0]), abs(p[1] - q[1])) < 18 for q in done):
                continue                       # two roads share this bit
            self.doing = f'Following the roads, stop {n + 1} of {len(stops)}'
            spot = lambda p=p: self.grid[1] @ np.array([*p, 1.0])
            self.go(lambda: spot()[0], lambda: spot()[1])
            self.keep()
            done.append(p)
        if not self.frames:
            raise Lost('No pictures were kept' + self.story(), [('What Ron was looking at', self.rgb)])
        self.report(f'Matching up {len(self.frames)} pictures')
        self.settle()
        return self.frames

    # ---- banner sweep ---------------------------------------------------------------------------

    def banners(self, cells, read):
        """Sweep every 10-tile cell that holds land at the close zoom where every banner shows its
        "[TAG]Alliance Banner" label, and hand each view to HotBot, which reads the labels.

        cells: [[row, first, last], ...] runs of 10x10 cells. read(rgb, centre, off) -> HotBot's reply.
        Nothing here needs a person: the zoom is picked with HotBot's help, the screen-to-tile sum is
        measured from the game's own coordinates, and every view checks where it really is."""
        if not self.t.awake_in_game():
            raise Lost('The game was not open on the tablet')
        self.here, self.blind = None, 0
        self.fast = self.t.touch()
        self.rgb, self.view = self.look()
        for _ in range(3):
            if not self.t.my_city(self.rgb):
                break
            self.sleep(3)
            self.rgb, self.view = self.look()
        self.report('Zooming in to where the banner names show')
        for _ in range(12):
            if not self.t.zoom(False):
                break
            self.sleep(random.uniform(.5, .8))
        self.sleep(1.5)
        here = self.where_now()
        if here is None:
            raise Lost('The map coordinates did not show at the closest zoom' + self.story(),
                       [('What Ron was looking at', self.rgb)])
        self.scrolled = True
        self.off = self.measure()
        # Find the zoom on a spot known to have banners in view, not wherever Ron's own city is.
        best, best_step = 0, 0
        for spot in BANNER_SPOTS:
            self.report(f'Going to {spot[0]}:{spot[1]}, where banners were seen')
            if self.go_to_tile(spot, 80) is None:
                self.report(f'Could not get to {spot[0]}:{spot[1]}')
                continue
            step, counts, poor = 0, {}, 0
            for step in range(10):
                got = self.where_now()
                if got is None:
                    self.report(f'Zoom step {step}: the map coordinates stopped showing')
                    break
                reply = read(self.rgb, got, self.off) or {}
                n = int(reply.get('labels', 0))
                self.report(f'Zoom step {step} at {got[0]}:{got[1]}: {n} names, {reply.get("words", "?")} words '
                            f'({reply.get("sample", "")})')
                counts[step] = n
                best = max(best, n)
                poor = poor + 1 if best and n < best / 2 else 0
                if poor >= 2:               # one bad view can be bad luck; two in a row is too far out
                    break
                if not self.t.zoom(True):
                    break
                self.sleep(1.3)
                if self.where_now() is None:
                    self.report(f'Zoom step {step + 1}: the map coordinates stopped showing')
                    step += 1
                    break
                self.off = self.measure()
                self.go_to_tile(spot, 20)
            if best:
                # the furthest-out step that still reads most names: fewer views to sweep
                best_step = max(k for k, v in counts.items() if v >= max(1, .6 * best))
                best = counts[best_step]
                for _ in range(step - best_step):
                    self.t.zoom(False)
                    self.sleep(1)
                break
            for _ in range(step):
                self.t.zoom(False)
                self.sleep(.8)
            self.off = self.measure()
        if not best:
            raise Lost('HotBot could not read any banner names at any zoom' + self.story(),
                       [('What Ron was looking at', self.rgb)])
        self.report(f'Using zoom step {best_step}: {best} names read there')
        self.off = self.measure()
        targets = sweep_targets(cells, self.off, self.rgb.shape, here=self.here)
        self.report(f'Sweeping {len(targets)} views')
        self.pairs, self.last_got, self.px_since = [], None, np.zeros(2)
        self.px_total, self.fix = np.zeros(2), None
        seen, missed, last = 0, 0, {}
        work = queue.Queue(maxsize=8)
        self.stats = lambda: (seen, last)
        self.covered, self.cells = set(), cells
        self.ask_hotbot = read

        def sender():                      # HotBot reads while Ron keeps moving
            nonlocal seen, last
            while True:
                item = work.get()
                if item is None:
                    work.put(None)          # let the other readers finish too
                    return
                args, px_then = item
                try:
                    last = read(*args) or {}
                    seen += int(last.get('labels', 0))
                    if last.get('spot'):    # HotBot read the X:Y off that view
                        self.fix = (tuple(last['spot']), px_then)
                    if last:                # the cells this view really showed, as HotBot counts them
                        self.covered |= covered_cells(last.get('spot') or args[1], args[2], args[0].shape[1::-1])
                except Exception as e:      # one lost view must not stop the sweep
                    say('view not sent:', e)
                finally:
                    work.task_done()
        helpers = [threading.Thread(target=sender, daemon=True) for _ in range(READERS)]
        for helper in helpers:
            helper.start()
        if self.t.fingers and self.recording_works(read, best):
            targets = self.recorded_passes(targets, work)   # what is left if the fast touch drops out
        for n, t in enumerate(targets):
            if time.time() - self.began > SWEEP_SECONDS:
                self.report('Out of time, stopping the sweep here')
                break
            self.doing = f'View {n + 1} of {len(targets)}: moving to {t[0]}:{t[1]}'
            self.use_fix()
            if self.go_to_tile(t) is None or self.blind >= 8:
                if not self.wait_for_map():
                    raise Lost('The map coordinates stopped showing for over 5 minutes' + self.story(),
                               [('What Ron was looking at', self.rgb)])
                self.blind = 0
            item = ((self.rgb.copy(), self.here, [list(r) for r in self.off]),
                    np.array(getattr(self, 'px_total', np.zeros(2))))
            while True:                     # never drop a view: the Pi reads slower than Ron moves
                try:
                    work.put(item, timeout=20)
                    break
                except queue.Full:
                    self.beat()
            if n % 10 == 0:
                self.report(f'View {n + 1} of {len(targets)}, {seen} names read, {last.get("total", 0)} banners so far')
        work.put(None)
        for helper in helpers:
            helper.join(timeout=600)
        return seen

    def moving_frames(self, dx):
        """Drag the camera dx screen pixels across the screen, taking screenshots while it moves.

        Returns [(screenshot, tile it shows, drags so far)] or None when the finger dropped out.
        The finger eases in and out, so how far the map has moved at each screenshot comes from
        the time it was taken. HotBot reads the X:Y off each one and corrects Ron from that."""
        h, w = self.rgb.shape[:2]
        seconds = max(.6, MOVE_SECONDS * abs(dx) / (.64 * w))
        y = h * random.uniform(.44, .52)
        x1, x2 = w / 2 + dx / 2, w / 2 - dx / 2
        done = {}

        def move():
            try:
                done['ok'] = self.t.finger([(x1, y, x2, y)], seconds, hold=.15)
            except Exception as e:          # the screenshots stop with it; the caller falls back
                say('moving drag failed:', e)
                done['ok'] = False
        finger = threading.Thread(target=move, daemon=True)
        start, m = np.array(self.here, float), np.array(self.off, float)
        px0 = np.array(getattr(self, 'px_total', np.zeros(2)), float)
        frames, t0 = [], time.monotonic()
        finger.start()
        while finger.is_alive():
            a = time.monotonic()
            rgb = self.t.screen()
            p = min(1.0, max(0.0, ((a + time.monotonic()) / 2 - t0) / seconds))
            p = p * p * (3 - 2 * p)
            at = start + m @ np.array([dx * p, 0.0])
            frames.append((rgb, (int(round(at[0])), int(round(at[1]))), px0 + (dx * p, 0.0)))
        finger.join()
        if not done.get('ok'):
            return None
        self.moves += 1
        self.px_since = getattr(self, 'px_since', np.zeros(2)) + (dx, 0.0)
        self.px_total = px0 + (dx, 0.0)
        end = start + m @ np.array([dx, 0.0])
        self.here = (int(round(end[0])), int(round(end[1])))
        self.rgb = frames[-1][0] if frames else self.rgb
        return frames

    def recording_works(self, read, still):
        """One drag with screenshots taken while the map moves: do the banner names still read?"""
        h, w = self.rgb.shape[:2]
        try:
            frames = self.moving_frames(.5 * w)
        except TabletError as e:
            say('moving test:', e)
            return False
        if not frames:
            return False
        got = [int((read(rgb, at, self.off) or {}).get('labels', 0)) for rgb, at, _ in frames[:4]]
        back = self.moving_frames(-.5 * w)          # back where the test started
        ok = back is not None and bool(got) and max(got) >= max(1, .5 * still)
        self.report(f'Screenshots while the map moves read {", ".join(map(str, got)) or "no"} names '
                    f'(a still view read {still}): ' + ('sweeping without stopping' if ok else 'stopping for each view'))
        self.rgb, self.view = self.look()
        return ok

    def recorded_passes(self, targets, work):
        """Sweep the views in long passes across the screen, taking screenshots while the map moves.

        One pass per row of views, back and forth like mowing a lawn. Only the part of each row
        with views to take is swept. Returns the views still to do if the fast touch drops out."""
        h, w = self.rgb.shape[:2]
        inv = np.linalg.inv(np.array(self.off, float))
        sy = .9 * (USABLE[3] - USABLE[1]) * h
        rows = {}
        for t in targets:
            q = inv @ np.array(t, float)
            rows.setdefault(int(round(q[1] / sy)), []).append((q[0], t))
        order = sorted(rows)
        here_row = (inv @ np.array(self.here, float))[1] / sy
        if abs(order[-1] - here_row) < abs(order[0] - here_row):
            order.reverse()
        gap = lambda a, b: max(abs(a[0] - b[0]), abs(a[1] - b[1]))
        last_sent = None

        def send(rgb, at, px):
            nonlocal last_sent
            if last_sent is not None and abs(px[0] - last_sent[0]) < SEND_EVERY * w and \
                    abs(px[1] - last_sent[1]) < .5 * h:
                return                              # this spot is already in a view on its way to HotBot
            while True:                             # never drop a view: a dropped one leaves a hole
                try:
                    work.put(((rgb.copy(), at, [list(r) for r in self.off]), np.array(px, float)), timeout=20)
                    last_sent = np.array(px, float)
                    return
                except queue.Full:
                    self.beat()

        for i, k in enumerate(order):
            row = [t for _, t in sorted(rows[k])]
            if gap(self.here, row[-1]) < gap(self.here, row[0]):
                row.reverse()
            if time.time() - self.began > SWEEP_SECONDS:
                self.report('Out of time, stopping the sweep here')
                return []
            self.doing = f'Pass {i + 1} of {len(order)}: moving to {row[0][0]}:{row[0][1]}'
            self.use_fix()
            if self.go_to_tile(row[0]) is None or self.blind >= 8:
                if not self.wait_for_map():
                    raise Lost('The map coordinates stopped showing for over 5 minutes' + self.story(),
                               [('What Ron was looking at', self.rgb)])
                self.blind = 0
            last_sent = None
            send(self.rgb, self.here, getattr(self, 'px_total', np.zeros(2)))
            span = (inv @ (np.array(row[-1], float) - np.array(self.here, float)))[0]
            togo, sign = abs(span) + .45 * w, (1.0 if span >= 0 else -1.0)
            self.doing = f'Pass {i + 1} of {len(order)}: sweeping'
            while togo > 1:
                step = min(.64 * w, togo)
                frames = self.moving_frames(sign * step)
                if frames is None:
                    self.report('The fast touch dropped out: stopping for each view from here')
                    return [t for kk in order[i:] for _, t in sorted(rows[kk])]
                for rgb, at, px in frames:
                    send(rgb, at, px)
                togo -= step
                self.beat()
                self.use_fix()
            seen, last = self.stats()
            self.report(f'Pass {i + 1} of {len(order)}, {seen} names read, {last.get("total", 0)} banners so far')
        # Passes done: go back for the cells no view showed (gaps between passes, map edges) in this same run.
        self.doing = 'Reading the last views of the passes'
        while work.unfinished_tasks:
            self.beat()
            time.sleep(2)
        left = cells_still_to_do(self.cells, self.covered)
        if not left:
            return []
        spots = sweep_targets(left, self.off, self.rgb.shape, here=self.here)
        self.report(f'Passes done. {sum(r[2] - r[1] + 1 for r in left)} cells were missed: '
                    f'going back for them ({len(spots)} views)')
        return spots

    def use_fix(self):
        """Where HotBot read the game's X:Y off an earlier view, put Ron there plus the drags since.

        The X:Y box often doesn't read on the Pi at this zoom, and without this Ron
        stopped and waited for it on every view."""
        fix, self.fix = getattr(self, 'fix', None), None
        if not fix:
            return
        spot, px_then = fix
        now = np.array(spot, float) + np.array(self.off, float) @ (self.px_total - px_then)
        self.here, self.blind = (int(round(now[0])), int(round(now[1]))), 0

    def beat(self):
        """Long moves and waits send a line every 2 minutes, so HotBot never takes the quiet for a hang."""
        if self.clock() - self.said > BEAT_SECONDS:
            self.report(self.doing or 'Moving across the map')

    def wait_for_map(self):
        """Wait up to 5 minutes for the map's X:Y to read again. HotBot is asked too: it often
        reads the X:Y off a screenshot when the Pi cannot."""
        ask = getattr(self, 'ask_hotbot', None)
        for k in range(20):
            if self.where_now() is not None:
                self.report('Map back, carrying on')
                return True
            if ask:
                try:
                    spot = (ask(self.rgb, self.here, self.off) or {}).get('spot')
                except Exception as e:
                    spot = None
                    say('HotBot could not read the X:Y:', e)
                if spot:
                    self.here, self.fix = tuple(spot), None
                    return True
            self.doing = 'Waiting for the map to come back'
            self.beat()
            self.sleep(15 if k else 3)
        return False

    def where_now(self):
        """Look, and read the X:Y the game prints for the middle of the screen."""
        for _ in range(3):
            self.rgb, self.view = self.look()
            got = self.t.where(self.rgb)
            if got is not None:
                self.here = got
                return got
            self.sleep(.8)
        return None

    def drag(self, dx, dy):
        """Move the camera by (dx, dy) screen pixels: the finger drags the map the other way."""
        h, w = self.rgb.shape[:2]
        x, y = w * random.uniform(.47, .53), h * random.uniform(.47, .53)
        self.t.swipe(x, y, x - dx, y - dy, random.randint(380, 520))
        self.moves += 1
        self.px_since = getattr(self, 'px_since', np.zeros(2)) + (dx, dy)
        self.px_total = getattr(self, 'px_total', np.zeros(2)) + (dx, dy)
        self.sleep(random.uniform(.7, .9))

    def measure(self):
        """The 2x2 sum from screen pixels (from the middle) to tiles, measured with a few drags."""
        h, w = self.rgb.shape[:2]
        rows, cols = [], []
        for fx, fy in ((.22, 0), (0, .16), (-.22, 0), (0, -.16), (.16, .12), (-.16, -.12)):
            a = self.where_now()
            if a is None:
                continue
            before = small(self.rgb)
            self.drag(w * fx, h * fy)
            b = self.where_now()
            if b is None:
                continue
            dx, dy, score = shift(before, small(self.rgb), (w * fx / 4, h * fy / 4))
            moved = (dx * 4, dy * 4) if score > .35 else (w * fx, h * fy)
            rows.append(moved)
            cols.append((b[0] - a[0], b[1] - a[1]))
        if len(rows) < 3:
            raise Lost('Ron could not measure the map at this zoom' + self.story(), [('What Ron was looking at', self.rgb)])
        m, *_ = np.linalg.lstsq(np.array(rows, float), np.array(cols, float), rcond=None)
        return m.T.tolist()                  # tiles = off @ pixels

    def tune(self, got):
        """Sharpen the pixels-to-tiles sum from real moves: each X:Y reading against the drags since the last one."""
        pairs = getattr(self, 'pairs', None)
        if pairs is None:
            return
        last, px = getattr(self, 'last_got', None), np.array(getattr(self, 'px_since', np.zeros(2)), float)
        self.last_got, self.px_since = got, np.zeros(2)
        if last is None or np.abs(px).max() < .2 * self.rgb.shape[1]:
            return
        moved = np.array(got, float) - np.array(last, float)
        guess = np.array(self.off, float) @ px
        if np.abs(moved - guess).max() > max(6.0, .35 * np.abs(guess).max()):
            return                                  # something else moved the map: not a fair sample
        pairs.append((px, moved))
        del pairs[:-40]
        if len(pairs) >= 6:
            P = np.array([q[0] for q in pairs]).T
            T = np.array([q[1] for q in pairs]).T
            try:
                self.off = (T @ P.T @ np.linalg.inv(P @ P.T)).tolist()
            except np.linalg.LinAlgError:
                pass

    def go_to_tile(self, t, tries=6):
        """Move so tile t is in the middle of the screen.

        Ron works out where he is from his own drags and reads the game's X:Y once after each drag to
        correct it. A missed reading costs nothing; HotBot also reads X:Y off every view it gets."""
        m = np.array(self.off, float)
        inv = np.linalg.inv(m)
        h, w = self.rgb.shape[:2]
        if self.here is None and self.where_now() is None:
            return None
        per = max(1.0, min(np.abs(m @ np.array([.34 * w, 0])).max(), np.abs(m @ np.array([0, .26 * h])).max()))
        tries = max(tries, int(np.abs(np.array(t, float) - np.array(self.here, float)).max() / per) + 3)
        for k in range(tries):
            self.beat()
            self.use_fix()
            gap = np.array(t, float) - np.array(self.here, float)
            if np.abs(gap).max() <= 4 and k:
                return self.here
            px = inv @ gap
            f = min(1.0, .34 * w / max(1e-6, abs(px[0])), .26 * h / max(1e-6, abs(px[1])))   # longer drags do not move the map as far
            self.drag(px[0] * f, px[1] * f)
            est = np.array(self.here, float) + m @ (px * f)
            if f < 1.0 and k % 2 == 0:      # part way on a long move: trust every other drag
                self.here = (int(round(est[0])), int(round(est[1])))
                continue
            self.rgb, self.view = self.look()
            got = self.t.where(self.rgb)
            if got is not None:
                self.tune(got)
                self.here, self.blind = got, 0
            else:
                self.here, self.blind = (int(round(est[0])), int(round(est[1]))), self.blind + 1
            if f >= 1.0 and (got is None or np.abs(np.array(t, float) - np.array(got, float)).max() <= 4):
                return self.here
        return self.here

    def story(self):
        h, w = self.rgb.shape[:2]
        return (f' (screen {w}x{h}, zoom steps {" ".join(self.pinches) or "refused"}, {self.moves} swipes, map/finger {self.gain[0]:.2f} {self.gain[1]:.2f}, '
                f'{len(self.frames)} kept, last readings '
                + (' '.join(self.log[-6:]) or 'none') + ')')

    def read(self, want, view, thorough=True):
        """How far the view really moved, or None when the reading cannot be trusted."""
        mx, my, score = shift(self.view, view, want, thorough)
        self.log.append(f'{score:.2f}')
        if score >= self.GOOD or (score >= self.FAIR and agrees(mx, my, want)):
            return mx * 4, my * 4
        return None

    def locate(self, trust=False):
        """Read the game's own coordinates and keep the sums honest with them."""
        self.checked = self.moves
        if self.mini:
            return self.locate_mini(trust)
        tile = self.t.where(self.rgb)
        self.reads[bool(tile)] += 1
        if not tile:
            return False
        if self.grid is not None:
            to_tile, to_px = self.grid
            guess = to_tile @ np.array([*self.pos, 1.0])
            off = float(np.abs(guess - tile).max())
            if off > 200 or (off > 12 and not trust):
                return False                      # a misread number, most likely
            real = to_px @ np.array([*tile, 1.0])
            if trust or np.abs(real - self.pos).max() > 200:
                self.pos = [float(real[0]), float(real[1])]
                return True
        self.seen.append((*self.pos, *tile))
        p = np.array(self.seen[:12] + self.seen[12:][-200:], float)
        good = np.ones(len(p), bool)
        if self.grid is None:
            # A misread number can slip in, so keep only the readings that agree with each other.
            votes, flat = np.zeros(len(p), bool), np.c_[p[:, :2], np.ones(len(p))]
            for trio in itertools.combinations(range(min(len(p), 14)), 3):
                m = flat[list(trio)]
                if abs(np.linalg.det(m)) < 4e4:
                    continue
                fit = np.linalg.solve(m, p[list(trio), 2:])
                agree = np.abs(flat @ fit - p[:, 2:]).max(1) < 4
                if agree.sum() > votes.sum():
                    votes = agree
            good = votes
        p = p[good]
        if len(p) >= 5 and np.ptp(p[:, 0]) > 300 and np.ptp(p[:, 1]) > 300:
            to_tile = np.linalg.lstsq(np.c_[p[:, :2], np.ones(len(p))], p[:, 2:], rcond=None)[0].T
            if abs(np.linalg.det(to_tile[:, :2])) > 1e-9:
                inv = np.linalg.inv(to_tile[:, :2])
                self.grid = to_tile, np.c_[inv, -inv @ to_tile[:, 2]]
                if not good.all():
                    self.seen = [s for s, g in zip(self.seen, good) if g]
        return True

    def place(self, near):
        """Where the mini-map says this view is. Next door the mini-map shows the other state, so allow for that."""
        if self.panel and getattr(self.t, 'abroad', lambda rgb: False)(self.rgb):
            raise Lost('Ron crossed into the state next door' + self.story(), [('What Ron was looking at', self.rgb)])
        at = mini_box(self.rgb, self.tall, near=self.at) if self.panel else mini_box(self.rgb, self.tall)
        self.reads[bool(at)] += 1
        if not at:
            return None
        off = self.grid[1][:, 2] - np.array([self.scale * MINI[0], self.scale * (MINI[1] + MINI[3])])
        here = self.scale * np.array(at[:2]) + off
        ways = [(0, 0)] + ([] if self.panel else [(a * MINI[2], b * MINI[3]) for a in (-1, 1) for b in (-1, 1)])
        best = min(ways, key=lambda v: float(np.abs(here + self.scale * np.array(v) - near).sum()))
        self.away, self.at = best != (0, 0), (at[0] + best[0], at[1] + best[1])
        here = here + self.scale * np.array(best)
        return [float(here[0]), float(here[1])]

    def glide(self, dx, dy, amount=None):
        """One step on the state overview: swipe, then read the mini-map."""
        h, w = self.rgb.shape[:2]
        x0, y0, x1, y1 = crop_box(w, h)
        for _ in range(3):
            fx, fy = (x1 - x0) * self.reach * random.uniform(.95, 1.05), (y1 - y0) * self.reach * random.uniform(.95, 1.05)
            if amount:
                fx, fy = min(fx, amount), min(fy, amount)
            px, py = min(fx / self.gain[0], .74 * w), min(fy / self.gain[1], .48 * h)
            cx, cy = w * (.5 if dx else .42) + random.uniform(-.02, .02) * w, h * (.5 if dx else .45) + random.uniform(-.02, .02) * h
            getattr(self.t, 'again', lambda work: work())(lambda: self.t.swipe(
                cx + dx * px / 2, cy + dy * py / 2, cx - dx * px / 2, cy - dy * py / 2, random.randint(750, 1050)))
            want = np.array([self.pos[0] + dx * px * self.gain[0], self.pos[1] + dy * py * self.gain[1]])
            now = None
            for wait in (random.uniform(.35, .5), .5, 1, 2):
                self.sleep(wait)
                self.rgb, self.view = self.look()
                now = self.place(want)
                if now:
                    break
            if not now:
                self.blind += 1
                if self.blind > self.BLIND:
                    raise Lost('The mini-map disappeared' + self.story(), [('What Ron was looking at', self.rgb)])
                continue
            self.blind = 0
            went = ((now[0] - self.pos[0]) * dx + (now[1] - self.pos[1]) * dy)
            self.log.append(f'{went:.0f}px')
            self.pos = now
            if self.panel and went > 60:                        # learn how far this tablet's swipes really carry
                k = 0 if dx else 1
                self.gain[k] = min(2.5, max(.35, .5 * self.gain[k] + .5 * went / (px if dx else py)))
            if went > .25 * (px * self.gain[0] if dx else py * self.gain[1]):
                return True
        return False

    def holes(self):
        """Places inside the state that no picture shows clear of the buttons."""
        c = self.corners()
        mid = c.mean(0)
        half = np.abs(c - mid).max(0)
        w, h = self.frames[0]['w'], self.frames[0]['h']
        xs, ys = np.arange(mid[0] - half[0], mid[0] + half[0], 110), np.arange(mid[1] - half[1], mid[1] + half[1], 90)
        p = np.array([(x, y) for x in xs for y in ys if abs(x - mid[0]) / half[0] + abs(y - mid[1]) / half[1] < .97])
        seen = np.zeros(len(p), bool)
        for f in self.frames:
            dx, dy = p[:, 0] - f['x'], p[:, 1] - f['y']
            seen |= (dx > -.325 * w) & (dx < .3375 * w) & (dy > -.5 * h) & (dy < .38 * h)
        return p[~seen]

    def patch_up(self):
        """Go back for anything that was missed."""
        self.doing, tried = 'Filling the gaps', []
        for _ in range(60):
            left = self.holes()
            if tried and len(left):
                left = left[[min(np.abs(q - t).max() for t in tried) > 100 for q in left]]
            if not len(left) or self.full():
                break
            q = left[np.abs(left - self.pos).sum(1).argmin()]
            # aim so the gap sits in the middle of the clear part, on the side still missing
            near = left[(np.abs(left[:, 0] - q[0]) < 300) & (np.abs(left[:, 1] - q[1]) < 420)].mean(0)
            tried.append(q)
            self.go(float(near[0]), float(near[1]))
            self.keep()
        left = self.holes()
        self.report(f'Gaps checked: {len(tried)} visits, {len(left)} spots still missing')

    def settle(self):
        """Final positions: every picture's mini-map reading and every match with its neighbours, all at once."""
        fs = self.frames
        at, pos = np.array([f['at'] for f in fs]), np.array([[f['x'], f['y']] for f in fs])
        cw, ch = fs[0]['w'], fs[0]['h']
        links = []
        for i, f in enumerate(fs):
            gap = np.abs(pos[:i] - pos[i])
            near = [j for j in np.argsort(gap.sum(1)) if gap[j][0] < .72 * cw and gap[j][1] < .85 * ch]
            same = [j for j in near if gap[j][1] < .3 * ch][:3]          # along the row, and always some across rows
            near = same + [j for j in near if gap[j][1] >= .3 * ch][:4]
            for j in near:
                want = (pos[i] - pos[j]) / 4
                mx, my, score = shift(fs[j]['view'].astype(np.float32), f['view'].astype(np.float32), tuple(want), False)
                if (score > .5 and max(abs(mx - want[0]), abs(my - want[1])) < 25) or (
                        score > .65 and max(abs(mx - want[0]), abs(my - want[1])) < 60):
                    links.append((i, j, mx * 4, my * 4, score))
            if i % 40 == 39:
                self.report(f'Matching up the pictures, {i + 1} of {len(fs)}')
        scale = self.scale
        if len(links) > 20:
            a = np.array(links)
            i, j = a[:, 0].astype(int), a[:, 1].astype(int)
            d = np.c_[a[:, 2], a[:, 3]]
            for _ in range(3):
                m = at[i] - at[j]
                long = np.abs(m).max(1) > 4
                each = (d * m).sum(1)[long] / (m ** 2).sum(1)[long]
                if len(each) > 10:
                    scale = float(np.median(each))
                prior = scale * at
                out = np.zeros_like(pos)
                for k in (0, 1):
                    r = np.zeros(len(links))
                    p = prior[:, k]
                    for _ in range(8):                      # links that disagree with the rest fade out
                        weigh = a[:, 4] / 9 / (1 + (r / 10) ** 2)
                        A = np.diag(np.full(len(fs), 1 / 2500.))
                        b = prior[:, k] / 2500.
                        np.add.at(A, (i, i), weigh); np.add.at(A, (j, j), weigh)
                        np.add.at(A, (i, j), -weigh); np.add.at(A, (j, i), -weigh)
                        np.add.at(b, i, weigh * d[:, k]); np.add.at(b, j, -weigh * d[:, k])
                        p = np.linalg.solve(A, b)
                        r = p[i] - p[j] - d[:, k]
                    out[:, k] = p
            pos = out
            self.fit = f'{len(links)} matches, typical miss {np.median(np.abs(r)):.1f} px, scale {scale:.2f}'
        else:
            pos = scale * at
            self.fit = f'only {len(links)} matches, scale {scale:.2f}'
        for f, (x, y) in zip(fs, pos):
            f['x'], f['y'] = float(x), float(y)
        self.scale = scale
        cx, cy, hw, hh = MINI
        n = MAP_SIZE + 1
        to_px = np.array([[scale * hw / n, -scale * hw / n, scale * cx], [-scale * hh / n, -scale * hh / n, scale * (cy + hh)]])
        inv = np.linalg.inv(to_px[:, :2])
        self.grid = np.c_[inv, -inv @ to_px[:, 2]], to_px

    def move(self, dx, dy, probe=False, amount=None):
        """Move the view one step. True if it moved, False at the edge of the map."""
        self.moves += 1
        if time.time() - self.told > 40:
            self.told = time.time()
            at = ''
            if self.grid is not None:
                tile = self.grid[0] @ np.array([*self.pos, 1.0])
                at = f', at X {tile[0]:.0f} Y {tile[1]:.0f}'
            left = ''
            if self.frames and self.need:
                each = (time.time() - self.walked) / len(self.frames)
                left = f' of about {self.need}, around {max(1, round(each * max(0, self.need - len(self.frames)) / 60))} min left'
            self.report(f'{self.doing or "Scrolling"}: {len(self.frames)} screenshots{left}{at}, {self.moves} swipes, '
                        f'readings {" ".join(self.log[-3:])}')
        if self.free:
            return self.glide(dx, dy, amount)
        h, w = self.rgb.shape[:2]
        x0, y0, x1, y1 = crop_box(w, h)
        for attempt in range(1 if probe else 3):
            # fx, fy: how far the map should move. The finger may need to travel further than that.
            fx, fy = (x1 - x0) * self.reach * random.uniform(.94, 1.06), (y1 - y0) * self.reach * random.uniform(.94, 1.06)
            if amount:
                fx, fy = min(fx, amount), min(fy, amount)
            px, py = min(fx / self.gain[0], .74 * w), min(fy / self.gain[1], .48 * h)
            fx, fy = px * self.gain[0], py * self.gain[1]
            # Start on open map: clear of the event icons top right and the buttons down low.
            cx = w * (.5 if dx else .42) + random.uniform(-.02, .02) * w
            cy = h * (.5 if dx else .45) + random.uniform(-.02, .02) * h
            self.t.swipe(cx + dx * px / 2, cy + dy * py / 2, cx - dx * px / 2, cy - dy * py / 2,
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
                if self.grid is not None:
                    self.rgb, self.view = rgb, view
                    self.pos = [self.pos[0] + dx * fx, self.pos[1] + dy * fy]
                    if self.locate(trust=True):      # the game says where he is, so nothing is lost
                        self.blind, self.unsure = 0, True
                        return True
                    self.pos = [self.pos[0] - dx * fx, self.pos[1] - dy * fy]
                # Keep going on the distance he pushed, in smaller steps. Neighbouring rows correct it later.
                self.reach = max(.22, self.reach * .8)
                self.pos = [self.pos[0] + dx * fx, self.pos[1] + dy * fy]
                self.rgb, self.view, self.unsure = rgb, view, True
                return True
            self.rgb, self.view, self.blind = rgb, view, 0
            self.pos = [self.pos[0] + moved[0], self.pos[1] + moved[1]]
            went = (moved[0] * dx + moved[1] * dy) / (fx if dx else fy)
            if went > .25:
                self.unsure = False
                k = 0 if dx else 1
                if went > .5:            # not cut short by the edge
                    self.gain[k] = min(1.6, max(.35, self.gain[k] * (.6 + .4 * went)))
                if self.grid is not None and self.moves - self.checked >= (1 if self.mini else 8):
                    self.locate()
                return True
        if self.unsure and not probe:
            # After a jump, "stuck" may mean a popup instead of the edge. A map still scrolls some other way.
            if not any(self.move(a, b, True) for a, b in ((-dx, -dy), (dy, dx), (-dy, -dx))):
                raise Lost('Something opened over the map' + self.story(), [('What Ron was looking at', self.rgb)])
            self.unsure = False
        return False

    def relocate(self, rgb, view):
        """Find this view among the pictures already taken."""
        for f in sorted((f for f in self.frames if f['view'] is not None),
                        key=lambda f: abs(f['x'] - self.pos[0]) + abs(f['y'] - self.pos[1]))[:12]:
            mx, my, score = shift(f['view'].astype(np.float32), view, None, False)
            if score >= self.GOOD:
                self.pos, self.rgb, self.view = [f['x'] + mx * 4, f['y'] + my * 4], rgb, view
                return True
        return False

    def keep(self):
        """Save this view and pull its position into line with neighbouring rows."""
        h, w = self.rgb.shape[:2]
        x0, y0, x1, y1 = crop_box(w, h)
        if self.free and self.away:
            return                      # the middle of this view is in the state next door
        near = [] if self.free else [f for f in self.frames[-500:-1] if f['view'] is not None and abs(f['x'] - self.pos[0]) < (x1 - x0) * .45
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
        img = Image.fromarray(np.ascontiguousarray(self.rgb[y0:y1, x0:x1]))
        if self.shrink < 1:
            img = img.resize((int(img.width * self.shrink), int(img.height * self.shrink)), Image.LANCZOS)
        img.save(path, quality=80 if self.shrink > .6 else 72)
        if len(self.frames) > 500:
            self.frames[-500]['view'] = None     # long finished; saves memory on a big map
        self.frames.append({'clear': (2 if self.panel else 1) if self.mini else 0, 'at': self.at, 'x': self.pos[0], 'y': self.pos[1], 'path': path, 'view': self.view.astype(np.uint8),
                            'w': x1 - x0, 'h': y1 - y0})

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

    def learn(self):
        """A few moves with the coordinates read each time tell Ron the scale and where the corners are."""
        self.locate()
        for dx, dy in ((1, 0), (0, 1), (1, 0), (0, 1), (-1, 0), (0, -1), (-1, 0), (0, -1)) * 2:
            if self.move(dx, dy):
                self.locate()
            if self.grid is not None:
                break
            if self.moves > 10 and not self.seen:
                break
        return self.grid is not None

    def corners(self):
        n = MAP_SIZE
        return (self.grid[1] @ np.array([[0, n, n, 0], [0, 0, n, n], [1, 1, 1, 1]], float)).T

    def go(self, x=None, y=None):
        """Travel to a place on the map. Targets may be functions, so they sharpen on the way."""
        for _ in range(1500):
            gaps = [((v() if callable(v) else v) - p) if v is not None else 0 for v, p in zip((x, y), self.pos)]
            k = 0 if abs(gaps[0]) > abs(gaps[1]) else 1
            if abs(gaps[k]) < (200 if self.panel else 90):      # a node picture covers 900 pixels, so near is fine
                return True
            step = [0, 0]
            step[k] = 1 if gaps[k] > 0 else -1
            if not self.move(*step, amount=abs(gaps[k])):
                other = 1 - k                 # against the slanted edge: slide along it
                step = [0, 0]
                step[other] = 1 if gaps[other] > 0 else -1
                if abs(gaps[other]) < 90 or not self.move(*step, amount=abs(gaps[other])):
                    return False
        return False

    def sweep(self):
        """Rows across the whole map, using the game's coordinates for the edges."""
        h, w = self.rgb.shape[:2]
        x0, y0, x1, y1 = crop_box(w, h)
        cw, ch = x1 - x0, y1 - y0

        def span(y):
            """Left and right end of the map at this height."""
            c, xs = self.corners(), []
            for a, b in zip(c, np.roll(c, -1, 0)):
                for yy in (y - ch * .4, y, y + ch * .4):
                    if min(a[1], b[1]) <= yy <= max(a[1], b[1]) and a[1] != b[1]:
                        xs.append(a[0] + (b[0] - a[0]) * (yy - a[1]) / (b[1] - a[1]))
            return (min(xs), max(xs)) if xs else None
        c = self.corners()
        area = abs(sum(c[i][0] * c[i - 1][1] - c[i - 1][0] * c[i][1] for i in range(4))) / 2
        need = int(area / (cw * self.reach * ch * .78)) + 1
        if need > MAX_FRAMES:
            raise TooClose(f'The map is zoomed in too close: it would take about {need} screenshots' + self.story(),
                           [('This is as far out as Ron got', self.rgb)])
        for size in (1, .8, .65, .5, .4):
            self.shrink = size
            if need * 190_000 * size * size < ZIP_ROOM:
                break
        self.need = need
        self.doing = 'Going to the top corner'
        self.report(f'About {need} screenshots to take in state {getattr(self.t, "state", None) or "?"}. Going to the top corner')
        top = lambda: self.corners()[:, 1].min()
        self.go(lambda: self.corners()[self.corners()[:, 1].argmin()][0], lambda: top() + ch * .3)
        self.doing, side = 'Photographing the map', -1
        self.walked = time.time()
        y = self.pos[1]
        while not self.full() and y < self.corners()[:, 1].max() - ch * .1:
            ends = span(y)
            if ends:
                left, right = ends[0] + cw * .25, ends[1] - cw * .25
                if right < left:
                    left = right = (left + right) / 2
                start, stop = (left, right) if abs(self.pos[0] - left) < abs(self.pos[0] - right) else (right, left)
                self.go(start, y)
                self.keep()
                side = 1 if stop > start else -1
                while (stop - self.pos[0]) * side > cw * .2 and not self.full():
                    if not self.move(side, 0, amount=max(120, abs(stop - self.pos[0]))):
                        break
                    if abs(self.pos[1] - y) > ch * .2:      # nudged off the row by the edge or a correction
                        self.go(None, y)
                    self.keep()
            y += ch * .78
        return self.frames

    def run(self):
        """By coordinates when they can be read, otherwise by feeling for the edges."""
        self.start()
        self.doing = 'Reading the coordinates'
        if self.mini:
            self.locate()
            for dx, dy in ((0, -1), (0, -1), (1, 0), (1, 0), (0, -1), (1, 0)):
                self.move(dx, dy)
                self.locate()
            if self.grid is None:
                raise Lost('The mini-map could not be read' + self.story(), [('What Ron was looking at', self.rgb)])
            self.reach, self.free = .55, True
            tile = self.grid[0] @ np.array([*self.pos, 1.0])
            self.report(f'At about X {tile[0]:.0f} Y {tile[1]:.0f}, scale {self.scale:.1f}')
            self.sweep()
            if not self.frames:
                raise Lost('No pictures were kept' + self.story(), [('What Ron was looking at', self.rgb)])
            self.patch_up()
            self.report(f'Matching up {len(self.frames)} pictures')
            self.settle()
            return self.frames
        if self.learn():
            tile = self.t.where(self.rgb)
            say('grid:', np.round(self.grid[0], 5).tolist(), 'gain:', self.gain)
            self.report(f'At X {tile[0]} Y {tile[1]}' if tile else 'Coordinates found')
            return self.sweep()
        last = getattr(getattr(self.t, 'digits', None), 'last', '')
        self.report(f'Coordinates not readable ({self.reads[1]} of {sum(self.reads)} read, last {last or "nothing"}), feeling for the edges')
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

BANNER_SPOTS = ((491, 488), (494, 507), (742, 421))   # APX banners in view here on 19 Dec
USABLE = (.06, .14, .94, .80)     # the part of the screen clear of the game's bars and buttons, as fractions


def covered_cells(at, off, size, cell=10):
    """10-tile cells whose middle was inside the usable part of one view (the same sum HotBot uses)."""
    w, h = size
    m = np.array(off, float)
    try:
        inv = np.linalg.inv(m)
    except np.linalg.LinAlgError:
        return set()
    x0, y0, x1, y1 = USABLE
    corners = [m @ np.array([x * w - w / 2, y * h - h / 2]) + np.array(at, float) for x in (x0, x1) for y in (y0, y1)]
    lo, hi = np.min(corners, 0), np.max(corners, 0)
    out = set()
    for cy in range(max(0, int(lo[1] // cell)), min(119, int(hi[1] // cell)) + 1):
        for cx in range(max(0, int(lo[0] // cell)), min(119, int(hi[0] // cell)) + 1):
            px = inv @ (np.array([(cx + .5) * cell, (cy + .5) * cell]) - np.array(at, float)) + np.array([w / 2, h / 2])
            if x0 * w <= px[0] <= x1 * w and y0 * h <= px[1] <= y1 * h:
                out.add(f'{cx},{cy}')
    return out


def cells_still_to_do(runs, done):
    """Land cell runs [[row, first, last]] without the cells in done ('x,y' strings)."""
    out = []
    for row, a, b in runs:
        start = None
        for c in range(a, b + 2):
            keep = c <= b and f'{c},{row}' not in done
            if keep and start is None:
                start = c
            elif not keep and start is not None:
                out.append([row, start, c - 1])
                start = None
    return out


def sweep_targets(cells, off, shape, cell=10, here=None):
    """Tiles to centre on so the views, laid edge to edge the way the screen sits, cover every cell with land.

    The screen is turned 45 degrees to the tile grid, so the views are laid out along the screen's own
    axes. Rows go back and forth; with here, the sweep starts at the end nearest Ron."""
    h, w = shape[:2]
    m = np.array(off, float)
    inv = np.linalg.inv(m)
    x0, y0, x1, y1 = USABLE
    sw, sh = (x1 - x0) * w, (y1 - y0) * h                       # usable part of the screen, pixels
    mid = m @ np.array([(x0 + x1) / 2 * w - w / 2, (y0 + y1) / 2 * h - h / 2])
    a, b = m @ np.array([.9 * sw, 0.0]), m @ np.array([0.0, .9 * sh])   # one view across, one view down
    cen = np.array([((c + .5) * cell, (row + .5) * cell) for row, lo, hi in cells for c in range(lo, hi + 1)], float)
    if not len(cen):
        return []
    # Lattice index range that covers the land.
    ab = np.linalg.inv(np.column_stack([a, b]))
    ij = (ab @ (cen - mid).T).T
    i0, j0 = np.floor(ij.min(0)) - 1
    i1, j1 = np.ceil(ij.max(0)) + 1
    out = []
    for jj in range(int(j0), int(j1) + 1):
        row = []
        for ii in range(int(i0), int(i1) + 1):
            p = ii * a + jj * b                       # middle of the usable part, in tiles
            px = (inv @ (cen - p).T).T                # land cells seen from there, in pixels
            if ((np.abs(px[:, 0]) <= sw / 2 + 20) & (np.abs(px[:, 1]) <= sh / 2 + 20)).any():
                t = np.clip(p - mid, 8, MAP_SIZE - 9)      # a spot off the edge can never be centred
                row.append((int(round(t[0])), int(round(t[1]))))
        if (jj - int(j0)) % 2:
            row.reverse()
        out += row
    seen, uniq = set(), []
    for q in out:                                  # spots clipped to the map edge land on top of each other
        k = (q[0] // 4, q[1] // 4)
        if k not in seen:
            seen.add(k)
            uniq.append(q)
    out = uniq
    if here is not None and len(out) > 1:
        out = nearest_first(out, off, shape, here)
    return out


def nearest_first(spots, off, shape, here):
    """Visit the views in drag order: always the one fewest drags away next.

    On a rerun only the cells missed last time are left, scattered all over the map.
    Walking them row by row sent Ron hundreds of tiles between views; this goes to
    the nearest one each time."""
    h, w = shape[:2]
    inv = np.linalg.inv(np.array(off, float))       # tiles to screen pixels
    q = (inv @ np.array(spots, float).T).T / np.array([.34 * w, .26 * h])   # in drags
    now = inv @ np.array(here, float) / np.array([.34 * w, .26 * h])
    left = np.ones(len(spots), bool)
    order = []
    for _ in range(len(spots)):
        cost = np.abs(q - now).max(axis=1)
        cost[~left] = np.inf
        k = int(cost.argmin())
        order.append(spots[k])
        left[k] = False
        now = q[k]
    return order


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
    for f in frames:                    # then only the parts no button or event bubble can sit on
        if not f.get('clear') or f['x'] + f['w'] <= x0 or f['x'] >= x1 or f['y'] + f['h'] <= y0 or f['y'] >= y1:
            continue
        with Image.open(f['path']) as im:
            im = im.resize((max(1, round(f['w'] * scale)), max(1, round(f['h'] * scale))))
            a, b = round(im.width * .175), round(im.width * .8375)
            lid = round(im.height * .14) if f['clear'] == 2 else 0         # the Resources panel is taller
            out.paste(im.crop((a, lid, b, round(im.height * .9))),
                      (round((f['x'] - x0) * scale) + a, round((f['y'] - y0) * scale) + lid))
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



# Banner names are read here on the Pi; HotBot only gets the names.
LABEL_KINDS = ('Banner', 'Farm', 'Sawmill', 'Coal', 'Iron', 'Hq', 'Trap')


def parse_labels(words):
    """[(tag, kind, x, y)] from tesseract words: dicts with text, left, top, width, height.

    A name reads "[TAG]Alliance Banner". Tesseract often loses a bracket or splits the tag off, so
    "Alliance" is found first and the tag is the letters just before it."""
    import difflib
    out = []
    for w in words:
        m = re.search(r'A[lI1|i]{1,2}[il1|]a?n[ce]{1,2}', w['text'])
        if not m:
            continue
        h = max(8, w['height'])
        line = lambda v: abs(v['top'] - w['top']) < .7 * h
        tag = re.sub(r'[^A-Za-z0-9]', '', w['text'][:m.start()].replace('J', ']').split(']')[0] if ']' in w['text'][:m.start()].replace('J', ']') else w['text'][:m.start()])[-4:]
        left = w['left']
        if len(tag) < 2:
            before = [v for v in words if line(v) and 0 <= w['left'] - (v['left'] + v['width']) < 1.5 * h]
            if not before:
                continue
            v = max(before, key=lambda v: v['left'])
            tag, left = re.sub(r'[^A-Za-z0-9]', '', v['text'])[-4:], v['left']
        if len(tag) < 2:
            continue
        kind, right = re.sub(r'[^A-Za-z]', '', w['text'][m.end():]), w['left'] + w['width']
        if not kind:
            after = sorted((v for v in words if line(v) and 0 <= v['left'] - right < 2.5 * h), key=lambda v: v['left'])
            if not after:
                continue
            kind, right = re.sub(r'[^A-Za-z]', '', after[0]['text']), after[0]['left'] + after[0]['width']
        best = difflib.get_close_matches(kind.capitalize()[:8], LABEL_KINDS, 1, .5)
        if not best:
            continue
        out.append((tag, best[0], (left + right) / 2, w['top'] + h / 2))
    return out


def tesseract_words(pic, k):
    """Words tesseract finds on one picture, as dicts with text, left, top, width, height (in screen pixels)."""
    with tempfile.NamedTemporaryFile(suffix='.png') as f:
        pic.save(f.name)
        out = subprocess.run(['tesseract', f.name, 'stdout', '--psm', '11', 'tsv'], capture_output=True,
                             timeout=120, env={**os.environ, 'OMP_THREAD_LIMIT': '1'}).stdout.decode('utf-8', 'replace')
    words = []
    for row in out.splitlines()[1:]:
        c = row.split('\t')
        if len(c) >= 12 and c[11].strip():
            words.append({'text': c[11], 'left': int(c[6]) / k, 'top': int(c[7]) / k,
                          'width': int(c[8]) / k, 'height': int(c[9]) / k})
    return words


def read_view(rgb):
    """The banner names on one close-up view, read here on the Pi, three ways (as HotBot read them before).

    Returns [(tag, kind, x, y)], the picture size, the longer words seen, and the X:Y from the bottom bar."""
    img = Image.fromarray(np.ascontiguousarray(rgb)).convert('RGB')
    a = np.asarray(img)
    gray = img.convert('L')
    passes = ((gray.resize((int(img.width * 1.5), int(img.height * 1.5))), 1.5),     # reads most names
              (Image.fromarray((255 - a[:, :, 0]).astype(np.uint8)), 1.0),          # yellow and white names
              (Image.fromarray(np.where(a.max(2) >= 212, 0, 255).astype(np.uint8)), 1.0))
    found, seen, spot = [], [], None
    for pic, k in passes:
        words = tesseract_words(pic, k)
        seen += [v['text'] for v in words if len(v['text']) > 3 and v['text'] not in seen]
        if spot is None:
            low = ' '.join(v['text'] for v in sorted(words, key=lambda v: (round(v['top'] / 20), v['left']))
                           if v['top'] > .7 * img.height)
            hit = re.search(r'X\s*[:;.]?\s*(\d{1,4})\D{0,4}Y\s*[:;.]?\s*(\d{1,4})', low)
            if hit and int(hit.group(1)) < 1200 and int(hit.group(2)) < 1200:
                spot = (int(hit.group(1)), int(hit.group(2)))
        for f in parse_labels(words):
            if not any(g[1] == f[1] and abs(g[2] - f[2]) < 60 and abs(g[3] - f[3]) < 25 for g in found):
                found.append(f)
    return found, img.size, seen, spot


class HotBot:
    def __init__(self):
        self.key, self.latest = None, ''
        self.rescue_on = False      # rescue mode, decided in HotBot; OFF until it says otherwise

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
                self.rescue_on = reply.get('rescue') is True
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

    def rescue(self, stage, detail):
        """Tell HotBot what the rescue watchdog did; HotBot posts it in Ron's channel."""
        if not self.key:
            self.job()
        return self.call('/ron/rescue', json.dumps({'stage': stage, 'detail': detail}).encode(), timeout=30)

    def rescue_picture(self, data):
        if not self.key:
            self.job()
        return self.call('/ron/rescue/image', data, 'image/jpeg', timeout=60)

    def live(self, ident, rgb, n=0):
        """What the tablet shows right now. HotBot keeps only the newest; missing one does not matter."""
        try:
            self.call('/ron/map/image?' + urllib.parse.urlencode({'id': ident, 'name': f'live-{n % 100:02d}.jpg' if n else 'live.jpg'}),
                      jpeg(Image.fromarray(rgb)), 'image/jpeg', timeout=20)
        except (OSError, ValueError) as e:
            say('live view not delivered:', e)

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

    def read(self, ident, rgb, at, off):
        """Read the banner names on one close-up view here on the Pi and send HotBot just the names."""
        q = urllib.parse.urlencode({'id': ident, 'x': at[0], 'y': at[1], 'off': json.dumps(off)})
        try:
            found, size, seen, spot = read_view(rgb)     # read on the Pi: no pictures go to HotBot
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            say('view not read on the Pi:', e)
            return {}
        body = json.dumps({'found': [list(f) for f in found], 'size': list(size), 'seen': seen[:40],
                           'spot': list(spot) if spot else None}).encode()
        for wait in (3, 10, None):
            try:
                return self.call('/ron/map/read?' + q, body, 'application/json', timeout=60)
            except (OSError, ValueError) as e:
                say('view not read:', e)
                if wait is None:
                    return {}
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


def tiles(frames):
    """The joined map at half size, cut into screen-sized pieces, with the tile each one starts at."""
    x0, y0 = min(f['x'] for f in frames), min(f['y'] for f in frames)
    x1, y1 = max(f['x'] + f['w'] for f in frames), max(f['y'] + f['h'] for f in frames)
    for r in range(int(np.ceil((y1 - y0) / 1900))):
        for c in range(int(np.ceil((x1 - x0) / 3600))):
            box = (x0 + c * 3600, y0 + r * 1900, x0 + (c + 1) * 3600, y0 + (r + 1) * 1900)
            if any(f['x'] + f['w'] > box[0] and f['x'] < box[2] and f['y'] + f['h'] > box[1] and f['y'] < box[3] for f in frames):
                yield r, c, mosaic(frames, box, .5)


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


def do_job(hot, ident, tablet=None, sleep=time.sleep, route=None, cells=None):
    folder = Path(os.environ.get('STATE_DIRECTORY', str(STATE))) / 'frames'
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    bundle, seen, frames = folder.parent / 'ron-map.zip', [], []
    scan, shown, looks = None, 0.0, itertools.count(1)
    bundle.unlink(missing_ok=True)

    def report(text):
        ALIVE[0] = time.monotonic()
        say(text)
        if hot.status(ident, 'running', text).get('stop'):
            raise Stopped
        nonlocal shown
        if getattr(scan, 'rgb', None) is not None and time.monotonic() - shown > 25:
            shown = time.monotonic()
            hot.live(ident, scan.rgb)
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
            scan.shown = lambda rgb: hot.live(ident, rgb, next(looks))
            try:
                if cells:
                    read = lambda rgb, at, off: hot.read(ident, rgb, at, off)
                    frames = scan.banners(cells, read)
                    break
                frames = scan.nodes(route) if route else scan.run()
                break
            except Lost as e:
                if go == 2 or not scan.scrolled or isinstance(e, TooClose):
                    raise
                # Still in the game, so start over on the spot instead of waiting for Ron's monitor.
                say('starting over:', e)
                seen += e.shots
                for old in folder.glob('*.jpg'):
                    old.unlink()
                report(f'Starting over: {e}')
        if cells:
            end = 'completed', f'Banner sweep done, {frames} names read.'
        else:
            took = int(time.time() - scan.began)
            if scan.mini:
                x0, y0 = min(f['x'] for f in frames), min(f['y'] for f in frames)
                h, w = scan.rgb.shape[:2]
                left, top = crop_box(w, h)[:2]       # a frame starts at the crop's corner, the tile is mid-screen
                fit = scan.grid[1] - np.array([[0, 0, x0 - w / 2 + left], [0, 0, y0 - h / 2 + top]])
                report(f'Map joined: {scan.fit}, mini-map read {scan.reads[1]} of {sum(scan.reads)} times')
                where = []
                for n, (r, c, img) in enumerate(tiles(frames)):
                    if n < 60:
                        hot.live(ident, np.asarray(img), 40 + n)
                        where.append(f'{40 + n}=r{r}c{c}')
                report('Joined map: ' + ' '.join(where))
                report('Tile to pixel ' + ' '.join(f'{v:.4f}' for v in fit.ravel()))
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
    return end[0]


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


# ---- rescue watchdog: get Ron's tablet home from anything ------------------------------

WORLD_BUTTON = ((.835, .89), (.945, .965))   # share of screen width / height: the World button, bottom right


CANCEL_BUTTON = ((.22, .40), (.607, .628))   # the orange Cancel of the "Quit game?" box


def share(rgb, box, test):
    h, w = rgb.shape[:2]
    (x0, x1), (y0, y1) = box
    part = rgb[int(h * y0):max(int(h * y1), int(h * y0) + 1), int(w * x0):max(int(w * x1), int(w * x0) + 1)].astype(int)
    r, g, b = part[..., 0], part[..., 1], part[..., 2]
    return float(test(r, g, b).mean())


def quit_box(rgb):
    """The "Quit game?" box: an orange Cancel button left of a blue Confirm button."""
    orange = share(rgb, ((.18, .44), (.60, .635)), lambda r, g, b: (r > 200) & (g > 70) & (g < 150) & (b < 80))
    blue = share(rgb, ((.55, .80), (.60, .635)), lambda r, g, b: (b > 190) & (r < 150))
    return orange > .4 and blue > .4


def tap_in(tablet, rgb, box):
    h, w = rgb.shape[:2]
    x = int(w * random.uniform(*box[0]))
    y = int(h * random.uniform(*box[1]))
    tablet.ask(f'input tap {x} {y}')


CHAT_BACK = ((.05, .13), (.018, .038))       # the arrow at the top left of the chat screen


def chat_screen(rgb):
    """The chat screen: dark navy title bar, light text box and grey Send button at the bottom."""
    navy = share(rgb, ((.3, .6), (.01, .05)), lambda r, g, b: (r < 40) & (b > 70) & (b < 140) & (g < 90))
    box = share(rgb, ((.1, .5), (.945, .97)), lambda r, g, b: (b > 215) & (r > 160))
    send = share(rgb, ((.72, .86), (.945, .97)),
                 lambda r, g, b: (abs(r - b) < 30) & (r > 95) & (r < 170))
    return navy > .5 and box > .4 and send > .4


def city_screen(rgb):
    """The city: blue bottom bar with the yellow World map icon at the right."""
    icon = share(rgb, ((.80, .93), (.88, .94)), lambda r, g, b: (r > 200) & (g > 160) & (b < 110))
    bar = share(rgb, ((.05, .95), (.925, .99)), lambda r, g, b: (b > 170) & (r < 150) & (g > 120))
    return icon > .01 and bar > .1 and not dimmed(rgb)


def dimmed(rgb):
    """A popup or the Quit game? box darkens the whole game behind it (about 60 against about 160)."""
    top = rgb[: rgb.shape[0] * 35 // 100]
    return float(top.mean()) < 100


class Rescue:
    """Looks at the tablet now and then between scans and gets the game back to the World Map.

    Never touches the game while it shows the map. Steps get firmer the longer it stays away:
    wake / open the game at once, Back after a while, Back again, then close and reopen the game.
    Reopening happens at most once every two hours. Every firm step is reported to HotBot.
    """
    ACT_AT, RESTART_AT = 2, 7
    RESTART_GAP = 2 * 60 * 60

    def __init__(self, hot, make_tablet=None, clock=time.time):
        self.hot, self.make_tablet, self.clock = hot, make_tablet or Tablet, clock
        self.away, self.next_look, self.restarted, self.told = 0, clock() + random.uniform(60, 180), float('-inf'), ''
        self.lost = 0

    def due(self):
        return self.clock() >= self.next_look

    def tell(self, stage, detail):
        say('rescue:', stage, '-', detail)
        if stage == self.told and stage != 'home':
            return
        self.told = stage
        try:
            self.hot.rescue(stage, detail)
        except (OSError, ValueError) as e:
            say('rescue report not delivered:', e)

    def look(self):
        """One look and at most one action. Returns what it did, and logs it to HotBot."""
        done = self._look()
        try:
            self.hot.rescue('look', f'{done}; away {self.away}; lost scans {self.lost}')
        except (OSError, ValueError) as e:
            say('rescue log not delivered:', e)
        return done

    def frozen(self):
        """Two lost scans in a row: the map would not move at all. Reopen the game if allowed."""
        self.lost += 1
        if self.lost < 2 or self.clock() - self.restarted <= self.RESTART_GAP:
            return False
        tablet = self.make_tablet()
        try:
            tablet.connect()
            tablet.ask('am force-stop ' + GAME + '; sleep ' + str(round(random.uniform(2, 4), 1))
                       + '; monkey -p ' + GAME + ' -c android.intent.category.LAUNCHER 1')
        except TabletError as e:
            say('rescue reopen:', e)
            return False
        finally:
            tablet.close()
        self.restarted, self.lost, self.away = self.clock(), 0, 0
        self.tell('restarted', 'The map would not move for two scans in a row, so Ron closed and reopened the game.')
        return True

    def picture(self, rgb):
        try:
            self.hot.rescue_picture(jpeg(Image.fromarray(np.ascontiguousarray(rgb))))
        except Exception as e:      # a picture is a nice-to-have, never a reason to stop
            say('rescue picture not delivered:', e)

    def steps(self, tablet, rgb, most=3):
        """Up to three steps in one look: close a box, tap World, check the map again."""
        done = []
        for _ in range(most):
            time.sleep(random.uniform(.5, 1.6))
            if quit_box(rgb):
                tap_in(tablet, rgb, CANCEL_BUTTON)
                done.append('cancel')
            elif chat_screen(rgb):
                tap_in(tablet, rgb, CHAT_BACK)
                done.append('chat')
            elif city_screen(rgb):
                tap_in(tablet, rgb, WORLD_BUTTON)
                done.append('world')
            else:
                tablet.ask('input keyevent 4')
                done.append('back')
            time.sleep(random.uniform(2.2, 3.8))
            rgb = tablet.screen()
            if tablet.digits.coordinates(rgb) is not None or tablet.abroad(rgb):
                self.away, self.told = 0, ''
                self.tell('home', 'Ron got the tablet back to the World Map (' + ', then '.join(done) + ').')
                return 'home'
        words = {'cancel': 'tapped Cancel on the Quit game? box', 'back': 'pressed Back',
                 'chat': 'closed the chat screen',
                 'world': 'tapped the World button'}
        self.tell(done[-1], 'The tablet was not on the World Map, so Ron ' + ', then '.join(words[d] for d in done) + '.')
        return done[-1]

    def _look(self):
        self.next_look = self.clock() + random.uniform(180, 360)
        tablet = self.make_tablet()
        try:
            tablet.connect()
            asleep = re.search(r'Asleep|Dozing|state=OFF',
                               tablet.ask('dumpsys power | grep -E "mWakefulness=|Display Power: state="'))
            if asleep:
                tablet.ask('input keyevent 224; sleep 1; wm dismiss-keyguard')
                self.away += 1
                return 'woke'
            front = tablet.ask('dumpsys activity activities | grep -E "ResumedActivity"; '
                               'dumpsys window | grep -E "mCurrentFocus|mFocusedApp"')
            seen = re.findall(r'[ {]([a-z][\w]*(?:\.[\w]+)+)/', front)
            if seen and GAME not in seen:
                tablet.ask('wm dismiss-keyguard; monkey -p ' + GAME + ' -c android.intent.category.LAUNCHER 1')
                self.away += 1
                self.tell('opened', 'The game was not on the tablet screen (' + ', '.join(dict.fromkeys(seen))[:80]
                          + '), so Ron opened it.')
                return 'opened'
            rgb = tablet.screen()
            if tablet.digits.coordinates(rgb) is not None or tablet.abroad(rgb):
                if self.away >= self.ACT_AT:
                    self.tell('home', 'The tablet is back on the World Map.')
                self.away, self.told = 0, ''
                return 'home'
            self.away += 1
            if self.away == self.ACT_AT or (self.away >= self.RESTART_AT and self.told != 'stuck'):
                self.picture(rgb)
            if self.ACT_AT <= self.away < self.RESTART_AT:
                return self.steps(tablet, rgb)
            if self.away >= self.RESTART_AT and self.clock() - self.restarted > self.RESTART_GAP:
                self.restarted = self.clock()
                tablet.ask('am force-stop ' + GAME + '; sleep ' + str(round(random.uniform(2, 4), 1))
                           + '; monkey -p ' + GAME + ' -c android.intent.category.LAUNCHER 1')
                self.away = 0
                self.tell('restarted', 'Ron could not get back to the World Map, so it closed and reopened the game.')
                return 'restarted'
            if self.away >= self.RESTART_AT:
                self.tell('stuck', 'Ron still cannot get the tablet to the World Map, even after reopening the game.')
                return 'stuck'
            return 'waiting'
        except TabletError as e:
            say('rescue look:', e)
            return 'no tablet'
        finally:
            tablet.close()


ALIVE = [time.monotonic()]      # last time a scan reported; 0 when no scan is running
STUCK_SECONDS = 15 * 60


def watchdog():
    """A scan that stops reporting is stuck somewhere: leave, and systemd starts a fresh scanner."""
    while True:
        time.sleep(60)
        if ALIVE[0] and time.monotonic() - ALIVE[0] > STUCK_SECONDS:
            say('scan stuck for 15 minutes, restarting the scanner')
            os._exit(3)


def main():
    hot, checked, fault = HotBot(), 0.0, ''
    ALIVE[0] = 0
    threading.Thread(target=watchdog, daemon=True).start()
    rescue = Rescue(hot)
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
                ALIVE[0] = time.monotonic()
                try:
                    ended = do_job(hot, job['id'], route=job.get('route'), cells=job.get('cells'))
                finally:
                    ALIVE[0] = 0
                checked = 0.0   # a fix may be waiting on GitHub
                if ended == 'lost' and hot.rescue_on:
                    try:
                        rescue.frozen()
                    except Exception as e:      # the watchdog must never take the scanner down
                        say('rescue failed:', repr(e))
                else:
                    rescue.lost = 0
                rescue.away += 1                # a scan that ended is usually a scan that got lost
                rescue.next_look = time.time() + random.uniform(5, 20)
            elif hot.rescue_on and rescue.due():
                try:
                    rescue.look()
                except Exception as e:      # the watchdog must never take the scanner down
                    say('rescue failed:', repr(e))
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
