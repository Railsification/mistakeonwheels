# tools/ron_burgundy/pi_agent.py
from __future__ import annotations

__version__ = "2.11.0"

import argparse
import hashlib
import json
import logging
import random
import re
import shlex
import sqlite3
import subprocess
import tempfile
import threading
import uuid
import time
from datetime import datetime, timezone, timedelta
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from PIL import Image, ImageChops, ImageEnhance, ImageOps, ImageStat

LOG = logging.getLogger("ron-burgundy")
BASE_DIR = Path(__file__).resolve().parent
CHAT_PATTERN = re.compile(r"^\s*(?:\[[A-Za-z0-9]{2,6}\])?[^:]{2,40}:\s*.{2,}$")
BAD_UI_LINE = re.compile(r"^(Exploration|Heroes|Backpack|Shop|Alliance|City|UTC|VIP|Events|Mail)$", re.I)
EVENT_IDS = frozenset(("chat", "calendar", "mail"))
DATE_TIME_RE = re.compile(r"\b20\d\d[-/]\d\d[-/]\d\d\s+\d\d:\d\d\b")
CLOCK_RE = re.compile(r"(?:UTC\s*Time|UTC)\s*20\d\d[-/]\d\d[-/]\d\d\s+\d\d:\d\d(?::\d\d)?", re.I)
BOILERPLATE_RE = re.compile(r"^(Read & Claim All|Delete All Read Mail|Starred|Reports|Wars|System|Alliance|Mail|Events)$", re.I)


def fingerprint(kind: str, text: str, day: str) -> str:
    normalized = re.sub(r"\s+", " ", text).strip().casefold()
    # Live clock values change each screenshot; don't repost a static calendar every minute.
    normalized = CLOCK_RE.sub("UTC Time", normalized)
    digest = hashlib.sha256(f"{kind}|{day}|{normalized}".encode("utf-8")).hexdigest()
    return kind[:3] + "_" + digest[:32]


def extract_chat_lines(text: str) -> list[str]:
    """Capture readable chat lines without assuming WoS uses name: message format.

    OCR often places the player name and chat bubble on separate lines. We
    preserve readable lines for later parsing, instead of discarding every
    message without a colon. UI labels and short artefacts are excluded.
    """
    lines: list[str] = []
    excluded = {"chat", "world", "personal", "alliance notice", "send",
                "tap to enter", "regular notice", "starred notice", "today"}
    for raw in text.splitlines():
        line = re.sub(r"\s+", " ", raw.strip())
        key = line.casefold().strip("[] ")
        if len(line) < 9 or len(line) > 350 or key in excluded or BAD_UI_LINE.fullmatch(line):
            continue
        if line not in lines:
            lines.append(line)
    return lines


CHAT_NAME_RE = re.compile(r"^\W{0,6}(?:V\s*I\s*P\s*\d{1,2}\s*)?\[\s*([A-Za-z0-9]{3})\s*[\]|JIl1)]\s*(\S.{0,40})$")
CHAT_TIME_RE = re.compile(r"^\d{1,2}[:.]\d{2}$")


def split_chat_messages(text: str) -> list[tuple[str, list[str]]]:
    """Group chat OCR into (speaker, lines), so a name is posted with what that player said.

    In WoS the "[TAG]Name" line sits above the chat bubble, and the avatar and badges
    read as short scraps ("fa", "=", "Wa"). A name with no readable words after it
    gives nothing. Lines above the first name (alliance notices such as "... left your
    Alliance", or a message whose name has scrolled off) come back one by one with an
    empty speaker, exactly as extract_chat_lines() reads them.
    """
    groups: list[tuple[str, list[str]]] = []
    excluded = {"chat", "world", "personal", "alliance notice", "send",
                "tap to enter", "regular notice", "starred notice", "today"}
    speaker = ""
    for raw in text.splitlines():
        line = re.sub(r"\s+", " ", raw.strip())
        if not line:
            continue
        name = CHAT_NAME_RE.match(line)
        if name:
            speaker = f"[{name.group(1)}]{name.group(2).strip()}"
            groups.append((speaker, []))
            continue
        key = line.casefold().strip("[] ")
        if len(line) > 350 or key in excluded or BAD_UI_LINE.fullmatch(line) or CHAT_TIME_RE.fullmatch(line):
            continue
        if not speaker:
            if len(line) >= 9 and all(line not in g[1] for g in groups):
                groups.append(("", [line]))
            continue
        if line.startswith("!") or sum(ch.isalpha() for ch in line) >= 5:
            if line not in groups[-1][1]:
                groups[-1][1].append(line)
    return [g for g in groups if g[1]]


def summarize_mail(category: str, body: str, limit: int = 1000) -> str:
    """Conservative extractive summary: no invented information from OCR."""
    lines = []
    for raw in body.splitlines():
        line = re.sub(r"\s+", " ", raw).strip()
        if not line or BOILERPLATE_RE.fullmatch(line):
            continue
        if line not in lines:
            lines.append(line)
    if not lines:
        return ""
    # Retain the visible subject/date and useful body lines; no guessed dates/times.
    selected = lines[:14]
    result = f"[{category.title()} mail, OCR — review]\n" + "\n".join(selected)
    return result[:limit]



def mail_preview_fingerprint(image: Image.Image, position: list[int], category: str) -> str | None:
    """Stable identity for one visible inbox row, before opening any mail.

    Use subject/preview/date OCR, not the badge or a screenshot pixel hash:
    unread indicators and small UI animations change after opening a letter,
    while its visible subject and date remain stable. Refuse uncertain rows.
    """
    if not image or not isinstance(position, (list, tuple)) or len(position) != 2:
        return None
    x, y = position
    if not isinstance(x, int) or not isinstance(y, int):
        return None
    w, h = image.size
    if not (0 <= x < w and round(h * .12) <= y <= round(h * .90)):
        return None
    # Real WoS mail rows have their subject and date to the right of the icon.
    # The saved tap must be near the row centre (not the Read & Claim All bar).
    top = max(0, y - round(h * .044))
    bottom = min(h, y + round(h * .044))
    left = round(w * .235)
    right = round(w * .90)
    if bottom - top < 35 or right - left < 100:
        return None
    try:
        preview = ocr_image(image, [left, top, right-left, bottom-top], 6, scale=1.0)
    except (ValueError, OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        LOG.warning('Cannot recognise mail preview for %s without tapping', category)
        return None
    canonical = re.sub(r'[^a-z0-9]+', ' ', preview.casefold()).strip()
    # A lone timestamp, generic heading or unread icon is not an identity.
    if len(canonical) < 14 or len(re.findall(r'[a-z]{3,}', canonical)) < 2:
        return None
    return fingerprint('mail_' + category, canonical, 'persistent')


def validate_position(position: object, name: str) -> None:
    if (not isinstance(position, list) or len(position) != 2 or
            any(type(v) is not int or v < 0 for v in position)):
        raise ValueError(f"{name} must be [nonnegative_x,nonnegative_y]")


def validate_steps(steps: object, name: str) -> None:
    if not isinstance(steps, list):
        raise ValueError(f"{name} must be a list")
    for i, step in enumerate(steps):
        if not isinstance(step, dict):
            raise ValueError(f"{name}[{i}] must be an object")
        kinds = sum(("tap" in step, "target" in step, step.get("back") is True, "swipe" in step, "event_tab" in step))
        if kinds != 1:
            raise ValueError(f"{name}[{i}] must specify exactly one action")
        if "event_tab" in step and step["event_tab"] not in ("calendar", "foundry", "canyon"):
            raise ValueError("event_tab must be calendar, foundry or canyon")
        if "target" in step:
            from calibration import BUTTONS
            if step["target"] not in BUTTONS:
                raise ValueError(f"{name}[{i}].target unknown")
        if "tap" in step:
            validate_position(step["tap"], f"{name}[{i}].tap")
        if "swipe" in step:
            swipe = step["swipe"]
            if not isinstance(swipe, list) or len(swipe) != 4 or any(type(v) is not int or v < 0 for v in swipe):
                raise ValueError(f"{name}[{i}].swipe must be [x1,y1,x2,y2]")
        wait = step.get("wait", 1.3)
        if not isinstance(wait, (int, float)) or not 0 <= wait <= 30:
            raise ValueError(f"{name}[{i}].wait must be 0..30 seconds")


def validate_config(conf: dict) -> None:
    if not isinstance(conf, dict):
        raise ValueError("Configuration must be a JSON object")
    for name in ("poll_seconds", "mail_minute_utc", "calendar_minute_utc"):
        if type(conf.get(name)) is not int:
            raise ValueError(f"{name} must be an integer")
    if not 2 <= conf["poll_seconds"] <= 120:
        raise ValueError("poll_seconds must be 2..120")
    if not 0 <= conf["mail_minute_utc"] <= 59:
        raise ValueError("mail_minute_utc must be 0..59")
    if not 0 <= conf["calendar_minute_utc"] <= 59:
        raise ValueError("calendar_minute_utc must be 0..59")
    for name in ("chat", "calendar", "mail"):
        profile = conf.get("screens", {}).get(name)
        if not isinstance(profile, dict):
            raise ValueError(f"screens.{name} is required")
        crop = profile.get("crop")
        if crop is not None and (not isinstance(crop, list) or len(crop) != 4 or
                any(type(v) is not int for v in crop) or crop[2] < 1 or crop[3] < 1):
            raise ValueError(f"screens.{name}.crop must be null or [x,y,width,height]")
        for key in ("open", "return"):
            validate_steps(profile.get(key, []), f"screens.{name}.{key}")
    if "task_list" in conf.get("screens", {}):
        task = conf["screens"]["task_list"]
        if not isinstance(task, dict):
            raise ValueError("screens.task_list must be an object")
        for name in ("open", "return"):
            validate_steps(task.get(name, []), f"screens.task_list.{name}")
        region = task.get("red_dot_region")
        if region is not None and (not isinstance(region, list) or len(region) != 4
             or any(not isinstance(x, (int, float)) or not 0 <= x <= 1 for x in region)
             or region[2] <= 0 or region[3] <= 0
             or region[0]+region[2] > 1 or region[1]+region[3] > 1):
            raise ValueError("task_list.red_dot_region must be null or a normalized [x,y,w,h]")
    for key in ("recover",):
        validate_steps(conf.get("screens", {}).get("chat", {}).get(key, []), f"screens.chat.{key}")
    calendar = conf["screens"]["calendar"]
    scrolling = calendar.get("scroll", {})
    if scrolling:
        validate_steps(scrolling.get("steps", []), "screens.calendar.scroll.steps")
        if type(scrolling.get("max_pages", 1)) is not int or not 1 <= scrolling["max_pages"] <= 20:
            raise ValueError("calendar max_pages must be 1..20")
    for page_i, points in enumerate(calendar.get("detail_points_by_page", [])):
        if not isinstance(points, list) or len(points) > 15:
            raise ValueError(f"calendar.detail_points_by_page[{page_i}] must be <=15 points")
        for pos in points:
            validate_position(pos, f"calendar.detail_points_by_page[{page_i}]")
    validate_steps(calendar.get("detail_return", [{"back": True}]), "calendar.detail_return")
    mail = conf["screens"]["mail"]
    for tab in mail.get("tabs", []):
        if tab.get("name") not in ("alliance", "system"):
            raise ValueError("Mail tab must be alliance or system")
        if tab.get("tap") is not None:
            validate_position(tab["tap"], "mail tab.tap")
        for point in tab.get("message_taps", []):
            validate_position(point, "mail tab.message_taps")
        validate_steps(tab.get("detail_return", [{"back": True}]), "mail detail_return")
    # World Map chat-preview OCR is optional in older persisted configurations.
    # Region is an absolute pixel rectangle, calibrated from a live Map capture.
    preview = conf.get("world_chat_preview", {})
    if not isinstance(preview, dict) or type(preview.get("enabled", True)) is not bool:
        raise ValueError("world_chat_preview must contain a boolean enabled flag")
    region = preview.get("region")
    if region is not None and (not isinstance(region, list) or len(region) != 4
                              or any(type(v) is not int or v < 0 for v in region)
                              or region[2] < 35 or region[3] < 20):
        raise ValueError("world_chat_preview.region must be null or [x,y,width,height]")
    interval = preview.get("interval_ms", 600)
    if type(interval) is not int or not 200 <= interval <= 5000:
        raise ValueError("world_chat_preview.interval_ms must be 200..5000")
    help_cfg = conf.get("help", {})
    if (not isinstance(help_cfg, dict) or type(help_cfg.get("interval_seconds", 18)) is not int
            or not 10 <= help_cfg.get("interval_seconds", 18) <= 3600):
        raise ValueError("help.interval_seconds must be 10..3600 seconds")
    fast_ms = help_cfg.get("fast_interval_ms", 300)
    if (type(fast_ms) is not int or not 180 <= fast_ms <= 900):
        raise ValueError("help.fast_interval_ms must be 180..900 milliseconds")
    if type(help_cfg.get("fast_only", True)) is not bool:
        raise ValueError("help.fast_only must be boolean")
    if help_cfg.get("enabled", False):
        validate_steps(help_cfg.get("open", []), "help.open")
        validate_steps(help_cfg.get("return", []), "help.return")
        has_icon = bool(help_cfg.get("template") or help_cfg.get("region") or help_cfg.get("tap"))
        if has_icon:
            validate_position(help_cfg.get("tap"), "help.tap")
            box = help_cfg.get("region")
            if not isinstance(box, list) or len(box) != 4 or any(type(v) is not int for v in box):
                raise ValueError("help.region must be a pixel rectangle")
            if not help_cfg.get("template"):
                raise ValueError("help.template required for a World Map icon")
        elif not help_cfg.get("fast_only", True):
            raise ValueError("World Map Help calibration required when fast-only mode is disabled")
    # Named-button calibration is optional; legacy routes remain fully supported.
    from calibration import BUTTONS, ROUTES, button_center, validate_route
    calibration = conf.get("calibration", {})
    if not isinstance(calibration, dict):
        raise ValueError("calibration must be an object")
    for button in calibration.get("buttons", {}):
        if button not in BUTTONS:
            raise ValueError("Unknown calibrated button")
        button_center(conf, button, (1200, 1920))
    for route_name, steps in calibration.get("routes", {}).items():
        if route_name not in ROUTES:
            raise ValueError("Unknown calibrated route")
        validate_route(route_name, steps, conf)
    timing = conf.get("timing", {})
    for key, maximum in (("tap_jitter_px", 10), ("wait_jitter_seconds", 3), ("schedule_jitter_seconds", 600),
                         ("reaction_min_seconds", 30), ("reaction_max_seconds", 60),
                         ("tap_hold_ms_min", 300), ("tap_hold_ms_max", 300)):
        value = timing.get(key, 0)
        if not isinstance(value, (int, float)) or not 0 <= value <= maximum:
            raise ValueError(f"timing.{key} must be 0..{maximum}")
    url = conf.get("bridge_url", "").rstrip("/")
    if url and not (url.startswith("https://") or url.startswith("http://127.0.0.1:")):
        raise ValueError("Bridge URL must be HTTPS (except localhost for tests)")


def load_config(path: Path) -> dict:
    with path.open(encoding="utf-8") as handle:
        conf = json.load(handle)
    validate_config(conf)
    return conf


class Journal:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, kind TEXT, text TEXT, sent INTEGER DEFAULT 0)")
        # Additive migration only: retain every existing event and ID.
        fields = {row[1] for row in self.db.execute("PRAGMA table_info(events)")}
        if "first_seen_utc" not in fields:
            self.db.execute("ALTER TABLE events ADD COLUMN first_seen_utc TEXT")
        self.db.execute("""CREATE TABLE IF NOT EXISTS calendar_events (
            event_key TEXT PRIMARY KEY, title TEXT NOT NULL, start_utc TEXT,
            end_utc TEXT, visible_start_date TEXT, visible_end_date TEXT,
            status TEXT NOT NULL, observed_utc TEXT NOT NULL, detail_text TEXT NOT NULL DEFAULT ''
        )""")
        self.db.execute("CREATE TABLE IF NOT EXISTS runs (name TEXT PRIMARY KEY, last_key TEXT NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, state TEXT NOT NULL)")
        self.db.execute("""CREATE TABLE IF NOT EXISTS pending_ocr (
            id TEXT PRIMARY KEY, kind TEXT NOT NULL, category TEXT, path TEXT NOT NULL,
            captured_utc TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0)""")
        self.db.commit()

    def queue_ocr(self, ident: str, kind: str, category: str | None, path: str, when: str) -> bool:
        cur = self.db.execute("INSERT OR IGNORE INTO pending_ocr (id,kind,category,path,captured_utc) VALUES (?,?,?,?,?)",
                              (ident,kind,category,path,when))
        self.db.commit()
        return bool(cur.rowcount)

    def queued_ocr(self) -> tuple | None:
        return self.db.execute("SELECT id,kind,category,path,captured_utc,attempts FROM pending_ocr ORDER BY captured_utc LIMIT 1").fetchone()

    def finish_ocr(self, ident: str) -> None:
        self.db.execute("DELETE FROM pending_ocr WHERE id=?",(ident,)); self.db.commit()

    def retry_ocr(self, ident: str) -> int:
        self.db.execute("UPDATE pending_ocr SET attempts=attempts+1 WHERE id=?",(ident,));self.db.commit()
        row=self.db.execute("SELECT attempts FROM pending_ocr WHERE id=?",(ident,)).fetchone()
        return int(row[0]) if row else 0

    def remember(self, ident: str, kind: str, text: str) -> bool:
        cursor = self.db.execute("INSERT OR IGNORE INTO events (id,kind,text,sent,first_seen_utc) VALUES (?,?,?,0,?)",
                                 (ident, kind, text, datetime.now(timezone.utc).isoformat()))
        self.db.commit()
        return cursor.rowcount == 1

    def save_calendar_event(self, item: dict) -> bool:
        """Additive, idempotent event schedule storage; confirmed times never downgrade."""
        from calendar_events import normalize_name
        title = str(item.get("title") or "").strip()
        if not title or len(title)>100:
            return False
        # One record per event name per calendar week. OCR may initially
        # discover just a title, then later identify a bar or exact popup time;
        # all must upgrade the same record rather than create duplicates.
        try:
            seen_date=datetime.fromisoformat(str(item['observed_utc']).replace('Z','+00:00')).date()
        except (KeyError,ValueError,TypeError):
            return False
        base_date=(seen_date-timedelta(days=seen_date.weekday())).isoformat()
        key = hashlib.sha256((normalize_name(title)+"|"+base_date).encode()).hexdigest()[:32]
        prior = self.db.execute("SELECT status,visible_start_date FROM calendar_events WHERE event_key=?", (key,)).fetchone()
        if prior and prior[0]=="times_from_popup" and item.get("status")!="times_from_popup":
            return False
        if prior and prior[1] and not item.get("visible_start_date") and item.get("status")!="times_from_popup":
            return False
        self.db.execute("""INSERT INTO calendar_events
            (event_key,title,start_utc,end_utc,visible_start_date,visible_end_date,status,observed_utc,detail_text)
            VALUES (?,?,?,?,?,?,?,?,?)
            ON CONFLICT(event_key) DO UPDATE SET title=excluded.title,start_utc=excluded.start_utc,
              end_utc=excluded.end_utc,visible_start_date=excluded.visible_start_date,
              visible_end_date=excluded.visible_end_date,status=excluded.status,
              observed_utc=excluded.observed_utc,detail_text=excluded.detail_text""",
            (key,title,item.get("start_utc"),item.get("end_utc"),
             item.get("visible_start_date"),item.get("visible_end_date"),
             item.get("status","needs_review"), item.get("observed_utc",""),
             str(item.get("detail_text") or "")[:2500]))
        self.db.commit()
        return prior is None

    def calendar_schedule(self, limit: int=100) -> list[dict]:
        rows=self.db.execute("""SELECT title,start_utc,end_utc,visible_start_date,
             visible_end_date,status,observed_utc FROM calendar_events
             ORDER BY COALESCE(start_utc,visible_start_date,observed_utc), title LIMIT ?""",
             (min(300,max(1,int(limit))),)).fetchall()
        return [dict(zip(("title","start_utc","end_utc","visible_start_date",
                          "visible_end_date","status","observed_utc"),r)) for r in rows]

    def unsent(self):
        return self.db.execute("SELECT id,kind,text FROM events WHERE sent=0 ORDER BY rowid LIMIT 30").fetchall()

    def event_sent(self, ident: str) -> None:
        self.db.execute("UPDATE events SET sent=1 WHERE id=?", (ident,))
        self.db.commit()

    def run_key(self, name: str) -> str | None:
        found = self.db.execute("SELECT last_key FROM runs WHERE name=?", (name,)).fetchone()
        return found[0] if found else None

    def mark_run(self, name: str, key: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO runs VALUES (?,?)", (name, key))
        self.db.commit()

    def job_state(self, ident: str) -> str | None:
        found = self.db.execute("SELECT state FROM jobs WHERE id=?", (ident,)).fetchone()
        return found[0] if found else None

    def mark_job(self, ident: str, state: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO jobs VALUES (?,?)", (ident, state))
        self.db.commit()

    def close(self):
        self.db.close()


class BridgeClient:
    def __init__(self, url: str, token: str):
        self.url = url.rstrip("/")
        self.token = token

    @property
    def enabled(self) -> bool:
        return bool(self.url and self.token)

    def request(self, method: str, path: str, payload: dict | None = None) -> dict:
        if not self.enabled:
            raise RuntimeError("Bridge is not configured")
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = Request(self.url + path, data=data, method=method,
                      headers={"Authorization": "Bearer " + self.token, "Content-Type": "application/json"})
        with urlopen(req, timeout=20) as response:
            result = json.loads(response.read(100000).decode("utf-8"))
        if not isinstance(result, dict):
            raise ValueError("Bridge returned invalid JSON")
        return result


class ScanPreempted(BaseException):
    """Raised inside a background scan so an urgent Help request can run first.

    BaseException on purpose: the many `except Exception` blocks inside scans
    must not swallow it. The monitor loop catches it and re-queues the scan.
    """


class Tablet:
    preempt_event = None
    preempt_thread = None

    def __init__(self, prefix: list[str]):
        self.prefix = prefix

    def adb(self, *args: str, capture: bool = False) -> bytes:
        event = self.preempt_event
        if event is not None and event.is_set() and threading.get_ident() == self.preempt_thread:
            raise ScanPreempted()
        for attempt in range(3):
            try:
                result = subprocess.run([*self.prefix, *args], capture_output=True,
                                        check=True, timeout=40)
                return result.stdout if capture else b""
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
                message = (getattr(exc, "stderr", b"") or b"")
                if isinstance(message, bytes):
                    message = message.decode("utf-8", "replace")
                transient = any(word in message.casefold() for word in
                                ("device offline", "no devices", "device not found", "device unauthorized",
                                 "failed to connect", "device '"))
                if not transient or attempt == 2:
                    raise
                LOG.warning("ADB connection unavailable; bounded retry %d/2", attempt+1)
                if self.prefix == ["adb"]:
                    subprocess.run(["adb", "start-server"], capture_output=True, timeout=8, check=False)
                time.sleep(1.0)
        raise RuntimeError("ADB retry limit exceeded")

    def foreground_package(self) -> str | None:
        """Read Android's foreground app, never infer it from screen colours."""
        for args in (('shell', 'dumpsys', 'activity', 'activities'),
                     ('shell', 'dumpsys', 'window', 'windows')):
            output = self.adb(*args, capture=True).decode('utf-8', 'replace')
            for line in output.splitlines():
                if not any(marker in line for marker in
                           ('topResumedActivity', 'mResumedActivity', 'mCurrentFocus', 'mFocusedApp')):
                    continue
                match = re.search(r'([a-zA-Z_][\w]*(?:\.[\w]+)+)/[\w.$]+', line)
                if match:
                    return match.group(1)
        return None

    def launch_game(self, package: str) -> bool:
        """Bring a verified installed package forward; never force-stop apps."""
        if package != 'com.gof.global':
            LOG.warning('Unrecognised WoS package; refusing to launch %r', package)
            return False
        installed = self.adb('shell', 'pm', 'path', package, capture=True)
        if b'package:' not in installed:
            return False
        output = self.adb('shell', 'monkey', '-p', package, '-c',
                          'android.intent.category.LAUNCHER', '1', capture=True)
        return b'Events injected: 1' in output

    def screen(self) -> Image.Image:
        binary = self.adb("exec-out", "screencap", "-p", capture=True)
        with Image.open(BytesIO(binary)) as decoded:
            return decoded.convert("RGB")

    # Human-like touch: never the exact same pixel, and a short natural press time.
    jitter_px = 0
    hold_ms = (0, 0)

    def tap(self, x: int, y: int) -> None:
        if self.jitter_px:
            x += random.randint(-int(self.jitter_px), int(self.jitter_px))
            y += random.randint(-int(self.jitter_px), int(self.jitter_px))
        x, y = max(0, int(x)), max(0, int(y))
        low, high = self.hold_ms
        if high and high >= low >= 20:
            # A zero-distance swipe is a press of the chosen length (45-130 ms reads as a tap).
            self.adb("shell", "input", "swipe", str(x), str(y), str(x), str(y), str(random.randint(int(low), int(high))))
        else:
            self.adb("shell", "input", "tap", str(x), str(y))

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 650) -> None:
        self.adb("shell", "input", "swipe", str(x1), str(y1), str(x2), str(y2), str(duration_ms))

    def back(self) -> None:
        self.adb("shell", "input", "keyevent", "KEYCODE_BACK")

    def enter_text(self, text: str) -> None:
        # Android's `input text` is not a general clipboard API.
        if not re.fullmatch(r"[A-Za-z0-9 .,!?@#:/()_+=-]{1,350}", text):
            raise ValueError("Text contains unsupported Android input characters")
        # `adb shell` hands its arguments to a shell ON the tablet. Without quoting,
        # characters such as ( ) # ? ! ; made Android's shell truncate or reject the
        # message, so the Send button was pressed on a half-typed (or empty) line.
        self.adb("shell", "input", "text", shlex.quote(text.replace(" ", "%s")))


def ocr_image(image: Image.Image, crop: list[int] | None, psm: int = 11, *, scale: float = 2.0) -> str:
    if crop:
        x, y, w, h = crop
        if x < 0 or y < 0 or x + w > image.width or y + h > image.height:
            raise ValueError(f"Crop {crop} outside {image.width}x{image.height} screen")
        image = image.crop((x, y, x + w, y + h))
    image = ImageOps.grayscale(image)
    image = ImageEnhance.Contrast(image).enhance(2.0)
    if not 1.0 <= scale <= 3.0:
        raise ValueError("OCR scale must be 1.0..3.0")
    image = image.resize((round(image.width * scale), round(image.height * scale)))
    with tempfile.NamedTemporaryFile(suffix=".png") as handle:
        image.save(handle.name)
        done = subprocess.run(["tesseract", handle.name, "stdout", "--psm", str(psm)],
                              capture_output=True, text=True, check=True, timeout=45)
    return done.stdout.strip()


def template_present(image: Image.Image, region: list[int], template: Image.Image, max_error: float) -> bool:
    """Match a screenshot crop to a stable icon template; caller checks multiple frames."""
    x, y, w, h = region
    if min(x, y) < 0 or w <= 0 or h <= 0 or x + w > image.width or y + h > image.height:
        return False
    crop = ImageOps.grayscale(image.crop((x, y, x + w, y + h))).resize((64, 64))
    sample = ImageOps.grayscale(template).resize((64, 64))
    diff = ImageChops.difference(crop, sample)
    error = ImageStat.Stat(diff).mean[0] / 255.0
    return error <= max_error


class Agent:
    def __init__(self, conf: dict, journal: Journal, tablet: Tablet, client: BridgeClient):
        self.conf, self.journal, self.tablet, self.client = conf, journal, tablet, client
        self.previous_chat = ""
        self._recovery_done = False
        self._last_home_check = 0.0
        self._last_chat_capture_at = 0.0
        self._navigator_instance = None
        self._last_recovery_failure = -1e9
        self._last_task_banner_check = -1e9
        self._task_dot_visible = False
        self._task_banner_visible = False
        self.last_job_detail = ''

    def profile(self, kind: str) -> dict:
        return self.conf["screens"][kind]

    def read(self, kind: str) -> str:
        profile = self.profile(kind)
        return ocr_image(self.tablet.screen(), profile.get("crop"), profile.get("psm", 11))

    def record(self, kind: str, text: str, date: str) -> int:
        candidates = extract_chat_lines(text) if kind == "chat" else [text.strip()[:5000]]
        count = 0
        for message in candidates:
            if len(message) < 10:
                continue
            ident = fingerprint(kind, message, "persistent" if kind == "mail" else date)
            if self.journal.remember(ident, kind, message):
                count += 1
        return count

    def flush(self) -> None:
        if not self.client.enabled:
            return
        for ident, kind, text in self.journal.unsent():
            try:
                self.client.request("POST", "/ron/events", {"id": ident, "kind": kind, "text": text})
            except (URLError, HTTPError, OSError, ValueError) as exc:
                LOG.warning("Unable to report %s: %s", ident, exc)
                break
            self.journal.event_sent(ident)

    def _tap(self, xy: list[int]) -> None:
        # Position spread and press length are applied once, inside Tablet.tap.
        self.tablet.tap(max(0, xy[0]), max(0, xy[1]))

    def _human_sleep(self, seconds: float) -> None:
        """Navigation waits are never shorter than asked, and vary a little every time."""
        extra = float(self.conf.get("timing", {}).get("wait_jitter_seconds", 0))
        time.sleep(max(0.0, seconds) + (random.uniform(0, extra) if extra else 0.0))

    def _pause(self, seconds: float) -> None:
        deviation = float(self.conf.get("timing", {}).get("wait_jitter_seconds", 0))
        time.sleep(max(0.0, seconds + random.uniform(-deviation, deviation) if deviation else seconds))

    def navigate(self, flow: list) -> None:
        from screen_state import classify_screen
        for step in flow:
            if "event_tab" in step:
                from event_tabs import EventTabFinder
                finder=EventTabFinder(self.tablet,pause=self._pause)
                if not finder.find(step["event_tab"]):
                    raise RuntimeError("Event tab unavailable or unverified: " + step["event_tab"])
            elif "target" in step:
                from calibration import resolve_target
                xy = resolve_target(self.conf, step["target"], self.tablet.screen().size)
                self._tap(xy)
            elif "tap" in step:
                self._tap(step["tap"])
            elif step.get("back") is True:
                self.tablet.back()
            elif "swipe" in step:
                x1, y1, x2, y2 = step["swipe"]
                # Bounded endpoint variation: centers MUST be calibrated well inside content.
                jitter = int(self.conf.get("timing", {}).get("tap_jitter_px", 0))
                offset = lambda: random.randint(-jitter, jitter) if jitter else 0
                self.tablet.swipe(max(0, x1 + offset()), max(0, y1 + offset()),
                                  max(0, x2 + offset()), max(0, y2 + offset()),
                                  int(step.get("duration_ms", 650)))
            else:
                raise ValueError(f"Unsupported navigation step: {step}")
            self._pause(float(step.get("wait", 1.3)))
            if step.get("expect"):
                screenshot = self.tablet.screen()
                from screen_state import recognize_fast
                expectation = step["expect"]
                hint = expectation if expectation in ("calendar", "events") else ""
                actual = recognize_fast(screenshot, hint)
                if actual in ("calendar", "events"):
                    hdr = ocr_image(screenshot, [0, 0, min(720,screenshot.width), min(230,screenshot.height)], scale=1.0)
                    if "events" not in hdr.casefold():
                        actual = None
                actual = actual or classify_screen(ocr_image(screenshot, None, scale=1.0), screenshot)
                expected = step["expect"]
                allowed = ("events", "calendar") if expected == "events" else (expected,)
                if actual not in allowed:
                    raise RuntimeError(f"Navigation stopped: expected {expected}, found {actual}")

    def _markers_ok(self, text: str, profile: dict, *, extra: str = "") -> bool:
        markers = list(profile.get("markers", []))
        if not markers and profile.get("screen_marker"):
            markers = [profile["screen_marker"]]
        if extra:
            markers.append(extra)
        return bool(markers) and all(str(value).casefold() in text.casefold() for value in markers)

    def _calendar_detail_popups(self, page: int, day: str, profile: dict) -> bool:
        """Read event date popups, never press the popup Go button."""
        per_page = profile.get("detail_points_by_page", [])
        if page >= len(per_page):
            return True
        for point in per_page[page][:15]:
            if not self._markers_ok(self.read("calendar"), profile):
                LOG.warning("Calendar lost before popup tap; stopping")
                return False
            self._tap(point)
            self._pause(1.2)
            details = self.read("calendar")
            dates = DATE_TIME_RE.findall(details)
            markers = profile.get("popup_markers", ["Go"])
            is_popup = bool(markers) and all(m.casefold() in details.casefold() for m in markers)
            if is_popup and len(dates) >= 2:
                self.record("calendar", f"Event details (UTC; OCR — review):\n{details}", day)
            else:
                LOG.warning("Calendar popup not recognised; no date announcement")
            self.navigate(profile.get("detail_return", [{"back": True, "wait": 1.1}]))
            if not self._markers_ok(self.read("calendar"), profile):
                LOG.warning("Calendar not restored after popup; aborting event detail scans")
                return False
        return True

    def queue_screenshot(self, kind: str, screen: Image.Image, category: str | None = None) -> bool:
        """Durably queue a screenshot for OCR after the tablet is released.

        Pending files are bounded and deleted once OCR has committed to SQLite.
        No game input happens during processing.
        """
        root = Path(self.conf["data_dir"]) / "ocr-pending"
        root.mkdir(parents=True, exist_ok=True)
        # One full calendar can queue up to 20 pages plus 64 detail cards,
        # independently of the OCR worker. Keep the queue bounded but don't
        # truncate the end of a legitimate scan at the old 50-image limit.
        if self.journal.db.execute("SELECT COUNT(*) FROM pending_ocr").fetchone()[0] >= 112:
            LOG.warning("Offline OCR queue full; preserving storage; skipping capture")
            return False
        ident = uuid.uuid4().hex
        temp = root / f".{ident}.tmp"
        final = root / f"{ident}.png"
        try:
            screen.save(temp, format="PNG", compress_level=1)
            temp.replace(final)
            if not self.journal.queue_ocr(ident,kind,category,str(final),datetime.now(timezone.utc).isoformat()):
                final.unlink(missing_ok=True)
                return False
            return True
        finally:
            temp.unlink(missing_ok=True)

    def _queue_calendar_details(self, frame: Image.Image, seen: set[str], remaining: int) -> tuple[bool, int]:
        """Capture unique event detail screens; defer all OCR to the worker."""
        from calendar_events import inspect_page, popup_visible
        from screen_state import recognize_fast
        entries=inspect_page(frame,observed_utc=datetime.now(timezone.utc).isoformat(),
                             identify=False,max_items=20)
        taken=0
        for entry in entries:
            if remaining<=0:
                break
            if entry['bar_id'] in seen:
                continue
            seen.add(entry['bar_id'])
            x,y=entry['tap']
            if not (frame.width*.07<x<frame.width*.92 and
                    frame.height*.325<y<frame.height*.93):
                continue
            remaining-=1
            self._tap([x,y])
            self._pause(.4)
            after=self.tablet.screen()
            if not popup_visible(after):
                if recognize_fast(after,'calendar')!='calendar':
                    LOG.warning('Calendar tap left the known screen; refusing blind Back')
                    return False,taken
                frame=after
                continue
            if not self.queue_screenshot('calendar_detail',after,json.dumps(entry)):
                return False,taken
            taken+=1
            self.tablet.back()
            self._pause(.35)
            frame=self.tablet.screen()
            if recognize_fast(frame,'calendar')!='calendar':
                LOG.warning('Calendar detail did not return to calendar; stopped')
                return False,taken
        return True,taken

    def _record_calendar(self, day: str) -> bool:
        """Capture calendar pages quickly; decode saved images asynchronously."""
        from screen_state import recognize_fast
        profile = self.profile("calendar")
        scroll = profile.get("scroll", {})
        steps = scroll.get("steps", [])
        pages = min(20, int(scroll.get("max_pages", 1))) if steps else 1
        from calendar_scan import CalendarCoverage
        coverage = CalendarCoverage(max_pages=min(20, max(1, pages)))
        captured = 0
        details=0
        seen_bars=set()
        for page in range(coverage.max_pages):
            image = self.tablet.screen()
            if recognize_fast(image, "calendar") != "calendar":
                LOG.warning("Not on Calendar at page %d; navigation stopped", page + 1)
                return False
            verdict = coverage.observe(image)
            if verdict == "end":
                break
            if not self.queue_screenshot("calendar", image):
                return False
            captured += 1
            okay,n=self._queue_calendar_details(image,seen_bars,max(0,64-len(seen_bars)))
            details+=n
            if not okay:
                return False
            if not self._calendar_detail_popups(page, day, profile):
                return False
            if page + 1 < coverage.max_pages:
                self.navigate(steps)
        LOG.info("Calendar captured pages=%d detail_screens=%d coverage=%s",captured,details,coverage.coverage_status)
        return captured > 0

    def _record_task_list(self, day: str) -> bool:
        image = self.tablet.screen()
        heading = ocr_image(image,[round(image.width*.04),round(image.height*.18),
                                  round(image.width*.92),round(image.height*.20)],6,scale=1.0)
        if "task list" not in heading.casefold():
            LOG.warning("Task List header not found; refusing unrelated Overview screen")
            return False
        return self.queue_screenshot("task_list", image)

    def _record_mail(self) -> bool:
        """Capture inboxes; open each recognisable mail preview at most once.

        Calibrated fixed message positions previously reopened the identical
        message on every hourly scan. Preview identities are persisted BEFORE
        tapping, so a restart after an uncertain interaction never repeats it.
        A genuinely new subject/date produces a new identity at the same row.
        """
        from screen_state import selected_mail_tab
        profile = self.profile("mail")
        tabs = profile.get("tabs", [])
        if not tabs:
            return self.queue_screenshot("mail", self.tablet.screen(), "inbox")
        for tab in tabs:
            if tab.get("tap") is None:
                LOG.warning("Mail tab '%s' has no calibrated tap coordinate",tab["name"])
                return False
            self._tap(tab["tap"])
            self._pause(.5)
            image=self.tablet.screen()
            if selected_mail_tab(image) != tab["name"]:
                LOG.warning("Wrong mail tab, expected %s",tab["name"])
                return False
            if not self.queue_screenshot("mail",image,tab["name"]):
                return False
            # Preserve calibrated detail reading, but never tap a row whose
            # preview has not changed since a prior successful/uncertain visit.
            for index, position in enumerate(tab.get("message_taps", [])[:8]):
                preview_id = mail_preview_fingerprint(image, position, tab['name'])
                if not preview_id:
                    LOG.warning('Unrecognised mail preview %s/%d: inbox captured; no blind tap',
                                tab['name'], index)
                    continue
                seen_key = '__mail_preview_' + preview_id
                if self.journal.run_key(seen_key) is not None:
                    continue
                # Write before interacting: if Android or the Pi stops during
                # capture, the same piece of mail is not reopened on restart.
                self.journal.mark_run(seen_key, 'uncertain')
                try:
                    self._tap(position)
                    self._pause(1.2)
                    details=self.read("mail")
                    if (len(details.strip()) < 25 or not tab.get("detail_markers") or
                            not all(m.casefold() in details.casefold() for m in tab["detail_markers"])):
                        LOG.warning('Mail detail %s/%d not recognised; no automatic retry',
                                    tab['name'],index)
                        return False
                    summary=summarize_mail(tab["name"],details)
                    if summary:
                        self.record("mail",summary,"persistent")
                    self.journal.mark_run(seen_key, 'read')
                    self.navigate(tab.get("detail_return",[{"back":True,"wait":1}]))
                    image=self.tablet.screen()
                    if selected_mail_tab(image)!=tab["name"]:
                        LOG.warning('Mail list did not reappear after detail %s/%d',
                                    tab['name'],index)
                        return False
                except Exception:
                    LOG.exception('Mail %s/%d detail interaction uncertain; do not replay',
                                  tab['name'],index)
                    raise
        return True

    def _return_to_chat(self, route: list) -> bool:
        from screen_state import classify_screen
        # No blind return if the game is on a screen we don't recognise.
        screen = self.tablet.screen()
        from screen_state import recognize_fast
        current = recognize_fast(screen) or classify_screen(ocr_image(screen, None, scale=1.0), screen)
        if current == "chat":
            return True
        if current not in {"calendar", "events", "mail", "task_list", "world"}:
            LOG.warning("Cannot safely navigate home from unrecognised state: %s", current)
            return False
        self.navigate(route)
        screen = self.tablet.screen()
        return (recognize_fast(screen) or classify_screen(ocr_image(screen, None, scale=1.0), screen)) == "chat"

    def capture_officer_source(self, kind: str, key: str) -> bool:
        """Calibrated, read-only Alliance Notice / Tanke private-message OCR.

        No route means no taps. Captured text becomes a *draft* for officers,
        never an automatically trusted alliance order.
        """
        self.last_job_detail=''
        if kind not in ('notice','personal'):
            raise ValueError('Unknown officer source')
        route=self.conf.get('calibration',{}).get('routes',{})
        opening=route.get(kind+'.open',[])
        home=route.get(kind+'.return',[])
        if not opening or not home:
            self.last_job_detail=kind.title()+' route is not calibrated'
            return False
        if not self._navigator().recover_chat(max_actions=5):
            self.last_job_detail='Cannot verify Chat before opening '+kind
            return False
        queued=False;parked=False
        try:
            self.navigate(opening)
            frame=self.tablet.screen()
            text=ocr_image(frame,None,11,scale=1.0)
            required='Alliance Notice' if kind=='notice' else 'Tanke'
            if required.casefold() not in text.casefold():
                self.last_job_detail=kind.title()+' screen identity not verified'
                return False
            queued=self.queue_screenshot('notice' if kind=='notice' else 'personal_message',
                                         frame,'alliance' if kind=='notice' else 'Tanke')
            self.last_job_detail=('OCR queued' if queued else 'Screenshot queue unavailable')
        except Exception as exc:
            self.last_job_detail=f'{kind.title()} navigation failed: {type(exc).__name__}'
            LOG.exception('Officer source capture failed')
        finally:
            try:
                self.navigate(home)
            except Exception:
                LOG.exception('Could not follow validated %s return route',kind)
            parked=self._navigator().recover_world(max_actions=5)
            self._recovery_done=parked
            if not parked:self.last_job_detail+='; World Map recovery pending'
        if queued and parked:self.journal.mark_run(kind,key)
        return queued and parked

    def scheduled(self, kind: str, key: str) -> bool:
        """Use existing calibrated Chat-origin routes, but always park on World.

        A scan temporarily visits Chat only to follow pre-existing validated
        navigation routes. It never leaves the game parked in Chat afterward.
        """
        self.last_job_detail = ''
        profile = self.profile(kind)
        route, home = profile.get('open', []), profile.get('return', [])
        if not route or not home or not (profile.get('screen_marker') or profile.get('markers')):
            self.last_job_detail = f'{kind.title()} route is not calibrated'
            LOG.warning('%s', self.last_job_detail)
            return False
        from screen_state import classify_screen, recognize_fast
        frame = self.tablet.screen()
        before = recognize_fast(frame) or classify_screen(ocr_image(frame, None, scale=1.0), frame)
        if before != 'chat':
            if before != 'world' or not self._navigator().recover_chat(max_actions=5):
                self.last_job_detail = f'Cannot reach calibrated Chat-origin {kind} route from {before}'
                LOG.warning('%s', self.last_job_detail)
                self._recovery_done = False
                return False
        self.journal.mark_run('__navigation', kind)
        success = False
        home_ok = False
        try:
            self.navigate(route)
            if kind == 'calendar':
                success = self._record_calendar(key.split('T')[0])
            elif kind == 'mail':
                success = self._record_mail()
            elif kind == 'task_list':
                success = self._record_task_list(key.split('T')[0])
            else:
                raise ValueError(f'Invalid scheduled kind {kind}')
            if not success:
                self.last_job_detail = f'{kind.title()} capture did not finish; see Pi diagnostics'
            else:
                self.last_job_detail = f'{kind.title()} screenshots captured; OCR processing follows'
        except Exception as exc:
            self.last_job_detail = f'{kind.title()} navigation/capture failed: {type(exc).__name__}: {str(exc)[:145]}'
            LOG.exception('Scheduled %s failed', kind)
            success = False
        finally:
            try:
                # Preserve the previously verified return route, even when it
                # ends on Chat. A second verified transition parks on World.
                home_ok = self._return_to_chat(home)
                if home_ok:
                    # Back from another page: catch up on Alliance Chat once while here.
                    try:
                        if self.queue_screenshot('chat', self.tablet.screen()):
                            self._last_chat_capture_at = time.monotonic()
                    except Exception:
                        LOG.exception('Chat catch-up after %s failed', kind)
            except Exception:
                LOG.exception('Failed legacy return route for %s', kind)
            try:
                parked = self._navigator().recover_world(max_actions=5)
            except Exception:
                LOG.exception('Failed parking on World after %s', kind)
                parked = False
            self._recovery_done = parked
            if parked:
                self.journal.mark_run('__navigation', '')
            else:
                self.last_job_detail += '; World recovery pending'
        if success and home_ok and parked:
            self.journal.mark_run(kind, key)
        return success and home_ok and parked

    def _schedule_delay(self, kind: str, key: str) -> int:
        cap = int(self.conf.get("timing", {}).get("schedule_jitter_seconds", 0))
        if cap < 1:
            return 0
        # Stable across restarts while different UTC hours receive different delays.
        digest = hashlib.sha256((kind + "|" + key).encode()).digest()
        return int.from_bytes(digest[:4], "big") % (cap + 1)

    def _retry_ready(self, kind: str, key: str, now: datetime) -> bool:
        record = self.journal.run_key("__failed_" + kind)
        if not record:
            return True
        stored_key, _, timestamp = record.partition("|")
        if stored_key != key:
            return True
        try:
            return now.timestamp() - float(timestamp) >= 900
        except ValueError:
            return True

    def _try_scheduled(self, kind: str, key: str, now: datetime) -> None:
        if self.journal.run_key(kind) == key or not self._retry_ready(kind, key, now):
            return
        if not self.scheduled(kind, key):
            self.journal.mark_run("__failed_" + kind, f"{key}|{now.timestamp()}")

    def check_schedule(self, now: datetime) -> None:
        # Remote control settings override old hard-coded timers. The Pi keeps a
        # local copy so Railway outages never interrupt scheduled checks.
        from ron_control import DEFAULT_SCHEDULE
        control=getattr(self,'control',None)
        rules=control.setting('schedules',DEFAULT_SCHEDULE) if control else DEFAULT_SCHEDULE
        day=now.strftime('%Y-%m-%d')
        hour=now.strftime('%Y-%m-%dT%H')
        cal=rules.get('calendar',{})
        if cal.get('enabled',True):
            due=3600*int(cal.get('utc_hour',0))+60*int(cal.get('utc_minute',5))
            if now.hour*3600+now.minute*60+now.second>=due:
                self._try_scheduled('calendar',day,now)
        mail=rules.get('mail',{})
        if mail.get('enabled',True) and now.minute>=int(mail.get('utc_minute',0)):
            self._try_scheduled('mail',hour,now)
        notice=rules.get('notice',{})
        if (notice.get('enabled',True) and now.hour%2==0
            and self.conf.get('calibration',{}).get('routes',{}).get('notice.open')
            and self.conf.get('calibration',{}).get('routes',{}).get('notice.return')):
            key=now.strftime('%Y-%m-%dT%H')
            second=now.minute*60+now.second
            due=int(notice.get('utc_minute',20))*60+self._schedule_delay('notice',key)
            if second>=due and self.journal.run_key('__notice_attempt')!=key:
                # A failed route is retried at the next scheduled window,
                # not every 9 seconds for the rest of this hour.
                self.journal.mark_run('__notice_attempt',key)
                self.capture_officer_source('notice',key)
        # Check Task List four times daily, plus event-driven red-dot/banner
        # detection. Record each time window independently for restart safety.
        task = rules.get('task_list', {})
        if task.get('enabled', True):
            slots = task.get('utc_hours', [1, 7, 13, 19])
            if (not isinstance(slots, list) or not 1 <= len(slots) <= 8
                    or any(type(h) is not int or not 0 <= h <= 23 for h in slots)):
                slots = [1, 7, 13, 19]
            minute = task.get('utc_minute', 15)
            if type(minute) is not int or not 0 <= minute <= 59:
                minute = 15
            seconds = now.hour * 3600 + now.minute * 60 + now.second
            ready = []
            for h in sorted(set(slots)):
                key = f'{day}T{h:02d}'
                due = h * 3600 + minute * 60 + self._schedule_delay('task_list', key)
                if seconds >= due:
                    ready.append(key)
            # If the Pi has been offline, run ONLY the latest due check;
            # never replay several scans back-to-back on recovery.
            if ready:
                self._try_scheduled('task_list', ready[-1], now)

    def check_help(self, now: datetime, *, force: bool = False) -> bool:
        """Inspect the World Map Help icon, pressing only a verified new request.

        This is *alliance assistance*, not automatic Infirmary healing.  The
        active Help icon template must be taught from a real pending request.
        Screenshots and journal runs are persisted before interacting so a Pi
        restart cannot hammer the same indicator or interrupt other scans.
        """
        help_cfg = self.conf.get("help", {})
        # A taught Help icon is enough: the Help All switch only controls how long
        # Ron keeps pressing Help All, not whether he answers the World Map icon.
        if not help_cfg.get("enabled", False) and not help_cfg.get("template"):
            self.last_job_detail = "Help icon not taught; use guided setup, step Help All 4/4"
            return False
        template_file = str(help_cfg.get("template") or "")
        region, tap = help_cfg.get("region"), help_cfg.get("tap")
        if (not template_file or not isinstance(region, list) or len(region) != 4
                or not isinstance(tap, list) or len(tap) != 2
                or not Path(template_file).is_file()):
            self.last_job_detail = "Healer not calibrated: active Help icon and tap position required"
            return False
        interval = int(help_cfg.get("interval_seconds", 18))
        if not 10 <= interval <= 3600:
            self.last_job_detail = "Invalid healer interval; expected 10 to 3600 seconds"
            return False
        previous_probe = self.journal.run_key("__help_probe_at")
        try:
            last_probe = float(previous_probe or "0")
        except ValueError:
            last_probe = 0.0
        # Repeatable, bounded jitter around the interval. A restart cannot
        # schedule several catch-up taps or run a rapid backlog of checks.
        shift = (int(hashlib.sha256(str(last_probe).encode()).hexdigest()[:4], 16) % 7) - 3
        if not force and now.timestamp() - last_probe < max(10, interval + shift):
            return False
        self.journal.mark_run("__help_probe_at", str(now.timestamp()))
        from screen_state import recognize_fast
        frame = self.tablet.screen()
        if recognize_fast(frame) != "world":
            self.last_job_detail = "Healer skipped: tablet is not on verified World Map"
            return False
        try:
            with Image.open(template_file) as template:
                first = template_present(frame, region, template,
                                         float(help_cfg.get("max_error", 0.12)))
                if not first:
                    self.journal.mark_run("__help_icon_signature", "")
                    self.last_job_detail = "World Map checked: no active Alliance Help request"
                    return True
                # Two actual frames must agree; never tap an animation or a
                # stale screenshot while another operation is navigating.
                self._pause(.30)
                confirmed = self.tablet.screen()
                if recognize_fast(confirmed) != "world" or not template_present(
                        confirmed, region, template, float(help_cfg.get("max_error", 0.12))):
                    self.last_job_detail = "Help indicator changed before verification; no tap"
                    return False
            x, y, w, h = region
            if min(x, y) < 0 or w < 15 or h < 15 or x + w > confirmed.width or y + h > confirmed.height:
                self.last_job_detail = "Invalid active Help icon crop; no tap"
                return False
            crop = ImageOps.grayscale(confirmed.crop((x, y, x+w, y+h))).resize((24, 24))
            signature = hashlib.sha256(bytes(value // 24 for value in crop.tobytes())).hexdigest()[:20]
            if self.journal.run_key("__help_icon_signature") == signature:
                self.last_job_detail = "Help request indicator unchanged; avoiding repeat tap"
                return True
            # Persist *before* the tap so an interrupted/uncertain press is not
            # replayed after a restart. The marker clears only on disappearance.
            self.journal.mark_run("__help_icon_signature", signature)
            self._tap(tap)
            self.journal.mark_run("__help_last_pressed_utc", now.isoformat())
            self._pause(.50)
            after = self.tablet.screen()
            if recognize_fast(after) == "world":
                with Image.open(template_file) as template:
                    still_visible = template_present(after, region, template,
                                                     float(help_cfg.get("max_error", 0.12)))
                if not still_visible:
                    self.journal.mark_run("__help_icon_signature", "")
                    self.last_job_detail = "Help button tapped; pending indicator cleared"
                else:
                    self.last_job_detail = "Help button tapped; pending indicator still visible (no blind repeats)"
            else:
                # Some WoS layouts open a separate Help screen. Do not press
                # anything inside it without a taught, verified confirmation.
                self.last_job_detail = "Help icon opened another screen; help completion unverified"
                self._recovery_done = self._navigator().recover_world(max_actions=4)
                if not self._recovery_done:
                    self.last_job_detail += "; World Map recovery failed"
                    return False
            LOG.info("Alliance Help icon tapped after two matching frames")
            return True
        except (OSError, ValueError, TypeError) as exc:
            self.last_job_detail = "Alliance Help detection failed: " + type(exc).__name__
            LOG.warning("Alliance Help check unavailable: %s", type(exc).__name__)
            return False

    def _navigator(self):
        """Keep launch cooldown state across ticks, not just one call."""
        if self._navigator_instance is None:
            from navigation import NavigationEngine
            self._navigator_instance = NavigationEngine(
                self.tablet,
                calibration=self.conf.get('calibration', {}),
                game_package=self.conf.get('game_package', 'com.gof.global'),
                help_hook=lambda im: bool(self.help_hook(im)) if getattr(self, 'help_hook', None) else False,
                read_text=lambda im: ocr_image(im, None, 11, scale=1.0),
                sleep=self._human_sleep,
                clock_text=lambda im: ocr_image(im, [round(im.width*.16), 0,
                    round(im.width*.4), round(im.height*.052)], 6, scale=1.0))
        return self._navigator_instance

    def recover_navigation(self) -> bool:
        """Verify/restore World Map as the idle screen (not Alliance Chat)."""
        pending = self.journal.run_key('__navigation')
        now = time.monotonic()
        if (not self._recovery_done and now - self._last_recovery_failure < 12):
            return False
        self._last_home_check = now
        navigator = self._navigator()
        try:
            succeeded = navigator.recover_world(max_actions=5)
        except Exception:
            LOG.exception('World recovery failed')
            succeeded = False
        self._recovery_done = succeeded
        if succeeded:
            self._last_recovery_failure = -1e9
            if pending:
                self.journal.mark_run('__navigation', '')
            return True
        self._last_recovery_failure = time.monotonic()
        LOG.warning('World Map recovery not yet verified; retrying safely')
        return False

    def capture_chat(self, *, force: bool = False) -> bool:
        """Briefly visit chat for a capture, then return to the World Map."""
        now = time.monotonic()
        from ron_control import DEFAULT_SCHEDULE
        rules = getattr(self, 'control', None)
        cfg = (rules.setting('schedules', DEFAULT_SCHEDULE) if rules else DEFAULT_SCHEDULE).get('chat', {})
        if not force and not cfg.get('enabled', True):
            return False
        period = max(5, min(3600, int(cfg.get('interval_seconds', 300))))
        # Human-like: a fresh random gap every time (300 s means 4 to 6 minutes).
        if not getattr(self, '_chat_gap', None):
            self._chat_gap = period * random.uniform(.8, 1.2)
        if not force and now - self._last_chat_capture_at < self._chat_gap:
            return False
        self._chat_gap = period * random.uniform(.8, 1.2)
        # Throttle even failed visits, preventing repeated Chat→World bouncing.
        self._last_chat_capture_at = now
        if not self._navigator().recover_chat(max_actions=5):
            self.last_job_detail = 'Could not verify Alliance Chat'
            self._recovery_done = False
            return False
        self.journal.mark_run('__navigation', 'chat')
        good = False
        try:
            frame = self.tablet.screen()
            # Pixels first, then the OCR check (the winter UI can defeat pixels alone).
            if self._navigator().state(frame) == 'chat':
                good = self.queue_screenshot('chat', frame)
                self.last_job_detail = ('Chat screenshot captured; OCR pending' if good
                                        else 'Chat screenshot queue unavailable')
            else:
                self.last_job_detail = 'Chat screen not verified after opening'
        finally:
            parked = self._navigator().recover_world(max_actions=5)
            self._recovery_done = parked
            if parked:
                self.journal.mark_run('__navigation', '')
            else:
                self.last_job_detail += '; could not return to World Map'
            good = good and parked
        return good

    def check_task_banner(self) -> bool:
        """Check the World Map notification instead of polling Task List."""
        from ron_control import DEFAULT_SCHEDULE
        control = getattr(self, 'control', None)
        schedules = control.setting('schedules', DEFAULT_SCHEDULE) if control else DEFAULT_SCHEDULE
        if not schedules.get('task_list', {}).get('enabled', True):
            return False
        now = time.monotonic()
        if now - self._last_task_banner_check < 5:
            return False
        self._last_task_banner_check = now
        from screen_state import (todo_notification_present, recognize_fast,
                                  task_red_dot_present)
        frame = self.tablet.screen()
        if recognize_fast(frame) != 'world':
            return False
        # Restrict pixel checks to a taught Task List control or an explicit
        # badge region. Other WoS buttons have red dots: never scan for ANY
        # red pixel on the World Map.
        task_conf = self.conf.get('screens', {}).get('task_list', {})
        region = task_conf.get('red_dot_region')
        if region is None:
            control = self.conf.get('calibration', {}).get('buttons', {}).get('utc_clock', {})
            rect = control.get('rect') if isinstance(control, dict) else None
            if (isinstance(rect, list) and len(rect) == 4 and
                    all(isinstance(x, (int, float)) for x in rect)):
                x, y, w, h = rect
                # A small strip at the button's upper-right; deliberately
                # exclude the separate red avatar/mail notification icons.
                region = [x + .72*w, max(0., y-.10*h),
                          min(.28*w + .20*w, 1.-(x+.72*w)), .90*h]
        dot = task_red_dot_present(frame, region)
        fresh_dot = dot and not self._task_dot_visible
        self._task_dot_visible = dot
        # The banner can remain visible for minutes; an unchanged banner is
        # not another new task. Edge-trigger both signals, then share one
        # durable debounce key so they cannot duplicate the same check.
        text = ocr_image(frame, [0, 0, frame.width, round(frame.height * .30)],
                         11, scale=1.0)
        banner = todo_notification_present(text)
        fresh_banner = banner and not self._task_banner_visible
        self._task_banner_visible = banner
        if not (fresh_dot or fresh_banner):
            return False
        bucket = int(time.time()) // 600
        key = f'task_indicator_{bucket}'
        if self.journal.run_key('__task_banner') == key:
            return False
        # Persist the trigger before touching the tablet, so a restart will
        # never spam repeated Task List openings for the same notification.
        self.journal.mark_run('__task_banner', key)
        return self.scheduled('task_list', datetime.now(timezone.utc).isoformat())

    def send_chat(self, text: str) -> tuple[str,str]:
        """Generic delivery of one authorised Railway message; never choose words.

        A send is single-attempt. Any possible send with missing confirmation is
        UNCERTAIN and is not replayed automatically after a crash or restart.
        """
        if not isinstance(text,str) or not re.fullmatch(r'[A-Za-z0-9 .,!?@#:/()_+=-]{1,180}',text):
            return 'failed','WoS chat text contains unsupported characters or exceeds 180 characters'
        profile=self.profile('chat')
        if not profile.get('input_tap') or not profile.get('send_tap'):
            return 'failed','Chat input/send buttons need calibration in the Pi dashboard'
        if not self._navigator().recover_chat(max_actions=5):
            return 'failed','Unable to verify Alliance Chat screen for sending'
        try:
            if self._navigator().state(self.tablet.screen())!='chat':
                return 'failed','Chat screen verification failed; no message typed'
            self._tap(profile['input_tap'])
            self._pause(.6)
            self.tablet.enter_text(text)
            self._pause(.7)
            self._tap(profile['send_tap'])
            self._pause(1.2)
            # OCR may be imperfect. Never call a send confirmed without seeing it.
            raw=self.read('chat')
            result=('completed','Sent; visible in Alliance Chat') if text.casefold() in raw.casefold() else (
                'uncertain','Tapped Send but could not verify the posted message; not retrying')
            return result
        except Exception as exc:
            LOG.exception('Chat send uncertain; refusing automatic retry')
            return 'uncertain',f'Chat send may have happened: {type(exc).__name__}'
        finally:
            try:
                self._navigator().recover_world(max_actions=5)
            except Exception:
                LOG.exception('Return to World Map after chat send failed')

    def process_jobs(self) -> None:
        """Legacy direct endpoints were retired. HotBotLink owns the queue.

        Kept as a no-op for callers of previous Pi integrations; all messages
        now travel through authenticated /ron/control and /ron/sync.
        """
        return None

    def _receipt(self, ident: str, status: str) -> None:
        try:
            self.client.request("POST", "/ron/receipts", {"id": ident, "status": status})
        except (URLError, HTTPError, OSError, ValueError) as exc:
            LOG.warning("Receipt %s not delivered: %s", ident, exc)

    def tick(self) -> None:
        if not self.recover_navigation():
            return
        now = datetime.now(timezone.utc)
        self.check_schedule(now)
        if not self.recover_navigation():
            return
        self.check_help(now)
        if not self.recover_navigation():
            return
        self.check_task_banner()
        if not self.recover_navigation():
            return
        # The World Map chat strip is read constantly by the fast watcher. The
        # full Alliance Chat is still opened about every 5 minutes (random 4-6),
        # then Ron goes straight back to the World Map.
        self.capture_chat()
        self.flush()
        try:
            self.process_jobs()
        except (URLError, HTTPError, OSError, ValueError) as exc:
            LOG.warning('Unable to check queued messages: %s', exc)


def main() -> None:
    parser = argparse.ArgumentParser(description="Ron Burgundy WoS tablet agent")
    parser.add_argument("mode", choices=("doctor", "capture", "run"))
    parser.add_argument("--config", type=Path, default=BASE_DIR / "config.json")
    parser.add_argument("--name", choices=("chat", "calendar", "task_list", "mail", "help"), default="chat")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    conf = load_config(args.config)
    tablet = Tablet(conf.get("adb_prefix", ["adb"]))
    if args.mode == "doctor":
        print(tablet.adb("devices", "-l", capture=True).decode("utf-8", "replace"))
        print("Bridge configured:", bool(conf.get("bridge_url") and conf.get("bridge_token")))
        print("Automatic game posting:", bool(conf.get("post_enabled")))
        print("Alliance Help enabled:", bool(conf.get("help", {}).get("enabled")))
        return
    if args.mode == "capture":
        target = Path(conf.get("data_dir", str(BASE_DIR / "state"))) / "captures"
        target.mkdir(parents=True, exist_ok=True)
        image = tablet.screen()
        screenshot = target / (args.name + ".png")
        image.save(screenshot)
        profile = conf.get("screens", {}).get(args.name, {})
        result = ocr_image(image, profile.get("crop"), profile.get("psm", 11))
        (target / (args.name + ".txt")).write_text(result, encoding="utf-8")
        print(f"Screen: {image.width}x{image.height}; image: {screenshot}; text: {target / (args.name + '.txt')}")
        print(result[:3500])
        return
    journal = Journal(Path(conf.get("data_dir", str(BASE_DIR / "state"))) / "ron.sqlite3")
    client = BridgeClient(conf.get("bridge_url", ""), conf.get("bridge_token", ""))
    agent = Agent(conf, journal, tablet, client)
    try:
        while True:
            started = time.monotonic()
            try:
                agent.tick()
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired, ValueError, OSError) as exc:
                LOG.exception("Tablet/OCR check failed: %s", exc)
            time.sleep(max(1.0, conf["poll_seconds"] - (time.monotonic() - started)))
    except KeyboardInterrupt:
        pass
    finally:
        journal.close()


if __name__ == "__main__":
    main()
