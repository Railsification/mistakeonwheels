# tools/ron_burgundy/dashboard.py
from __future__ import annotations

__version__ = "2.15.1"

import base64
import copy
import hashlib
import queue
import socket
import hmac
import json
import logging
import shutil
import re
import zipfile
import os
import secrets
import subprocess
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from PIL import Image, ImageChops, ImageStat, ImageOps
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from pi_agent import Agent, BridgeClient, Journal, ScanPreempted, Tablet, load_config, ocr_image
from calibration import BUTTONS, ROUTES, save_button, button_center, add_icon, validate_route
from ron_control import ControlStore, HotBotLink, DEFAULT_SCHEDULE

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = Path(os.environ.get("RON_CONFIG", "/etc/ron-burgundy/config.json"))
KEY_PATH = Path(os.environ.get("RON_KEY", "/etc/ron-burgundy/dashboard.key"))
LOG = logging.getLogger("ron-local")
HUMAN_DEFAULTS = {
    "tap_jitter_px": 6, "wait_jitter_seconds": 1.0, "schedule_jitter_seconds": 120,
    "reaction_min_seconds": 1.5, "reaction_max_seconds": 5.0,
    "tap_hold_ms_min": 45, "tap_hold_ms_max": 130,
}
ROUTE_NAMES = {
    "foundry.open", "foundry.return", "canyon.open", "canyon.return",
    "notice.open", "notice.return", "personal.open", "personal.return",
    "calendar.open", "calendar.return", "calendar.scroll.steps",
    "mail.open", "mail.return", "task_list.open", "task_list.return",
    "chat.recover", "help.open", "help.return",
}
CROP_NAMES = {"chat", "calendar", "mail", "task_list"}
POINT_NAMES = {
    "mail.alliance.tab", "mail.system.tab", "mail.alliance.row", "mail.system.row",
    "calendar.detail.0", "calendar.detail.1", "calendar.detail.2", "calendar.detail.3",
    "calendar.detail.4", "calendar.detail.5", "calendar.detail.6", "calendar.detail.7",
    "chat.input", "chat.send",
}


def lan_dashboard_url(port: int = 8765) -> str | None:
    """http://<this Pi's LAN address>:<port>/?token=<key>, for the Discord !ron dashboard command.

    The address is found without sending any packet. The link only works from the
    same home network; the key is shown to Discord officers privately and is never
    stored by HotBot.
    """
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(('192.0.2.1', 9))
            address = probe.getsockname()[0]
        finally:
            probe.close()
        key = key_or_create()
    except OSError:
        return None
    if not re.fullmatch(r'\d{1,3}(?:\.\d{1,3}){3}', address) or address.startswith('127.'):
        return None
    return f'http://{address}:{port}/?token={key}'


def pi_release() -> str:
    """The installed release tag (e.g. ron-pi-v2.14.0), written by install.sh."""
    for place in (Path(__file__).resolve().parent / '.release-tag',
                  Path('/opt/ron-burgundy/current/.release-tag')):
        try:
            tag = place.read_text(encoding='utf-8').strip()
        except OSError:
            continue
        if re.fullmatch(r'ron-pi-v\d+\.\d+\.\d+', tag):
            return tag
    return ''


def parsed_utc_text(value):
    """Aware UTC datetime from an ISO string, else None."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        stamp = datetime.fromisoformat(value.strip().replace('Z', '+00:00'))
    except ValueError:
        return None
    return stamp.astimezone(timezone.utc) if stamp.tzinfo else None


def route_contains_target(route):
    return any("target" in step for step in route)

def save_atomic(path: Path, content: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(content, encoding="utf-8")
    os.replace(temp, path)


def key_or_create() -> str:
    KEY_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not KEY_PATH.exists():
        fd = os.open(KEY_PATH, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_urlsafe(24))
    return KEY_PATH.read_text(encoding="utf-8").strip()



def prune_survey_folders(root: Path, keep: int = 3) -> int:
    """Retain only the newest diagnostic surveys; never touch unrelated paths."""
    if not root.is_dir():
        return 0
    folders = sorted(p for p in root.iterdir()
                     if p.is_dir() and not p.is_symlink()
                     and re.fullmatch(r"\d{8}T\d{6}(?:\d{6})?Z", p.name))
    old = folders[:-max(1, keep)]
    for path in old:
        shutil.rmtree(path)
    return len(old)

class LocalController:
    def __init__(self, path: Path, tablet=None, journal=None):
        self.path = path
        self.conf = load_config(path)
        self.conf.setdefault("monitor_enabled", False)
        self.conf.setdefault("calibration", {"buttons": {}, "routes": {}, "calendar_icons": {}})
        self.tablet = tablet or Tablet(self.conf.get("adb_prefix", ["adb"]))
        timing = self.conf.setdefault("timing", {})
        for key, value in HUMAN_DEFAULTS.items():
            timing.setdefault(key, value)
        self.apply_human_settings()
        self.journal = journal or Journal(Path(self.conf["data_dir"]) / "ron.sqlite3")
        # Railway credentials are process environment only, never stored in dashboard JSON.
        # The Pi connects OUT to HotBot; HotBot cannot connect into the home network.
        self.conf["bridge_url"] = ""
        self.conf["bridge_token"] = ""
        self.conf["post_enabled"] = False
        self.control = ControlStore(Path(self.conf["data_dir"]) / "ron-control.sqlite3")
        self.link = HotBotLink(self.control, os.getenv('RON_BRIDGE_URL',''),os.getenv('RON_BRIDGE_TOKEN',''))
        self.agent = Agent(self.conf, self.journal, self.tablet, BridgeClient("", ""))
        self.agent.help_hook = self.navigation_help_hook
        self._last_nav_help = 0.0
        self._preempt = threading.Event()
        self._preemptible = False
        self._last_preempt_peek = 0.0
        self._last_preempt_set = 0.0
        self.tablet.preempt_event = self._preempt
        self.agent.control = self.control
        self.lock = threading.RLock()
        self._last_capability_report = 0.0
        self.recording = ""
        self.steps: list[dict] = []
        self.error = ""
        self.last_chat = ""
        self.last_tick = "Never"
        self.last_image = b""
        self.last_ocr = ""
        self.last_capture_kind = "chat"
        self.paused_for_recording = False
        self.stop_flag = threading.Event()
        # One live World Map capture feeds Help and chat-preview detectors.
        # Image processing/OCR runs in other threads and cannot delay Help taps.
        self._preview_queue = queue.Queue(maxsize=2)
        self._preview_last_signature = None
        self._preview_last_queued = 0.0
        self._preview_last_seen = "Never"
        self._fast_scan_last_ms = None
        self._fast_scan_cycle_ms = None
        self._fast_scan_previous_start = None
        self._next_world_popup_probe = 0.0
        self.survey_report = None
        report_path = Path(self.conf["data_dir"]) / "last_survey.json"
        if report_path.exists():
            try:
                self.survey_report = json.loads(report_path.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                pass
        # A Pi restart in the middle of a survey must not display an old
        # successful result or leave an indefinite "running" label.
        if isinstance(self.survey_report, dict) and self.survey_report.get("status") == "running":
            self.survey_report.update(
                status="interrupted", success=False,
                error="Navigation check interrupted by dashboard/service restart",
                finished_utc=datetime.now(timezone.utc).isoformat(),
            )
            save_atomic(report_path, json.dumps(self.survey_report, indent=2))
        # Preserve the user's persisted monitoring preference on Pi restarts.
        # Navigation is checked against the live tablet before any scan action;
        # a failed survey is not permission to discard monitor_enabled.
        self.calibration_notes: list[str] = []
        try:
            self._restore_missing_calibration()
            self._backup_calibration()
        except Exception:  # Calibration safety nets must never stop the service.
            LOG.exception('Calibration backup/restore check failed; continuing')

    # ---- calibration safety net -------------------------------------------------
    CAL_BACKUP_KEEP = 20

    def _calibration_snapshot(self, conf=None) -> dict:
        conf = self.conf if conf is None else conf
        chat = (conf.get('screens', {}) or {}).get('chat', {}) or {}
        return copy.deepcopy({
            'chat': {k: chat.get(k) for k in ('input_tap', 'send_tap', 'crop', 'screen_marker', 'psm')
                     if chat.get(k) not in (None, '', [])},
            'help': {k: (conf.get('help', {}) or {}).get(k) for k in ('template', 'region', 'tap')
                     if (conf.get('help', {}) or {}).get(k)},
            'calibration': conf.get('calibration', {}) or {},
            'world_chat_region': (conf.get('world_chat_preview', {}) or {}).get('region'),
        })

    def _calibration_dir(self) -> Path:
        return Path(self.conf['data_dir']) / 'calibration-backups'

    def _backup_calibration(self) -> bool:
        """Keep timestamped copies of every distinct, non-empty calibration."""
        snapshot = self._calibration_snapshot()
        if not (snapshot['chat'] or snapshot['help'] or snapshot['calibration'].get('buttons')
                or snapshot['calibration'].get('routes') or snapshot['world_chat_region']):
            return False  # Never let an empty/wiped config push out good backups.
        text = json.dumps(snapshot, sort_keys=True, indent=1)
        digest = hashlib.sha256(text.encode()).hexdigest()[:16]
        folder = self._calibration_dir()
        folder.mkdir(parents=True, exist_ok=True)
        files = sorted(folder.glob('calibration-*.json'))
        if files and files[-1].stem.endswith(digest):
            return False
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        save_atomic(folder / f'calibration-{stamp}-{digest}.json', text + '\n')
        for old in sorted(folder.glob('calibration-*.json'))[:-self.CAL_BACKUP_KEEP]:
            old.unlink(missing_ok=True)
        return True

    def _calibration_sources(self) -> list[dict]:
        """Newest-first calibration snapshots, including older whole-config backups."""
        found = []
        folder = self._calibration_dir()
        for path in sorted(folder.glob('calibration-*.json'), reverse=True):
            try:
                found.append(json.loads(path.read_text(encoding='utf-8')))
            except (OSError, ValueError):
                continue
        data_dir = Path(self.conf['data_dir'])
        for path in sorted(data_dir.glob('config-before-*.json'), reverse=True):
            try:
                found.append(self._calibration_snapshot(json.loads(path.read_text(encoding='utf-8'))))
            except (OSError, ValueError, AttributeError):
                continue
        return [item for item in found if isinstance(item, dict)]

    def _restore_missing_calibration(self) -> list[str]:
        """Fill ONLY missing calibration from the newest backup that has it.

        Existing saved values are never overwritten, and the Help on/off choice is
        never changed. Restores chat input/Send taps, Help icon template, taught
        buttons/routes/icons and the World Map chat-preview region.
        """
        notes: list[str] = []
        sources = self._calibration_sources()
        if not sources:
            return notes
        screens = self.conf.setdefault('screens', {})
        chat = screens.setdefault('chat', {})
        help_cfg = self.conf.setdefault('help', {})
        cal = self.conf.setdefault('calibration', {'buttons': {}, 'routes': {}, 'calendar_icons': {}})
        for key in ('buttons', 'routes', 'calendar_icons'):
            cal.setdefault(key, {})
        for source in sources:
            for key in ('input_tap', 'send_tap', 'crop', 'screen_marker'):
                value = (source.get('chat') or {}).get(key)
                if value not in (None, '', []) and chat.get(key) in (None, '', []):
                    chat[key] = value
                    notes.append(f'Restored saved chat {key.replace("_", " ")}')
            saved_help = source.get('help') or {}
            has_help = bool(help_cfg.get('template') and help_cfg.get('region') and help_cfg.get('tap'))
            if (not has_help and saved_help.get('template') and saved_help.get('region')
                    and saved_help.get('tap') and Path(saved_help['template']).is_file()):
                help_cfg.update(template=saved_help['template'], region=saved_help['region'],
                                tap=saved_help['tap'])
                notes.append('Restored saved Help icon calibration')
            saved_cal = source.get('calibration') or {}
            for bucket in ('buttons', 'routes', 'calendar_icons'):
                for name, value in (saved_cal.get(bucket) or {}).items():
                    if name not in cal[bucket]:
                        cal[bucket][name] = value
                        notes.append(f'Restored taught {bucket[:-1].replace("_", " ")} {name}')
            region = source.get('world_chat_region')
            preview = self.conf.setdefault('world_chat_preview', {})
            if region and not preview.get('region'):
                preview['region'] = region
                notes.append('Restored World Map chat preview region')
        if notes:
            try:
                self.save()
            except ValueError:
                # A restored value that no longer validates must not block start-up.
                LOG.exception('Restored calibration failed validation; leaving it unsaved')
            LOG.warning('Calibration restored from backup: %s', '; '.join(notes[:12]))
        self.calibration_notes = notes[:12]
        return notes

    def save(self):
        # Never write bridge credentials to this JSON. Game posting remains off.
        persist = dict(self.conf)
        persist.update(bridge_url="", bridge_token="", post_enabled=False)
        # Validate prior to writing; this prevents corrupt configs.
        from pi_agent import validate_config
        validate_config(persist)
        save_atomic(self.path, json.dumps(persist, indent=2) + "\n")
        try:
            self._backup_calibration()
        except OSError:
            LOG.exception('Could not write calibration backup')

    def is_ready(self) -> bool:
        chat = self.conf["screens"]["chat"]
        # Built-in screen recognition can find Alliance Chat without first
        # running a survey or manually setting a crop/marker.
        return bool(isinstance(chat, dict) and not self.recording and
                    not (self.survey_report and self.survey_report.get("status") == "running"))

    def status(self):
        from features import describe_features
        with self.lock:
            counts = dict(self.journal.db.execute("SELECT kind, COUNT(*) FROM events GROUP BY kind").fetchall())
            return {
                "monitor": self.conf["monitor_enabled"], "recording": self.recording,
                "calibration": self.conf.get("calibration", {}),
                "modules": describe_features(),
                "hotbot_connected":bool(self.link.url and self.link.token),
                "rescue":bool(self.control.setting('rescue_enabled', False)),
                "release":pi_release(),
                "healer": {
                    "enabled":bool(self.conf.get("help",{}).get("enabled",False)),
                    "calibrated":bool(self.conf.get("help",{}).get("template")
                                       and self.conf.get("help",{}).get("tap")
                                       and self.conf.get("help",{}).get("region")),
                    "interval_seconds":self.conf.get("help",{}).get("interval_seconds",18),
                    "last_pressed_utc":self.journal.run_key("__help_last_pressed_utc"),
                    "last_action":self.journal.run_key("__help_last_action"),
                    "help_all_presses":int(self.journal.run_key("__help_press_count") or 0),
                    "fast_only":bool(self.conf.get('help',{}).get('fast_only',True)),
                    "target_interval_ms":int(self.conf.get('help',{}).get('fast_interval_ms',300)),
                    "measured_capture_and_check_ms":self._fast_scan_last_ms,
                    "measured_scan_cycle_ms":self._fast_scan_cycle_ms,
                },
                "world_chat_preview": {
                    "enabled":bool(self.conf.get('world_chat_preview',{}).get('enabled',True)),
                    "region":self.conf.get('world_chat_preview',{}).get('region'),
                    "queued":self._preview_queue.qsize(),
                    "last_seen":self._preview_last_seen,
                    "pending_ocr":self.journal.db.execute(
                        "SELECT COUNT(*) FROM pending_ocr WHERE kind='world_chat'").fetchone()[0],
                },
                "alerts":self.control.alert_list(),
                "reminder_plan":self.control.reminder_plan(),
                "check_schedules":self.control.setting('schedules',DEFAULT_SCHEDULE),
                "control_events":self.control.cache(100),
                "research":self.control.research_list(),
                "pending_hotbot":len(self.control.pending(20)),
                "calendar_schedule": self.journal.calendar_schedule(),
                "application_version": __version__,
                "release_tag": (ROOT / ".release-tag").read_text(encoding="utf-8").strip() if (ROOT / ".release-tag").exists() else "local-development",
                "automatic_updates": self._update_status(),
                "survey": self.survey_report,
                "calibration_notes": list(getattr(self, "calibration_notes", [])),
                "recent_jobs": self.control.recent_jobs(15),
                "timing": {k: self.conf.get("timing", {}).get(k) for k in HUMAN_DEFAULTS},
                "help_settings": {
                    "max_error": float(self.conf.get("help", {}).get("max_error", .12)),
                    "fast_interval_ms": int(self.conf.get("help", {}).get("fast_interval_ms", 300)),
                    "icon_taught": bool(self.conf.get("help", {}).get("template")),
                },
                "chat_send_ready": bool((self.conf.get("screens", {}).get("chat", {}) or {}).get("input_tap")
                                        and (self.conf.get("screens", {}).get("chat", {}) or {}).get("send_tap")),
                "help_page_verified": bool(self.journal.run_key('__help_page_verified_utc')),
                "help_reopen_ready": all(name in self.conf.get("calibration", {}).get("buttons", {})
                                         for name in ("alliance_button", "alliance_help_button")),
                "steps": self.steps, "error": self.error, "last_tick": self.last_tick,
                "chat_ready": self.is_ready(), "screens": self.conf["screens"],
                "counts": counts, "last_ocr": self.last_ocr[:8000],
                "events": [dict(id=x[0], kind=x[1], text=x[2][:1500], seen_utc=x[3]) for x in
                           self.journal.db.execute("SELECT id,kind,text,first_seen_utc FROM events ORDER BY rowid DESC LIMIT 25")],
            }

    def _update_status(self):
        policy = Path("/etc/ron-burgundy/update-policy.json")
        try:
            config = json.loads(policy.read_text(encoding="utf-8"))
            active = subprocess.run(['systemctl', 'is-enabled', 'ron-burgundy-update.timer'],
                                    capture_output=True, text=True, timeout=3).stdout.strip() == 'enabled'
            return {'enabled': bool(config.get('auto_apply')) and active,
                    'source': 'GitHub Releases (checks published approved releases)',
                    'ready': active}
        except (OSError, ValueError):
            return {"enabled": False, "source": "GitHub Releases", "ready": False}

    def capture(self, kind="chat") -> bytes:
        with self.lock:
            image = self.tablet.screen()
            buff = BytesIO()
            image.save(buff, format="PNG")
            raw = buff.getvalue()
            self.last_image = raw
            self.last_capture_kind = kind
            profile = self.conf["screens"].get(kind, {})
            self.last_ocr = ocr_image(image, profile.get("crop"), profile.get("psm", 11))
            return raw

    def frame(self) -> bytes:
        """Fast screenshot without OCR, used by guided calibration."""
        with self.lock:
            image = self.tablet.screen()
            buffer = BytesIO()
            image.save(buffer, format="PNG", compress_level=1)
            return buffer.getvalue()

    def teach_button(self, name: str, rect: list[int]):
        with self.lock:
            if self.conf["monitor_enabled"]:
                raise ValueError("Pause monitoring before teaching a button")
            im = self.tablet.screen()
            # The screenshot is freshly captured; monitor remains paused.
            entry = save_button(self.conf, name, rect, im.size)
            # The scheduled mail reader also uses a per-category tab tap.
            if name in ("alliance_mail_tab", "system_mail_tab"):
                tab_name = "alliance" if name == "alliance_mail_tab" else "system"
                for tab in self.conf["screens"]["mail"].get("tabs", []):
                    if tab.get("name") == tab_name:
                        tab["tap"] = button_center(self.conf, name, im.size)
            self.save()
            return entry

    def teach_icon(self, name: str, rect: list[int]):
        with self.lock:
            if self.conf["monitor_enabled"] or self.recording:
                raise ValueError("Pause monitoring and finish recording before teaching an event icon")
            im = self.tablet.screen()
            item = add_icon(self.conf, name, rect, im.size)
            icon_dir = Path(self.conf["data_dir"]) / "calibration-icons"
            icon_dir.mkdir(parents=True, exist_ok=True)
            import hashlib
            filename = hashlib.sha256(name.encode("utf-8")).hexdigest()[:24] + ".png"
            x, y, w, h = rect
            im.crop((x, y, x+w, y+h)).save(icon_dir / filename)
            item["template"] = str(icon_dir / filename)
            self.save()
            return item

    def tap_taught_button(self, name: str, *, record: bool):
        with self.lock:
            if self.conf["monitor_enabled"]:
                raise ValueError("Pause monitoring before manual control")
            if record and not self.recording:
                raise ValueError("Start recording a route first")
            center = button_center(self.conf, name, self.tablet.screen().size)
            self.tablet.tap(*center)
            if record:
                self.steps.append({"target": name, "wait": .35})
            time.sleep(.35)
            return center

    def copy_foundry_to_canyon(self):
        """Editable starting template; never marks Canyon as verified or active."""
        with self.lock:
            route_config = self.conf.setdefault("calibration", {}).setdefault("routes", {})
            if not route_config.get("foundry.open"):
                raise ValueError("Record Foundry navigation first")
            import copy
            route_config["canyon.open"] = copy.deepcopy(route_config["foundry.open"])
            if route_config.get("foundry.return"):
                route_config["canyon.return"] = copy.deepcopy(route_config["foundry.return"])
            self.conf["calibration"]["canyon_template_only"] = True
            self.save()

    def run_action(self, step: dict, *, record: bool):
        with self.lock:
            if self.conf["monitor_enabled"]:
                self.conf["monitor_enabled"] = False
                self.save()
            if not isinstance(step, dict):
                raise ValueError("Invalid action")
            from pi_agent import validate_steps
            validate_steps([step], "action")
            if record and not self.recording:
                raise ValueError("Start recording a route first")
            # Run exact coordinates while calibrating; runtime jitter is applied by Agent.
            if "tap" in step:
                x, y = step["tap"]
                self.tablet.tap(x, y)
            elif step.get("back") is True:
                self.tablet.back()
            elif "swipe" in step:
                self.tablet.swipe(*step["swipe"], duration_ms=int(step.get("duration_ms", 650)))
            if record:
                self.steps.append(step)
            time.sleep(min(2, max(.35, float(step.get("wait", .7)))))
            self.last_image = b""

    def begin_route(self, name: str):
        if name not in ROUTE_NAMES:
            raise ValueError("Unknown route")
        with self.lock:
            self.conf["monitor_enabled"] = False
            self.recording = name
            self.steps = []
            self.save()

    def finish_route(self):
        with self.lock:
            if not self.recording or not self.steps:
                raise ValueError("No actions recorded")
            name = self.recording
            if name in ("foundry.open", "foundry.return", "canyon.open", "canyon.return", "notice.open", "notice.return", "personal.open", "personal.return"):
                validate_route(name, self.steps, self.conf)
                self.conf["calibration"].setdefault("routes", {})[name] = list(self.steps)
            elif name == "calendar.scroll.steps":
                if not all("swipe" in x for x in self.steps):
                    raise ValueError("Calendar scroll route must contain only swipes")
                self.conf["screens"]["calendar"]["scroll"]["steps"] = list(self.steps)
            else:
                screen, route = name.split(".")
                target = self.conf["help"] if screen == "help" else self.conf["screens"][screen]
                target[route] = list(self.steps)
            self.save()
            self.recording = ""
            self.steps = []

    def set_crop(self, kind: str, crop: list[int]):
        if kind not in CROP_NAMES:
            raise ValueError("Unknown screen")
        if not isinstance(crop, list) or len(crop) != 4 or any(type(x) is not int for x in crop):
            raise ValueError("Crop must be four integer pixels")
        if crop[0] < 0 or crop[1] < 0 or crop[2] < 50 or crop[3] < 50:
            raise ValueError("Invalid crop")
        with self.lock:
            image = self.tablet.screen()
            if crop[0] + crop[2] > image.width or crop[1] + crop[3] > image.height:
                raise ValueError("Crop is outside tablet screen")
            self.conf["screens"][kind]["crop"] = crop
            self.save()

    def set_marker(self, kind: str, value: str):
        if kind not in CROP_NAMES or not isinstance(value, str) or not (2 <= len(value.strip()) <= 40):
            raise ValueError("Marker must be 2–40 characters")
        with self.lock:
            self.conf["screens"][kind]["screen_marker"] = value.strip()
            if kind in ("calendar", "task_list"):
                self.conf["screens"][kind]["markers"] = [value.strip()]
            self.save()

    def set_point(self, kind: str, coords: list[int]):
        if kind not in POINT_NAMES or not isinstance(coords, list) or len(coords) != 2 or any(type(v) is not int or v < 0 for v in coords):
            raise ValueError("Invalid point")
        with self.lock:
            if kind in ('chat.input','chat.send'):
                from pi_agent import validate_position
                validate_position(coords,kind)
                image=self.tablet.screen()
                if coords[0]>=image.width or coords[1]>=image.height:
                    raise ValueError('Chat point is outside the tablet screen')
                self.conf['screens']['chat']['input_tap' if kind=='chat.input' else 'send_tap']=coords
            elif kind.startswith("calendar.detail."):
                page = int(kind.rsplit(".", 1)[1])
                profiles = self.conf["screens"]["calendar"].setdefault("detail_points_by_page", [])
                while len(profiles) <= page:
                    profiles.append([])
                if len(profiles[page]) >= 15:
                    raise ValueError("At most 15 event details per calendar page")
                profiles[page].append(coords)
            else:
                _, tab, mode = kind.split(".")
                entry = next(x for x in self.conf["screens"]["mail"]["tabs"] if x["name"] == tab)
                if mode == "tab":
                    entry["tap"] = coords
                else:
                    if len(entry["message_taps"]) >= 8:
                        raise ValueError("At most eight message rows")
                    entry["message_taps"].append(coords)
            self.save()

    def set_mail_detail_marker(self, category: str, marker: str):
        if category not in ("alliance", "system") or not isinstance(marker, str) or not (2 <= len(marker.strip()) <= 60):
            raise ValueError("Invalid mail detail marker")
        with self.lock:
            entry = next(x for x in self.conf["screens"]["mail"]["tabs"] if x["name"] == category)
            entry["detail_markers"] = [marker.strip()]
            self.save()

    def save_help_template(self, crop: list[int]):
        if not isinstance(crop, list) or len(crop) != 4 or any(type(x) is not int for x in crop):
            raise ValueError("Help icon region must contain four integer pixels")
        with self.lock:
            image = self.tablet.screen()
            x, y, w, h = crop
            if min(x,y) < 0 or w < 15 or h < 15 or x+w > image.width or y+h > image.height:
                raise ValueError("Help icon rectangle invalid")
            target = Path(self.conf["data_dir"]) / "alliance_help_template.png"
            target.parent.mkdir(parents=True, exist_ok=True)
            image.crop((x,y,x+w,y+h)).save(target)
            # Keep the Help All switch as it was; re-teaching the icon must not silently turn it off.
            self.conf["help"].update(region=crop,tap=[x+w//2,y+h//2],template=str(target))
            self.save()

    def set_world_chat_region(self, crop: list[int]):
        """Save the bottom World Map chat-preview rectangle using live pixels."""
        if (not isinstance(crop, list) or len(crop) != 4 or
                any(type(v) is not int for v in crop)):
            raise ValueError("World chat crop must contain four integers")
        with self.lock:
            image = self.tablet.screen()
            x, y, w, h = crop
            if (min(x, y) < 0 or w < 35 or h < 20 or
                    x + w > image.width or y + h > image.height):
                raise ValueError("World chat rectangle outside current tablet screen")
            self.conf.setdefault('world_chat_preview', {})['region'] = crop
            self._preview_last_signature = None
            self.save()

    def set_rescue(self, enabled: bool):
        """Rescue mode lives in HotBot (also `!ron rescue on/off`); tell it, show it here."""
        if type(enabled) is not bool:
            raise ValueError("enabled must be boolean")
        self.control.put_setting('rescue_enabled', enabled)
        self.control.queue('rescue', {'enabled': enabled, 'source': 'dashboard'},
                           'rescue_' + str(int(time.time() * 1000)))

    def set_world_chat_enabled(self, enabled: bool):
        if type(enabled) is not bool:
            raise ValueError("enabled must be boolean")
        with self.lock:
            self.conf.setdefault('world_chat_preview', {})['enabled'] = enabled
            self.save()

    def set_help_enabled(self, enabled: bool, marker: str, *, remote: bool = False):
        if type(enabled) is not bool:
            raise ValueError("enabled must be boolean")
        with self.lock:
            cfg = self.conf["help"]
            # A remote (Discord / officer-armed WoS chat) request cannot be refused
            # for "the Help page is not open right now": the Pi opens it itself when
            # the Alliance/Help buttons have been taught, otherwise it says so.
            if (enabled and not remote
                    and (not cfg.get("template") or not cfg.get("region") or not cfg.get("tap"))):
                from healer import help_all_target
                if help_all_target(self.tablet.screen()) is None:
                    raise ValueError("Show the green Help All button or capture an active World Map Help icon first")
            if enabled:
                cfg['fast_only'] = True
                cfg.setdefault('fast_interval_ms', 300)
            # Existing installations retain the old 600-second placeholder.
            # Enabling the new World Map healer migrates only that value;
            # deliberate customised intervals are preserved.
            if enabled and int(cfg.get("interval_seconds", 600)) == 600:
                cfg["interval_seconds"] = 18
            cfg["enabled"] = enabled
            cfg["screen_marker"] = marker.strip() if isinstance(marker,str) else ""
            self.save()

    def automatic_survey(self):
        """Survey the live WoS UI, saving raw evidence; no game messages sent."""
        from survey import Survey
        with self.lock:
            if self.recording:
                raise ValueError("Cancel manual route recording before automatic check")
            if isinstance(self.survey_report, dict) and self.survey_report.get("processing_readings"):
                raise ValueError("Previous screenshots are still being processed; wait for OCR to finish")
            monitor_was_enabled = bool(self.conf.get("monitor_enabled", False))
            # Suspend only in memory. If the Pi restarts during a survey, the
            # persisted preference remains enabled and the monitor self-recovers.
            self.conf["monitor_enabled"] = False
            base = Path(self.conf["data_dir"])
            now = datetime.now(timezone.utc)
            run_id = now.strftime("%Y%m%dT%H%M%S%fZ")
            folder = base / "surveys" / run_id
            # Clear the previous result immediately and persist the new run ID.
            # If restarted while the tablet is being navigated, recovery will
            # report an interrupted check, never the previous run's success.
            self.survey_report = {
                "run_id": run_id, "status": "running", "started_utc": now.isoformat(),
                "success": False, "error": "", "last_screen": "pending",
            }
            save_atomic(base / "last_survey.json", json.dumps(self.survey_report, indent=2))
            try:
                if not self.agent._navigator().recover_world(max_actions=5):
                    raise RuntimeError('Could not verify the World Map before automatic survey')
                outcome = Survey(self.tablet, folder, calibration=self.conf.get('calibration', {})).run()
            except Exception as exc:
                LOG.exception("Navigation check failed unexpectedly")
                outcome = dict(self.survey_report)
                outcome.update(success=False, error=f"Unexpected check error: {exc}", last_screen="unknown")
            outcome.update(
                run_id=run_id, status="passed" if outcome["success"] else "stopped",
                started_utc=self.survey_report["started_utc"],
                finished_utc=datetime.now(timezone.utc).isoformat(),
            )
            folder.mkdir(parents=True, exist_ok=True)
            # Screenshots are only diagnostic evidence; avoid unbounded Pi usage.
            prune_survey_folders(base / "surveys", keep=3)
            self.survey_report = outcome
            save_atomic(base / "last_survey.json", json.dumps(outcome, indent=2))
            if outcome["success"]:
                # Only adopt routes after every transition was actually recognised.
                conf = self.conf
                for path, route in outcome["verified_routes"].items():
                    kind, field = path.split(".")
                    # Preserve manually taught routes when a survey uses generic defaults.
                    if not conf["screens"][kind].get(field) or route_contains_target(route):
                        conf["screens"][kind][field] = route
                w, h = outcome["screen_size"]
                conf["screens"]["chat"]["crop"] = [0, 0, w, h]
                conf["screens"]["chat"]["screen_marker"] = "Tap to enter"
                conf["screens"]["calendar"]["crop"] = None
                conf["screens"]["calendar"]["markers"] = ["UTC Time"]
                conf["screens"]["mail"]["crop"] = None
                conf["screens"]["mail"]["screen_marker"] = "Mail"
                conf["screens"]["task_list"]["crop"] = None
                conf["screens"]["task_list"]["markers"] = ["Task List"]
                # Read each mail tab overview; do not open unknown rows, claim or delete.
                existing_tabs = conf["screens"]["mail"].get("tabs", [])
                for category, frac, target in (("alliance", .33, "alliance_mail_tab"),
                                               ("system", .50, "system_mail_tab")):
                    old = next((tab for tab in existing_tabs if tab.get("name") == category), None)
                    if old is None:
                        old = {"name": category, "tap": None, "message_taps": [],
                               "detail_markers": [], "detail_return": [{"back": True, "wait": 1.1}]}
                        existing_tabs.append(old)
                    if target in conf.get("calibration", {}).get("buttons", {}):
                        old["tap"] = button_center(conf, target, (w, h))
                    elif old.get("tap") is None:
                        old["tap"] = [round(w*frac), round(h*.085)]
                conf["screens"]["mail"]["tabs"] = existing_tabs
                # Use quicker, overlapping swipes for calendar reading. Respect
                # separately calibrated routes rather than overwriting them.
                scrolling = conf["screens"]["calendar"].setdefault("scroll", {})
                steps = scrolling.get("steps", [])
                is_old_default = (len(steps) == 1 and (
                    (steps[0].get("duration_ms", 650) >= 620 and
                     steps[0].get("wait", 1.5) >= 1.4) or
                    (steps[0].get("swipe") == [round(w*.50), round(h*.755), round(w*.50), round(h*.330)]
                     and steps[0].get("duration_ms", 650) >= 380
                     and steps[0].get("wait", 1.5) >= .7)
                ))
                previous_speed = (len(steps) == 1 and steps[0].get("duration_ms",650) in (300,380,650)
                                  and len(steps[0].get("swipe",[]))==4
                                  and abs(steps[0]["swipe"][1]/h-.755)<.04)
                if not steps or is_old_default or previous_speed:
                    scrolling["steps"] = [{"swipe": [round(w*.53), round(h*.72), round(w*.53), round(h*.47)],
                                            "duration_ms": 260, "wait": 0.20}]
                    scrolling["max_pages"] = 16
            # A manual survey also returns the tablet to its World Map idle state.
        try:
            self.agent._navigator().recover_world(max_actions=5)
        except Exception:
            LOG.exception('Could not return to World Map after survey')
        # The tablet can be released immediately. OCR runs in a separate
            # thread exclusively against screenshots already captured on disk.
            # A persisted pending marker allows interrupted processing to
            # resume automatically after a service restart.
            outcome["processing_readings"] = True
            save_atomic(folder / "report.json", json.dumps(outcome, indent=2))
            save_atomic(base / "last_survey.json", json.dumps(outcome, indent=2))
            self.survey_report = outcome
            self.conf["monitor_enabled"] = monitor_was_enabled
            self.agent._recovery_done = False  # reverify World Map on next monitor cycle
            self.save()
            threading.Thread(target=self._process_survey_evidence,
                             args=(folder, run_id), name="ron-offline-ocr", daemon=True).start()
            return outcome

    def _process_survey_evidence(self, folder: Path, run_id: str) -> None:
        """Offline OCR; persists data without holding the tablet navigation lock."""
        from survey import Survey
        from pi_agent import fingerprint
        report_file = folder / "report.json"
        try:
            payload = json.loads(report_file.read_text(encoding="utf-8"))
            readings = Survey.process_evidence(folder, payload.get("observations", []))
            schedule = Survey.process_calendar_schedule(folder, payload.get("observations", []))
            saved = 0
            with self.lock:
                from pi_agent import extract_chat_lines
                for item in readings:
                    kind, value = item["kind"], item["text"]
                    day = datetime.fromisoformat(item["read_utc"]).strftime("%Y-%m-%d")
                    stamp = "persistent" if kind in ("mail", "chat") else day
                    if kind == "chat":
                        # Match the normal monitor's per-message IDs, so a
                        # check and a live scan cannot double-save chat lines.
                        for line in extract_chat_lines(value):
                            saved += int(self.journal.remember(fingerprint("chat", line, stamp), "chat", line))
                    else:
                        saved += int(self.journal.remember(fingerprint(kind, value, stamp), kind, value))
                schedule_saved=sum(int(self.journal.save_calendar_event(e)) for e in schedule)
                self.control.observe(schedule)
                payload["calendar_events_found"]=len(schedule)
                payload["calendar_events_confirmed"]=sum(e["status"]=="times_from_popup" for e in schedule)
                payload["calendar_events_saved"]=schedule_saved
                payload["readings"] = readings
                payload["readings_saved"] = saved
                payload["processing_readings"] = False
                payload["processed_utc"] = datetime.now(timezone.utc).isoformat()
                save_atomic(report_file, json.dumps(payload, indent=2))
                if isinstance(self.survey_report, dict) and self.survey_report.get("run_id") == run_id:
                    self.survey_report = payload
                    save_atomic(Path(self.conf["data_dir"]) / "last_survey.json", json.dumps(payload, indent=2))
        except Exception as exc:
            LOG.exception("Offline OCR failed")
            with self.lock:
                if isinstance(self.survey_report, dict) and self.survey_report.get("run_id") == run_id:
                    self.survey_report["processing_readings"] = False
                    self.survey_report["processing_error"] = str(exc)
                    save_atomic(Path(self.conf["data_dir"]) / "last_survey.json", json.dumps(self.survey_report, indent=2))

    def survey_zip(self) -> bytes:
        base = Path(self.conf["data_dir"]) / "surveys"
        if not self.survey_report:
            raise ValueError("Run the automatic navigation check first")
        # Prefer the latest saved survey folder; do not accept user-provided paths.
        folders = sorted([p for p in base.iterdir() if p.is_dir() and not p.is_symlink()]) if base.exists() else []
        if not folders:
            raise ValueError("Survey screenshots unavailable")
        run_id = self.survey_report.get("run_id")
        if self.survey_report.get("status") == "running":
            raise ValueError("This navigation check is still running")
        # Never offer a previous run's screenshots under a new run's result.
        folder = base / run_id if run_id else folders[-1]
        if not folder.is_dir() or folder.is_symlink() or folder not in folders:
            raise ValueError("Screenshots for this navigation check are unavailable")
        buffer = BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(folder.iterdir()):
                if path.is_file() and path.suffix in (".png", ".txt", ".json"):
                    archive.write(path, path.name)
        return buffer.getvalue()

    def offline_ocr_loop(self):
        """Decode persisted capture jobs; no ADB calls or screen interaction."""
        from readings import extract_readings
        from pi_agent import fingerprint, extract_chat_lines, split_chat_messages
        from PIL import Image
        while not self.stop_flag.is_set():
            with self.lock:
                job = self.journal.queued_ocr()
            if not job:
                self.stop_flag.wait(.75)
                continue
            ident, kind, category, file_path, observed, attempts = job
            pending_root = (Path(self.conf["data_dir"]) / "ocr-pending").resolve()
            path = Path(file_path).resolve()
            if path.parent != pending_root or path.suffix != ".png":
                # Queue values must never allow arbitrary file reads/deletes.
                with self.lock:
                    self.journal.finish_ocr(ident)
                self._finalize_processed_jobs()
                continue
            try:
                with Image.open(path) as image:
                    w,h=image.size
                    if kind=="world_chat":
                        crop=None  # Already cropped to the World Map preview
                    elif kind=="chat":
                        crop=[round(w*.04),round(h*.19),round(w*.92),round(h*.73)]
                    elif kind=="calendar":
                        crop=[round(w*.04),round(h*.19),round(w*.92),round(h*.75)]
                    elif kind=="task_list":
                        crop=[round(w*.04),round(h*.21),round(w*.92),round(h*.70)]
                    elif kind=="mail":
                        crop=[round(w*.04),round(h*.10),round(w*.92),round(h*.80)]
                    elif kind in ("notice", "personal_message"):
                        crop=[round(w*.04),round(h*.09),round(w*.92),round(h*.78)]
                    elif kind=="calendar_detail":
                        crop=[round(w*.06),round(h*.12),round(w*.89),round(h*.78)]
                    else:
                        raise ValueError("Unknown queued OCR kind")
                    text=ocr_image(image,crop,6 if kind=='world_chat' else 11,
                                   scale=2.0 if kind=='world_chat' else 1.5)
                    event_records=[]
                    if kind in ("calendar","calendar_detail"):
                        from calendar_events import inspect_page, names_from_page, build_entry
                        if kind=="calendar":
                            candidates=inspect_page(image, observed_utc=observed)
                            seen_names={bar['title'].casefold() for bar in candidates if bar['title']}
                            candidates += [n for n in names_from_page(image,observed)
                                           if n['title'].casefold() not in seen_names]
                            event_records=[r for bar in candidates
                                           if (r:=build_entry(bar,observed_utc=observed))]
                        else:
                            hint=json.loads(category or '{}')
                            if isinstance(hint,dict):
                                rec=build_entry(hint,{'text':text},observed_utc=observed)
                                if rec:event_records=[rec]
                if kind=='task_list':
                    self.control.observe_text('task','Task List',text)
                elif kind=='mail':
                    self.control.observe_text('mail',('Alliance Mail' if category=='alliance' else 'System Mail'),text)
                elif kind in ('notice','personal_message'):
                    self.control.consider_plan_text('alliance_notice' if kind=='notice' else 'personal_message',text)
                when=datetime.fromisoformat(observed)
                label=("starting_screen" if kind=="chat" else
                       "calendar_page_1" if kind=="calendar" else
                       "task_list" if kind=="task_list" else
                       "mail_"+(category or "alliance"))
                state="mail" if kind=="mail" else "chat" if kind=="chat" else kind
                lines=[] if kind=="calendar_detail" else extract_readings(label,state,text,when)
                with self.lock:
                    for entry in event_records:
                        self.journal.save_calendar_event(entry)
                    self.control.observe(event_records)
                    if kind=='world_chat':
                        # Read-only: only !-prefixed preview messages are sent
                        # to the *existing* chat outbox; no in-game interaction.
                        # Other scan types use their unchanged processing.
                        candidates = [' '.join(line.split()) for line in text.splitlines()]
                        for message in candidates:
                            # WoS preview OCR may include a player name before
                            # the command. Pass only text starting at the leading
                            # exclamation mark, so HotBot's existing !ron parser
                            # receives the command it actually understands.
                            candidate = message.split(':', 1)[-1].strip()
                            if not candidate.startswith('!') or len(candidate) < 4:
                                continue
                            candidate = candidate[:250]
                            # A command typed again later must work again: dedupe per
                            # 5-minute window instead of forever (the strip shows the
                            # same line for many scans).
                            bucket = f'{when:%Y%m%d%H}{when.minute // 5}'
                            if self.journal.remember(
                                    fingerprint('chat',candidate,'win'+bucket), 'chat',candidate):
                                self.control.observe_chat(candidate,observed)
                    elif kind=="chat":
                        self.control.consider_plan_text('chat',text)
                        # Pi only transports text. Chat commands/replies are owned
                        # by the GitHub Discord cog, not by wos_commands.py.
                        # A player's name goes out with what they said, never on its own.
                        # Each line is still remembered by itself, as before, so chat
                        # already posted is not posted again.
                        for speaker, said in split_chat_messages(text):
                            # Existing Journal readings are already baseline;
                            # do not suddenly repost months of old chat.
                            fresh=[line for line in said if self.journal.remember(
                                fingerprint('chat',line,'persistent'),'chat',line)]
                            if not speaker:
                                for message in fresh:
                                    self.control.observe_chat(message,observed)
                                continue
                            for command in [line for line in fresh if line.startswith('!')]:
                                self.control.observe_chat(command,observed)   # typed commands go through as typed
                            words=' '.join(line for line in fresh if not line.startswith('!'))
                            if words:
                                self.control.observe_chat((speaker+': '+words)[:250],observed)
                    else:
                        for record in lines:
                            day=when.strftime("%Y-%m-%d")
                            stamp="persistent" if kind=="mail" else day
                            value=record["text"]
                            self.journal.remember(fingerprint(kind,value,stamp),kind,value)
                    self.journal.finish_ocr(ident)
                path.unlink(missing_ok=True)
            except Exception:
                LOG.exception("Failed processing queued %s screenshot",kind)
                with self.lock:
                    n=self.journal.retry_ocr(ident)
                    if n>=3:
                        self.journal.finish_ocr(ident)
                        # Retain no unbounded failed image archive.
                        path.unlink(missing_ok=True)
                self.stop_flag.wait(2.0)
            self._finalize_processed_jobs()

    def _job_pending_ocr(self, kind: str) -> int:
        """Only OCR relevant to this job can delay its completion.

        Continuous World Map preview frames must never block calendar or task
        results, or leave /ron status showing processing for ten minutes.
        """
        kinds = {
            'calendar': ('calendar', 'calendar_detail'),
            'mail': ('mail',), 'task_list': ('task_list',),
            'chat': ('chat',), 'notice': ('notice',),
            'personal': ('personal_message',),
        }.get(kind, ())
        if not kinds:
            return 0
        placeholders = ','.join('?' for _ in kinds)
        return int(self.journal.db.execute(
            f'SELECT COUNT(*) FROM pending_ocr WHERE kind IN ({placeholders})', kinds
        ).fetchone()[0])

    def _finalize_processed_jobs(self):
        """Acknowledge each job once its own pending OCR has finished."""
        with self.lock:
            for ident, kind, started in self.control.processing_jobs():
                if self._job_pending_ocr(kind):
                    continue
                if kind == 'calendar':
                    rows = self.control.cache(300)
                    verified = sum(1 for row in rows if (
                        row.get('status') == 'times_from_popup'
                        and row.get('time_evidence') == 'detail_popup'
                        and str(row.get('observed_utc', '')) >= str(started)))
                    if verified:
                        self.control.job_status(ident, 'completed',
                           f'Calendar OCR finished: {verified} verified event time(s)')
                    else:
                        self.control.job_status(ident, 'failed',
                           'Calendar OCR finished with 0 verified event times; inspect event-detail screenshots')
                else:
                    self.control.job_status(ident, 'completed',
                        f'{kind.replace("_", " ").title()} capture processed')

    def report_capabilities(self, force=False):
        now=time.monotonic()
        if not force and now-self._last_capability_report<120:return
        self._last_capability_report=now
        chat=self.conf.get('screens',{}).get('chat',{})
        ready=(isinstance(chat,dict) and bool(chat.get('input_tap'))
               and bool(chat.get('send_tap')))
        healer=self.conf.get('help',{})
        details={'chat_capture_enabled':True,
                 'chat_send_calibrated':ready,
                 'monitor_enabled':bool(self.conf.get('monitor_enabled',False)),
                 'healer_enabled':bool(healer.get('enabled',False)),
                 'healer_calibrated':bool(healer.get('template') and healer.get('tap') and healer.get('region')),
                 'healer_last_pressed_utc':self.journal.run_key('__help_last_pressed_utc'),
                 'pi_release':pi_release()}
        link = lan_dashboard_url(int(os.environ.get('RON_DASHBOARD_PORT', '8765') or 8765))
        if link:
            details['dashboard_url'] = link
        # The healer state is part of the id so a remote on/off change inside the
        # same two-minute window is still delivered (the outbox ignores repeats).
        self.control.queue('capabilities',details,
                           'capabilities_'+str(int(time.time()//120))+'_'+('1' if ready else '0')
                           +'_h'+('1' if details['healer_enabled'] else '0')
                           +'_'+re.sub(r'[^0-9]','',details['pi_release'] or '0'))

    def watch_world_chat_preview(self, frame):
        """Enqueue changed World Map chat preview crops without any OCR or taps.

        The default rectangle is a conservative estimate. The dashboard allows
        teaching its exact location on the real tablet without changing code.
        """
        cfg = self.conf.get('world_chat_preview', {})
        if not cfg.get('enabled', True):
            return False
        now = time.monotonic()
        interval = max(.2, min(5., float(cfg.get('interval_ms', 600)) / 1000))
        if now - self._preview_last_queued < interval:
            return False
        rect = cfg.get('region')
        if rect is None:
            rect = [round(frame.width * .045), round(frame.height * .875),
                    round(frame.width * .91), round(frame.height * .085)]
        if (not isinstance(rect, list) or len(rect) != 4 or
                any(not isinstance(v, int) for v in rect)):
            return False
        x, y, w, h = rect
        if min(x, y) < 0 or w < 35 or h < 20 or x+w > frame.width or y+h > frame.height:
            return False
        # Cheap downscaled comparison; don't OCR identical chat previews.
        cropped = frame.crop((x, y, x+w, y+h))
        sample = ImageOps.grayscale(cropped).resize((96, 24))
        prior = self._preview_last_signature
        if prior is not None:
            delta = ImageStat.Stat(ImageChops.difference(sample, prior)).mean[0]
            if delta < 0.025:
                return False
        try:
            self._preview_queue.put_nowait(cropped)
        except queue.Full:
            return False  # keep previous signature so change can be retried
        self._preview_last_signature = sample
        self._preview_last_queued = now
        self._preview_last_seen = datetime.now(timezone.utc).isoformat()
        return True

    def world_preview_capture_loop(self):
        """Save crops durably off the fast Help path, then offline OCR handles !."""
        while not self.stop_flag.is_set():
            try:
                frame = self._preview_queue.get(timeout=.5)
            except queue.Empty:
                continue
            try:
                with self.lock:
                    outstanding = self.journal.db.execute(
                        "SELECT COUNT(*) FROM pending_ocr WHERE kind='world_chat'").fetchone()[0]
                    if outstanding < 8:
                        self.agent.queue_screenshot('world_chat', frame)
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
                LOG.exception('Could not durably queue World Map chat preview')
            finally:
                self._preview_queue.task_done()

    def set_monitor(self, enabled: bool) -> str:
        """Turn the Monitor on/off without waiting for a long scan to release the lock.

        The in-memory flag changes immediately, so every loop stops starting new work;
        the config file is written as soon as the lock is free (retried in the
        background). A scan already in progress finishes its current step first.
        """
        if type(enabled) is not bool:
            raise ValueError('enabled must be boolean')
        if enabled and (self.recording or not self.is_ready()):
            raise ValueError('Finish route recording or the current survey before starting monitoring')
        self.conf['monitor_enabled'] = enabled
        if enabled:
            # First 40 s after Start: only Help and commands run, no background scans.
            self._scan_holdoff_until = time.monotonic() + 40.0

        def persist():
            for _ in range(120):
                if self.lock.acquire(timeout=1):
                    try:
                        self.save()
                    finally:
                        self.lock.release()
                    return
                if self.stop_flag.is_set():
                    return
            LOG.error('Could not save the Monitor setting; it will persist with the next config save')
        if self.lock.acquire(blocking=False):
            try:
                self.save()
            finally:
                self.lock.release()
        else:
            threading.Thread(target=persist, name='ron-save-monitor', daemon=True).start()
        try:
            self.report_capabilities(force=True)
        except (OSError, ValueError, RuntimeError):
            LOG.exception('Could not report Monitor change')
        return 'Monitor is ' + ('ON' if enabled else 'OFF')

    def handle_monitor_jobs(self):
        """Apply queued Discord Monitor on/off requests (works while the Monitor is off)."""
        for _ in range(3):
            row = self.control.next_monitor_job()
            if not row:
                return
            ident = row[0]
            payload = self.control.job_payload(ident)
            enabled = payload.get('enabled')
            expires = parsed_utc_text(payload.get('expires_utc'))
            if type(enabled) is not bool:
                self.control.job_status(ident, 'failed', 'Malformed Monitor request')
            elif expires is not None and datetime.now(timezone.utc) > expires:
                self.control.job_status(ident, 'failed', 'Monitor request expired before the Pi collected it')
            else:
                try:
                    self.control.job_status(ident, 'completed', self.set_monitor(enabled) + (
                        '. A scan already running finishes its current step first.' if not enabled else '.'))
                except ValueError as exc:
                    self.control.job_status(ident, 'failed', str(exc))

    def apply_help_control(self, payload: dict) -> tuple[bool, str]:
        """Handle a Discord/WoS-chat Help All on/off request. Caller holds the lock.

        This only changes the saved Help setting (persisted before it is reported)
        and, when turning ON, tries to bring the Help page up so the fast scanner
        has something to press. It never taps an unverified screen.
        """
        enabled = payload.get('enabled') if isinstance(payload, dict) else None
        expires = parsed_utc_text(payload.get('expires_utc') if isinstance(payload, dict) else None)
        if type(enabled) is not bool:
            return False, 'Malformed Help All request'
        if expires is not None and datetime.now(timezone.utc) > expires:
            return False, 'Help All request expired before the Pi collected it'
        current = bool(self.conf.get('help', {}).get('enabled', False))
        self.set_help_enabled(enabled, self.conf.get('help', {}).get('screen_marker', ''), remote=True)
        self.journal.mark_run('__help_last_action', 'Help All turned ' + ('ON' if enabled else 'OFF') + ' remotely')
        self.report_capabilities(force=True)
        if not enabled:
            note = 'Help All is OFF' + ('' if current else ' (it already was)')
            from healer import help_panel_visible
            try:
                if help_panel_visible(self.tablet.screen()):
                    self.leave_help_if_open()
                    note += '; back to the World Map'
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                pass
            return True, note
        note = self.ensure_help_panel()
        return True, 'Help All is ON. ' + note

    def help_all_press_target(self, frame):
        """Help All coordinate: auto-detected green button, else the taught button.

        NO cooldown: while the Help page is open Ron taps like a person
        hammering the button, several times a second, so a request is answered
        the instant it appears. Each tap lands on a slightly different spot
        (Tablet.tap jitter) at a slightly different moment (loop interval jitter).
        """
        from healer import help_all_target, help_panel_visible
        from calibration import button_center
        found = help_all_target(frame)
        if found:
            return found
        if not help_panel_visible(frame):
            return None
        try:
            return button_center(self.conf, 'help_all_button', frame.size)
        except ValueError:
            return None

    def navigation_help_hook(self, frame) -> bool:
        """Open Help and press Help All whenever navigation sees an active World Map Help icon.

        Called from NavigationEngine on the verified World Map, so Help requests
        are handled during every job and recovery, not just by the fast scanner.
        Acts whenever the monitor is on and the icon was taught. Caller holds
        the dashboard lock. Cooled down so a stuck icon cannot cause tap loops.
        """
        from healer import active_world_icon
        cfg = self.conf.get('help', {})
        # The World Map help pop-up (two shaking hands) is ALWAYS tapped when seen,
        # whatever the Help All switch says. Tapping it is the whole job.
        if not self.conf.get('monitor_enabled'):
            return False
        now = time.monotonic()
        if now - self._last_nav_help < 4:
            return False
        if not active_world_icon(frame, cfg):
            return False
        if not self.tap_help_popup(frame):
            return False
        self._last_nav_help = now
        return True

    def tap_help_popup(self, frame) -> bool:
        """Tap the World Map help pop-up (two shaking hands), never the same pixel twice.

        If the game answers by opening the Alliance Help page, Ron stays there only
        while Help All is ON; otherwise he backs straight out to the World Map.
        """
        from healer import green_ring_center
        cfg = self.conf.get('help', {})
        pos = green_ring_center(frame, cfg) or cfg.get('tap')
        if not (isinstance(pos, list) and len(pos) == 2):
            return False
        self.reaction_pause(.4)
        self.tablet.tap(*pos)
        self.journal.mark_run('__help_last_pressed_utc', datetime.now(timezone.utc).isoformat())
        self.journal.mark_run('__help_press_count', str(int(self.journal.run_key('__help_press_count') or 0) + 1))
        self.journal.mark_run('__help_last_action', 'Help pop-up tapped on the World Map')
        if not cfg.get('enabled'):
            time.sleep(.8)
            self.leave_help_if_open()
        return True

    def smash_help_all(self, frame, presses: int = 3) -> int:
        """Help All mode: hammer the big Help All button like a person, helps or not.

        Taps the auto-found green button, else the taught Help All button, a few
        times a second; each tap lands near, never exactly on, the same spot
        (Tablet.tap jitter) with a slightly different gap.
        """
        import random
        pressed = 0
        shot = frame
        for i in range(presses):
            target = self.help_all_press_target(shot)
            if not target:
                break
            self.tablet.tap(*target)
            pressed += 1
            time.sleep(random.uniform(.12, .32))
            if i + 1 < presses:
                shot = self.tablet.screen()
        if pressed:
            self.journal.mark_run('__help_last_pressed_utc', datetime.now(timezone.utc).isoformat())
            self.journal.mark_run('__help_press_count', str(int(self.journal.run_key('__help_press_count') or 0) + pressed))
            if self.journal.run_key('__help_last_action') != 'Help All: hammering the Help All button':
                self.journal.mark_run('__help_last_action', 'Help All: hammering the Help All button')
        return pressed

    def leave_help_if_open(self) -> bool:
        """Back out of the Help page only when the cheap pixel check says it is open."""
        from healer import help_panel_visible
        shot = self.tablet.screen()
        if not help_panel_visible(shot):
            return False
        return self.agent._navigator()._leave_help_panel(shot)

    def spam_help_all(self, seconds: float | None = None, first=None) -> int:
        """On the Help page: press Help All several times a second until nothing is left.

        Stops as soon as the button is gone (everyone helped) or after a few
        seconds, so Ron never sits on the Help page. Caller leaves the page.
        """
        import random
        from healer import help_panel_visible
        if seconds is None:
            try:
                seconds = max(1.0, min(15.0, float(self.conf.get('help', {}).get('spam_seconds', 6))))
            except (TypeError, ValueError):
                seconds = 6.0
        stop = getattr(self, 'stop_flag', None)
        pressed = 0
        idle = 0
        if first is None:
            time.sleep(random.uniform(.5, .9))
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline and not (stop is not None and stop.is_set()):
            shot, first = (first, None) if first is not None else (self.tablet.screen(), None)
            target = self.help_all_press_target(shot)
            if target:
                idle = 0
                self.tablet.tap(*target)
                pressed += 1
                self.journal.mark_run('__help_last_pressed_utc', datetime.now(timezone.utc).isoformat())
                self.journal.mark_run('__help_press_count', str(int(self.journal.run_key('__help_press_count') or 0) + 1))
                self.journal.mark_run('__help_last_action', 'Help All pressed')
            elif help_panel_visible(shot):
                idle += 1
                if idle >= 2:       # page open, nothing left to press
                    break
            else:
                break               # not on the Help page (any more)
            time.sleep(random.uniform(.15, .35))
        return pressed

    def help_icon_test(self) -> dict:
        """Read-only Help All diagnosis: why is (or isn't) Ron tapping the Help icon?"""
        from healer import help_icon_error, help_panel_visible, help_all_target
        from screen_state import recognize_fast
        cfg = self.conf.get('help', {})
        with self.lock:
            frame = self.tablet.screen()
            panel = help_panel_visible(frame)
            world = recognize_fast(frame) == 'world'
            error = help_icon_error(frame, cfg) if world else None
            button = bool(help_all_target(frame)) if panel else False
        limit = float(cfg.get('max_error', .12))
        match = bool(error is not None and error <= limit)
        lines = []
        add = lambda ok, text: lines.append(('OK  ' if ok else 'FIX ') + text)
        add(bool(self.conf.get('monitor_enabled')), 'Monitor is ' + ('ON' if self.conf.get('monitor_enabled') else 'OFF — turn it ON in section 1'))
        add(True, 'Help All switch is ' + ('ON — keeps pressing Help All while the Help page is open' if cfg.get('enabled') else 'OFF — fine: the World Map Help icon is still tapped and answered whenever it is seen'))
        add(self._fast_scan_last_ms is not None, 'Fast Help scanner ' + ('has been running (last scan %s ms)' % self._fast_scan_last_ms if self._fast_scan_last_ms is not None else 'has not completed a scan yet (needs the Monitor ON and a taught Help icon)'))
        add(bool(cfg.get('template')), 'Help icon ' + ('taught' if cfg.get('template') else 'NOT taught — guided setup, step Help All 4/4'))
        if panel:
            add(True, 'Tablet is on the Help page; green Help All button ' + ('found' if button else 'not visible right now'))
        else:
            add(world, 'Tablet screen ' + ('is the World Map' if world else 'is not recognised as the World Map (city view, a pop-up or another screen). Ron only taps the icon on the World Map'))
        if error is not None:
            add(match, 'Help icon match: difference %.3f, allowed %.3f — %s' % (error, limit, 'recognised' if match else 'NOT recognised. If the icon is on screen, set sensitivity looser or re-teach it with a tight box that leaves out the countdown timer'))
        return {'ok': True, 'taught': bool(cfg.get('template')), 'world': bool(world), 'panel': bool(panel),
                'error': None if error is None else round(error, 4), 'limit': limit, 'match': match,
                'lines': lines}

    def apply_human_settings(self):
        """Push the human-like timing settings into the live tablet driver."""
        timing = self.conf.get("timing", {})
        self.tablet.jitter_px = int(timing.get("tap_jitter_px", 0))
        self.tablet.hold_ms = (int(timing.get("tap_hold_ms_min", 0)), int(timing.get("tap_hold_ms_max", 0)))

    def set_human_settings(self, payload: dict):
        limits = {"tap_jitter_px": (0, 10), "wait_jitter_seconds": (0, 3), "schedule_jitter_seconds": (0, 600),
                  "reaction_min_seconds": (0, 30), "reaction_max_seconds": (0, 60)}
        with self.lock:
            timing = self.conf.setdefault("timing", {})
            for key, value in payload.items():
                if key not in limits:
                    raise ValueError("Unknown timing setting")
                low, high = limits[key]
                if type(value) not in (int, float) or not low <= value <= high:
                    raise ValueError(f"{key} must be {low}-{high}")
                timing[key] = value
            if timing.get("reaction_max_seconds", 5) < timing.get("reaction_min_seconds", 1.5):
                timing["reaction_max_seconds"] = timing["reaction_min_seconds"]
            self.apply_human_settings()
            self.save()

    def reaction_pause(self, scale: float = 1.0):
        """A human-sized wait before reacting (random between the configured limits)."""
        import random
        timing = self.conf.get("timing", {})
        low = float(timing.get("reaction_min_seconds", 0))
        high = max(low, float(timing.get("reaction_max_seconds", low)))
        if high > 0:
            time.sleep(random.uniform(low, high) * scale)

    def set_help_settings(self, payload: dict):
        with self.lock:
            cfg = self.conf.setdefault('help', {})
            if 'max_error' in payload:
                value = payload['max_error']
                if type(value) not in (int, float) or not .04 <= value <= .30:
                    raise ValueError('Icon sensitivity out of range')
                cfg['max_error'] = round(float(value), 3)
            if 'fast_interval_ms' in payload:
                value = payload['fast_interval_ms']
                if type(value) is not int or not 180 <= value <= 900:
                    raise ValueError('Check speed must be 180-900 ms')
                cfg['fast_interval_ms'] = value
            self.save()

    def help_check(self) -> dict:
        """Report whether the live screen is the Help page with a visible Help All button.

        Read-only apart from remembering a successful check; never taps anything.
        """
        from healer import help_all_target, help_panel_visible
        with self.lock:
            frame = self.tablet.screen()
            panel = help_panel_visible(frame)
            target = help_all_target(frame) if panel else None
            if panel:
                self.journal.mark_run('__help_page_verified_utc', datetime.now(timezone.utc).isoformat())
            return {'ok': True, 'panel': bool(panel), 'button': bool(target)}

    def ensure_help_panel(self) -> str:
        """Bring the verified Alliance Help page up when this can be done safely."""
        from healer import help_panel_visible, active_world_icon
        try:
            frame = self.tablet.screen()
            if help_panel_visible(frame):
                return 'Help page is open; pressing Help All.'
            if active_world_icon(frame, self.conf.get('help', {})):
                return 'A Help request is showing; the scanner will open it.'
            navigator = self.agent._navigator()
            if navigator.reopen_help_panel():
                return 'Opened the Help page from the taught Alliance buttons.'
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            LOG.warning('Could not check/open the Help page: %s', exc)
            return 'Could not reach the tablet to open the Help page.'
        return ('The Help page is not open. Open Alliance → Help on the tablet once, or teach the '
                '"Alliance" and "Alliance menu → Help" buttons so Ron can open it.')

    def fast_help_step(self, frame=None):
        """One verified Help action without slow OCR or general navigation.

        Caller holds the dashboard lock. Both the main monitor and the healer
        share this lock so they can never tap on different screens at once.
        """
        from healer import help_all_target, help_panel_visible, active_world_icon
        from screen_state import recognize_fast
        import random
        cfg = self.conf.get('help', {})
        if not self.conf.get('monitor_enabled'):
            return 'disabled'
        if frame is None:
            frame = self.tablet.screen()
        if cfg.get('enabled') and help_panel_visible(frame):
            # Help All mode: stay on the Alliance Help page and keep smashing.
            return 'pressed' if self.smash_help_all(frame) else 'waiting'
        if cfg.get('template') and active_world_icon(frame, cfg):
            # The help pop-up is always tapped, Help All switch on or off.
            return 'tapped' if self.tap_help_popup(frame) else 'uncalibrated'
        if cfg.get('enabled'):
            # Help All ON but not on the Help page: go back to it (throttled).
            now = time.monotonic()
            if now - getattr(self, '_last_help_reopen', 0.0) >= 20:
                self._last_help_reopen = now
                note = self.ensure_help_panel()
                self.journal.mark_run('__help_last_action', note[:120])
            return 'reopening'
        if not cfg.get('template'):
            return 'disabled'
        state = recognize_fast(frame)
        if state == 'world':
            self._note_help_state(frame, cfg, 'world')
            return 'idle'
        self._note_help_state(frame, cfg, state)
        return 'unknown'

    def _note_help_state(self, frame, cfg, state):
        """Say on the dashboard WHY Help is not being pressed (throttled to every 3 s)."""
        now = time.monotonic()
        if now - getattr(self, '_last_help_note', 0.0) < 3.0:
            return
        self._last_help_note = now
        if state == 'world':
            try:
                from healer import help_icon_error
                err = help_icon_error(frame, cfg)
            except Exception:
                err = None
            if err is None:
                text = 'World Map: Help icon not taught yet (teach it in Setup)'
            else:
                text = ('World Map: no Help request showing (no green ring; picture match %.2f, needs %.2f or lower)'
                        % (err, float(cfg.get('max_error', .12))))
        else:
            text = 'Tablet is not on the World Map (screen: %s); Help waits' % state
        self.journal.mark_run('__help_last_action', text)

    def recover_world_popup_fast(self, frame):
        """Dismiss a verified World Map announcement without a queued job.

        Normal frames use a cheap pixel test. OCR, an optional foreground-app
        check, and the single verified Back action happen only for a plausible
        announcement. Failed attempts are cooled down to avoid Back-spamming.
        The fast Help watcher calls this only while monitoring is enabled.
        """
        from screen_state import world_announcement_candidate
        if not world_announcement_candidate(frame):
            return False
        now = time.monotonic()
        if now < self._next_world_popup_probe:
            return False
        self._next_world_popup_probe = now + 30.0
        foreground = getattr(self.tablet, 'foreground_package', None)
        if callable(foreground):
            package = foreground()
            if isinstance(package, str) and package != self.conf.get('game_package', 'com.gof.global'):
                LOG.warning('Not closing World announcement: WoS not foreground')
                return False
        # NavigationEngine identifies the title by OCR before touching Android.
        # Its recovery method independently verifies that the announcement is
        # gone and the next screen really is the unobstructed World Map.
        if not self.agent._navigator()._dismiss_world_announcement(frame):
            return False
        self._next_world_popup_probe = 0.0
        self.journal.mark_run('__world_popup_recovered_utc',
                              datetime.now(timezone.utc).isoformat())
        self.last_tick = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')
        return True

    def peek_for_help_while_busy(self, cfg):
        """Help outranks background scans (but not chat/commands).

        While a scan holds the tablet, look at the screen without the lock. If the
        World Map Help icon is showing, ask the scan to stand down; it is re-queued
        and resumes after Help is answered. Chat sends and Help controls are never
        interrupted, and the interrupt is rate limited so a stuck icon cannot
        starve the scans forever.
        """
        from healer import active_world_icon
        if not (self.conf.get('monitor_enabled') and cfg.get('template') and getattr(self, '_preemptible', False)
                and getattr(self, '_preempt', None) is not None):
            return
        now = time.monotonic()
        if self._preempt.is_set() or now - getattr(self, '_last_preempt_peek', 0.0) < .6 or now - getattr(self, '_last_preempt_set', 0.0) < 20:
            return
        self._last_preempt_peek = now
        try:
            frame = self.tablet.screen()
            if active_world_icon(frame, cfg):
                self._last_preempt_set = now
                self._preempt.set()
                self.journal.mark_run('__help_last_action', 'Help seen: pausing background scan')
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            pass

    def help_loop(self):
        """Scan one World Map frame for Help and bottom chat-preview changes.

        Actual speed depends on ADB capture latency; the configured interval
        applies *after* each completed screenshot and cannot guarantee <1s.
        """
        import random
        while not self.stop_flag.is_set():
            cfg = self.conf.get('help', {})
            preview_enabled = self.conf.get('world_chat_preview', {}).get('enabled', True)
            enabled = (self.conf.get('monitor_enabled', False) and
                       (cfg.get('enabled', False) or preview_enabled or bool(cfg.get('template'))) and
                       not self.recording and cfg.get('fast_only', True))
            if not enabled:
                self.stop_flag.wait(.6)
                continue
            got_lock = self.lock.acquire(timeout=.02)
            if not got_lock:
                self.peek_for_help_while_busy(cfg)
            if got_lock:
                ev = getattr(self, '_preempt', None)
                if ev is not None:
                    ev.clear()
                try:
                    started = time.monotonic()
                    if self._fast_scan_previous_start is not None:
                        self._fast_scan_cycle_ms = round((started - self._fast_scan_previous_start) * 1000)
                    self._fast_scan_previous_start = started
                    frame = self.tablet.screen()
                    # Check for an obstructing announcement BEFORE tapping
                    # Help: map UI underneath a popup may still match the icon.
                    # Normal frames take only a small pixel test; OCR is rare.
                    from screen_state import world_announcement_candidate
                    if world_announcement_candidate(frame):
                        # Help-only operation bypasses agent.tick(), so recover
                        # verified announcements here, with no queued job needed.
                        outcome = ('recovered' if self.recover_world_popup_fast(frame)
                                   else 'unknown')
                    else:
                        outcome = self.fast_help_step(frame)
                    # Only inspect the chat strip on an unobstructed World Map.
                    if outcome in ('idle', 'disabled'):
                        from screen_state import recognize_fast
                        if recognize_fast(frame) == 'world':
                            self.watch_world_chat_preview(frame)
                    self._fast_scan_last_ms = round((time.monotonic()-started)*1000)
                    if outcome == 'pressed':
                        self.last_tick = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')
                except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                    self.error = 'Fast Help: ' + str(exc)[:230]
                    LOG.exception('Fast Alliance Help check failed')
                finally:
                    self.lock.release()
            try:
                interval = float(cfg.get('fast_interval_ms', 300))
            except (ValueError, TypeError):
                interval = 300
            interval = max(180, min(900, interval))
            self.stop_flag.wait(max(.12, (interval + random.uniform(-90, 90)) / 1000))

    def monitor_loop(self):
        while not self.stop_flag.is_set():
            begin = time.monotonic()
            try:
                self.report_capabilities()
            except (OSError, ValueError, RuntimeError):
                LOG.exception('Could not buffer Pi capabilities; monitoring continues')
            try:
                self.handle_monitor_jobs()
            except Exception:
                LOG.exception('Monitor on/off request failed')
            healer_only = (self.conf.get('help', {}).get('enabled', False) and
                           self.conf.get('help', {}).get('fast_only', True))
            if self.conf.get('monitor_enabled', False) and self.is_ready() and not self.recording:
                with self.lock:
                    try:
                        pending = self.control.next_job()
                        holdoff = time.monotonic() < getattr(self, '_scan_holdoff_until', 0.0)
                        if pending and holdoff and pending[1] not in ('chat_send', 'help_control'):
                            pending = None
                        if pending:
                            ident, kind = pending
                            payload = self.control.job_payload(ident)
                            # From here a chat send is non-replayable after a
                            # crash. All other scans retain their old recovery.
                            self.control.job_status(ident, 'running')
                            good = False
                            detail = ''
                            reopen_help_after = False
                            preempted = False
                            self.tablet.preempt_thread = threading.get_ident()
                            self._preemptible = kind not in ('chat_send', 'help_control')
                            try:
                                # A verified Help panel isn't the World Map. An explicit
                                # scheduled request may safely close that verified panel before
                                # navigation; unknown game screens still NEVER get blind taps.
                                if kind not in ('help', 'help_control'):
                                    from healer import help_panel_visible
                                    initial_frame = self.tablet.screen()
                                    if help_panel_visible(initial_frame):
                                        # Remember it: Help All must resume after this job.
                                        reopen_help_after = True
                                        self.tablet.back()
                                if kind == 'help_control':
                                    good, detail = self.apply_help_control(payload)
                                elif (kind == 'chat_send' and
                                        not (self.conf.get('screens',{}).get('chat',{}).get('input_tap')
                                             and self.conf.get('screens',{}).get('chat',{}).get('send_tap'))):
                                    detail = 'WoS Chat Send cannot run: calibrate input and Send buttons on the Pi'
                                elif not self.agent.recover_navigation():
                                    try:
                                        observed_screen = self.agent._navigator().state()
                                    except Exception:
                                        observed_screen = 'unavailable'
                                    detail = ('Tablet could not recover to World Map '
                                              f'(screen: {observed_screen}); check game foreground')
                                elif kind == 'chat_send':
                                    import re
                                    from datetime import datetime as dt
                                    text=payload.get('text')
                                    expires=payload.get('expires_utc')
                                    try:
                                        deadline=dt.fromisoformat(expires.replace('Z','+00:00'))
                                        if deadline.tzinfo is None:raise ValueError('naive expiry')
                                        if dt.now(timezone.utc)>deadline:
                                            detail='Message expired before tablet became ready'
                                        else:
                                            outcome,detail=self.agent.send_chat(text)
                                            if outcome == 'uncertain':
                                                self.control.job_status(ident,'uncertain',detail)
                                            good=(outcome == 'completed')
                                    except (AttributeError,TypeError,ValueError):
                                        detail='Malformed or expired chat send request'
                                elif kind in ('calendar', 'mail', 'task_list'):
                                    stamp = datetime.now(timezone.utc)
                                    # Match the normal scheduler's durable run keys,
                                    # preventing an immediate duplicate after a
                                    # Discord-requested scan on the same day/hour.
                                    key = (stamp.strftime('%Y-%m-%d') if kind == 'calendar'
                                           else stamp.strftime('%Y-%m-%dT%H') if kind == 'mail'
                                           else stamp.isoformat())
                                    good = self.agent.scheduled(kind, key)
                                    detail = self.agent.last_job_detail
                                elif kind in ('notice','personal'):
                                    good = self.agent.capture_officer_source(kind,datetime.now(timezone.utc).isoformat())
                                    detail = self.agent.last_job_detail
                                elif kind == 'chat':
                                    good = self.agent.capture_chat(force=True)
                                    detail = self.agent.last_job_detail
                                elif kind == 'help':
                                    good = self.agent.check_help(datetime.now(timezone.utc), force=True)
                                    detail = self.agent.last_job_detail or (
                                        'Alliance Help checked' if good else 'Alliance Help unavailable')
                                else:
                                    detail = 'Unsupported check type'
                            except ScanPreempted:
                                preempted = True
                            except Exception as exc:
                                detail = f'{type(exc).__name__}: {str(exc)[:200]}'
                                LOG.exception('HotBot check %s failed', kind)
                            finally:
                                self._preemptible = False
                                self._preempt.clear()
                            if (reopen_help_after and self.conf.get('help', {}).get('enabled')
                                    and kind != 'help_control'):
                                try:
                                    detail = (detail + ' | ' if detail else '') + self.ensure_help_panel()
                                except Exception:
                                    LOG.exception('Could not resume Help All after %s', kind)
                            if preempted:
                                # Help was urgent: run this scan again right after it.
                                self.control.job_status(ident, 'queued')
                            elif not good:
                                if self.control.job_state(ident) != 'uncertain':
                                    self.control.job_status(ident, 'failed', detail or 'Scan failed')
                            else:
                                todo = self._job_pending_ocr(kind)
                                if todo:
                                    self.control.job_status(ident, 'processing',
                                        detail or 'Capture finished; OCR processing')
                                else:
                                    self.control.job_status(ident, 'completed', detail or 'Check completed')
                        tick_due = (time.monotonic() - getattr(self, '_last_agent_tick', 0.0)
                                    >= max(1, self.conf.get('poll_seconds', 9)))
                        if not healer_only and not holdoff and tick_due:
                            # Background checks (calendar, mail, task list, chat every
                            # 4-6 min) run only while Help All is OFF. Help All keeps the
                            # tablet on the Help page; only Discord jobs run then.
                            self._last_agent_tick = time.monotonic()
                            self.tablet.preempt_thread = threading.get_ident()
                            self._preemptible = True
                            try:
                                self.agent.tick()
                            except ScanPreempted:
                                pass
                            finally:
                                self._preemptible = False
                                self._preempt.clear()
                        self.last_tick = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')
                        self.error = ''
                    except (subprocess.CalledProcessError, subprocess.TimeoutExpired,
                            ValueError, OSError, RuntimeError) as exc:
                        self.error = str(exc)[:300]
                        LOG.exception('Pi monitor cycle failed')
            # The Help watcher owns the fast ADB path. Poll the tiny local
            # inbound queue frequently while it is active, instead of leaving
            # a newly arrived HotBot command waiting another nine seconds.
            self.stop_flag.wait(.65 if healer_only else
                                max(1, self.conf.get('poll_seconds', 9) -
                                    (time.monotonic() - begin)))


PAGE = r'''<!doctype html><html lang="en"><head><meta name="viewport" content="width=device-width, initial-scale=1"><meta charset="UTF-8"><title>Ron Burgundy — Pi Monitor</title><style>
:root{color-scheme:dark;font-family:system-ui,sans-serif}body{background:#0b1522;color:#e6f0ff;margin:0;padding:20px;max-width:1200px;margin:auto}h1{margin:0 0 4px;font-size:25px}h2{font-size:17px;margin:16px 0 8px}small,.muted{color:#a2b6cb}button,select,input{background:#25384d;color:white;border:1px solid #536e87;border-radius:7px;padding:9px;font:inherit}button{cursor:pointer;margin:3px}button:hover{background:#345773}button:disabled{opacity:.5}input{width:200px}.layout{display:grid;grid-template-columns:minmax(310px,570px) 1fr;gap:20px}@media(max-width:880px){.layout{grid-template-columns:1fr}}.panel{border:1px solid #354d64;border-radius:9px;background:#142336;padding:15px;margin:14px 0}.shot{width:100%;height:auto;display:block;border:1px solid #607990;cursor:crosshair;touch-action:none}pre{white-space:pre-wrap;word-break:break-word;font-size:12px;max-height:330px;overflow:auto;background:#09101b;padding:12px;border-radius:7px}#message{color:#7ce3a0;min-height:25px}label{display:inline-block;margin:5px 5px 5px 0}.tag{font-size:12px;background:#293c52;padding:5px 8px;border-radius:6px}details{margin-top:8px}#teachscreen{max-width:540px;position:relative;touch-action:none;cursor:crosshair}#teachimage{width:100%;display:block;border:1px solid #617990;user-select:none}#teachrectangle{position:absolute;border:2px solid #ffdc73;background:rgba(255,220,115,.2);pointer-events:none;display:none}#teachsaved{max-height:300px;overflow:auto}.saved-button-list{list-style:none;margin:6px 0;padding:0;display:flex;flex-direction:column;gap:6px}.saved-button-list li{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:6px 12px;padding:9px 11px;border:1px solid #36546b;border-radius:7px;background:#1b3045}.saved-button-name{font-weight:600;color:#edf5ff}.saved-button-time{font-size:12px;color:#a8bfd6}#teachpanel button{font-size:13px}
body{font-size:16px;line-height:1.5}h1{font-size:28px}h2{font-size:19px;margin:18px 0 10px}h3{font-size:16px}
.muted{font-size:14px}pre{font-size:13px}button{padding:10px 14px;min-height:42px}
button.primary{background:#1f7a4d;border-color:#3fb37c}button.primary:hover{background:#27956029;background:#279560}
button.danger{background:#8a2f3a;border-color:#d0707c}button.danger:hover{background:#a63a47}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;margin:14px 0}
.card{border:1px solid #354d64;border-radius:10px;background:#142336;padding:12px 14px}
.card .label{font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:#a2b6cb}
.card .value{font-size:22px;font-weight:700;margin:2px 0}.card .detail{font-size:13px;color:#a2b6cb;word-break:break-word}
.card.good{border-left:6px solid #3fb37c}.card.warn{border-left:6px solid #e5b84a}.card.bad{border-left:6px solid #e0707c}
.actions{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
details.panel>summary,section>h3{cursor:pointer;font-size:17px}
.notice{border:1px solid #6b5a22;background:#2b2411;border-radius:8px;padding:10px 14px;margin:10px 0;display:none}
.sw{display:flex;flex-wrap:wrap;gap:10px;align-items:center;justify-content:space-between;padding:12px 4px;border-bottom:1px solid #2c4258}
.sw .what{flex:1 1 320px}.sw .what b{font-size:17px}.sw .what div{color:#a2b6cb;font-size:14px}
.pill{display:inline-block;min-width:54px;text-align:center;padding:5px 12px;border-radius:99px;font-weight:700;font-size:14px}
.pill.on{background:#1f7a4d}.pill.off{background:#6b3a42}.pill.todo{background:#7a5a1f}.pill.done{background:#1f7a4d}.pill.opt{background:#3b4f66}
.step{display:flex;gap:12px;align-items:flex-start;padding:12px 4px;border-bottom:1px solid #2c4258}
.step .mark{font-size:22px;width:30px;text-align:center}.step .body{flex:1}.step .body b{font-size:17px}.step .body div{color:#a2b6cb;font-size:14px}
#wizshot{position:relative;max-width:420px;margin:10px 0;touch-action:none;cursor:crosshair;border:1px solid #607990;min-height:60px}
#wizimg{width:100%;display:block;user-select:none}
#wizrect{position:absolute;border:3px solid #ffdc73;background:rgba(255,220,115,.25);pointer-events:none;display:none}
#wizdot{position:absolute;width:26px;height:26px;margin:-13px 0 0 -13px;border-radius:50%;border:4px solid #ffdc73;background:rgba(255,60,60,.6);pointer-events:none;display:none}
.bar{height:10px;background:#25384d;border-radius:99px;margin:6px 0 10px}.bar div{height:10px;background:#3fb37c;border-radius:99px;width:0}
.wiz{border:2px solid #e5b84a}.wiztop{display:flex;justify-content:space-between;align-items:center;font-size:20px}
#wizsteps{font-size:17px;line-height:1.6;margin:8px 0 8px 22px;padding:0}#wizsteps li{margin:6px 0}
#wizstatus{margin:10px 0;font-size:17px;font-weight:600}#wizstatus.ok{color:#7ce3a0}#wizstatus.err{color:#ff9494}
.banner{border-radius:10px;padding:14px 18px;margin:12px 0;font-size:18px;font-weight:700;display:flex;gap:14px;flex-wrap:wrap;align-items:center;justify-content:space-between}
.banner.ok{background:#14452d;border:2px solid #3fb37c}.banner.todo{background:#4a3410;border:2px solid #e5b84a}
a{color:#a8d5ff}.alertbox{max-height:340px;overflow:auto;border:1px solid #2c4258;border-radius:8px;margin-top:8px}
.arow{display:flex;justify-content:space-between;align-items:center;gap:10px;padding:8px 12px;border-bottom:1px solid #2c4258}.arow input{width:auto}
.ev{display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px;padding:9px 4px;border-bottom:1px solid #2c4258}.ev .t{font-weight:700}.ev .when{color:#a2b6cb}.ev.now .t{color:#7ce3a0}
.act{display:flex;gap:10px;align-items:center;padding:7px 4px;border-bottom:1px solid #2c4258}.act .ic{width:26px;text-align:center}.act .ago{margin-left:auto;color:#a2b6cb;font-size:14px}
.setrow{display:flex;flex-wrap:wrap;gap:10px;align-items:center;padding:10px 4px;border-bottom:1px solid #2c4258}.setrow .what{flex:1 1 260px}.setrow .what div{color:#a2b6cb;font-size:14px}.setrow input[type=number]{width:90px}
#guidebox{display:none;border:2px solid #e5b84a;background:#2b2411;border-radius:10px;padding:12px 16px;margin:12px 0;font-size:16px}
#guidebox ol{margin:6px 0 0 18px;padding:0}#guidebox li{margin:4px 0}
</style></head><body><h1>Ron Burgundy — Pi monitor</h1><p class="muted">Tablet → Pi storage → optional authenticated HotBot sync. Chat replies are sent only when requested by HotBot, using calibrated controls.</p><div id="message"></div><div class="cards" id="cards"><div class="card" id="cardmonitor"><div class="label">Monitor</div><div class="value">…</div><div class="detail"></div></div><div class="card" id="cardhelp"><div class="label">Help All</div><div class="value">…</div><div class="detail"></div></div><div class="card" id="cardchat"><div class="label">Discord → Alliance Chat</div><div class="value">…</div><div class="detail"></div></div><div class="card" id="cardlink"><div class="label">HotBot link</div><div class="value">…</div><div class="detail"></div></div><div class="card" id="cardversion"><div class="label">Pi version</div><div class="value">…</div><div class="detail"></div></div></div><div class="notice" id="calnotice"></div>
<div id="setupbanner"></div>
<div class="panel"><h2>1 · Switches (what is on / off)</h2><div id="switches"></div><div id="healerstats" class="muted"></div>
<p class="muted">From Discord you can do the same with <b>!ron helpall on</b> / <b>off</b>, and open this page with <b>!ron dashboard</b>.</p></div>
<div class="panel" id="setuppanel"><h2>2 · Setup (calibration)</h2>
<p class="muted">Ron needs to be shown a few buttons on the tablet once. The wizard walks you through each one, shows the tablet picture right here, and only saves when you press <b>Save this</b>. Saved items survive restarts and updates.</p>
<p><button class="primary" onclick="wizStart()">▶ Start guided setup</button></p>
<div id="checklist"></div></div>
<div class="panel wiz" id="wizard" style="display:none">
 <div class="wiztop"><b id="wiztitle"></b><button onclick="wizClose()">Close wizard</button></div>
 <div class="muted" id="wizcount"></div><div class="bar"><div id="wizbar"></div></div>
 <div id="wizpause" class="muted"></div>
 <div id="wizbody">
  <ol id="wizsteps"></ol>
  <div id="wizshot"><div id="wizpending" class="muted">Press “① Refresh picture” to load the tablet screen.</div><img id="wizimg" alt="Tablet screen" draggable="false" style="display:none"><div id="wizrect"></div><div id="wizdot"></div></div>
  <p id="wizsel" class="muted"></p>
  <div class="actions"><button onclick="wizPrev()">◀ Back</button><button onclick="wizRefresh()">① Refresh picture</button><button class="primary" id="wizsave" onclick="wizSave()">② Save this</button><button id="wiztest" onclick="wizTest()">Test: tap it now</button><button id="wiznext" onclick="wizNext()">Skip ▶</button></div>
 </div>
 <div id="wizsummary" style="display:none"></div>
 <div id="wizstatus"></div>
</div>
<div class="panel"><h2>3 · At a glance</h2><div class="cards" id="glance"></div><div class="muted" id="last"></div></div>
<div class="panel"><h2>4 · Coming up <span class="muted" style="font-size:14px;font-weight:400">(shown in your local time)</span></h2><div class="muted" id="calendarsummary"></div><div id="upcoming"></div></div>
<div class="panel"><h2>5 · What Ron has been doing</h2><div id="activity"></div></div>
<div class="panel"><h2>6 · Settings</h2>
<h3>Scans — what Ron checks and how often</h3><div id="ronschedules"></div>
<h3>Human-like behaviour</h3><div id="humansettings"></div>
<h3>Help All tuning</h3><div id="helpsettings"></div>
<h3>Event reminders — what Ron will post and when</h3><div id="remindplan"></div>
<h3>Event notifications sent to Discord</h3><div id="bridgeinfo" class="muted"></div>
<div class="actions"><input id="alertsearch" placeholder="Search events…" oninput="drawAlerts()" style="max-width:260px"><button onclick="alertsAll(true)">All on</button><button onclick="alertsAll(false)">All off</button><span id="alertcount" class="muted"></span></div>
<div id="ronalerts" class="alertbox"></div></div>
<details class="panel"><summary><b>Tools &amp; downloads</b></summary>
<div class="actions" style="margin:10px 0"><a id="screenshotdownload" href="#" download="ron-burgundy-screen.png">Download tablet screenshot</a><a id="calendarexport" download="ron-calendar-schedule.json">Download event schedule (JSON)</a><a id="readingsdownload" download="ron-burgundy-readings.json">Download saved readings (JSON)</a></div>
<h3>Calendar check</h3><p class="muted">Ron walks World Map → Events → Calendar and reads each event's exact times (no rewards are claimed). Takes a few minutes; the tablet is busy meanwhile.</p>
<button onclick="survey()" id="surveybtn">Collect calendar details &amp; check navigation</button>
<pre id="surveyreport">Not run yet</pre><a id="surveyzip" style="display:none" href="#">Download check screenshots and report</a>
<p id="releaseinfo" class="muted"></p></details>
<script>
const qs=new URLSearchParams(location.search);let key=qs.get('token')||sessionStorage.getItem('ron_key')||'';if(qs.get('token')){sessionStorage.setItem('ron_key',key)}let monitor=false,recording='',imageWidth=1200,imageHeight=1920,dragStart=null;
async function api(path,body){let opt={headers:{'X-Ron-Key':key}};if(body!==undefined){opt.method='POST';opt.headers['Content-Type']='application/json';opt.body=JSON.stringify(body)}let r=await fetch('/api/'+path,opt),j=await r.json();if(!r.ok)throw Error(j.error||'Request failed');return j}
function say(t,bad=false){let m=document.getElementById('message');m.textContent=t;m.style.color=bad?'#ff9494':'#7ce3a0'}
function localStamp(value){if(!value)return 'unknown';let d=new Date(value);return Number.isNaN(d.getTime())?value:d.toLocaleString()}
function formatSurveyReport(s){
 let run='Check ID: '+(s.run_id||'previous version');
 let start='Started: '+localStamp(s.started_utc)+' (your computer time)';
 let end=s.finished_utc?'Finished: '+localStamp(s.finished_utc):'';let elapsed=(typeof s.elapsed_seconds==='number')?'Duration: '+s.elapsed_seconds.toFixed(1)+' seconds':'';
 let result=s.status==='running'?'RUNNING':s.status==='interrupted'?'INTERRUPTED':s.success?'PASSED':'STOPPED';let saved=(typeof s.readings_saved==='number')?'New readings saved: '+s.readings_saved:'';let processing=s.processing_readings?'OCR: Processing saved screenshots in background':'OCR: '+(s.processing_error?'FAILED — '+s.processing_error:s.processed_utc?'Completed '+localStamp(s.processed_utc):'Not started');let events=s.calendar_events_found!==undefined?'Events identified: '+s.calendar_events_found+'; exact times confirmed: '+(s.calendar_events_confirmed||0):'';
 let detail=s.status==='running'?'Navigating the tablet; previous result cleared.':s.success?'Navigation recognised. Monitoring remains paused.':'Reason: '+(s.error||'unknown')+' | Last screen: '+(s.last_screen||'unknown');
 return [run,start,end,elapsed,'Result: '+result,s.calendar_coverage?'Calendar: '+s.calendar_coverage:'',processing,saved,events,detail].filter(Boolean).join('\n');
}
async function run(f){try{await f();await status();say('Saved')}catch(e){say(e.message,true)}}
function htmlEscape(v){return String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
async function status(){let down=document.getElementById('screenshotdownload');down.href='/api/screen?kind=chat&token='+encodeURIComponent(key);down.download='ron-burgundy-'+new Date().toISOString().replace(/[:.]/g,'-')+'.png';let s=await api('status');monitor=s.monitor;recording=s.recording;document.getElementById('healerstats').textContent='Help All presses so far: '+(s.healer?.help_all_presses??0)+' · '+(s.healer?.last_action||'no activity yet');document.getElementById('releaseinfo').textContent='Pi controller '+(s.release_tag||s.application_version)+' · '+(s.automatic_updates?.enabled?'automatic updates on':'automatic updates off');drawRonControl(s);document.getElementById('calendarexport').href='/api/calendar_schedule?token='+encodeURIComponent(key);document.getElementById('readingsdownload').href='/api/readings?token='+encodeURIComponent(key);document.getElementById('surveyreport').textContent=s.survey?formatSurveyReport(s.survey):'Not run yet';document.getElementById('surveyzip').style.display=s.survey?'inline':'none';document.getElementById('surveyzip').href='/api/survey_download?token='+encodeURIComponent(key);}
async function survey(){if(!confirm('This will operate the tablet through known screens. Ron will navigate from World Map automatically. Do not use scrcpy until it finishes. No messages will be posted. Continue?'))return;let b=document.getElementById('surveybtn');b.disabled=true;document.getElementById('surveyreport').textContent='NEW CHECK IN PROGRESS\nStarted: '+new Date().toLocaleString()+' (your computer time)\nPrevious result cleared. Please wait...';document.getElementById('surveyzip').style.display='none';say('Checking live screens. This may take a few minutes...');try{let r=await api('survey',{});await status();say(r.success?'Navigation check passed. Monitor remains paused.':'Check stopped. Download the report to see why.',!r.success)}catch(e){say(e.message,true);try{await status()}catch(_){}}finally{b.disabled=false}}
async function toggle(){await run(async()=>{await api('monitor',{enabled:!monitor})})}
async function helptoggle(enabled){await run(async()=>api('help_enable',{enabled,marker:'Events'}))}



function switchRow(box,title,desc,on,label,fn){
 let row=document.createElement('div');row.className='sw';
 let what=document.createElement('div');what.className='what';
 let b=document.createElement('b');b.textContent=title;let d=document.createElement('div');d.textContent=desc;what.append(b,d);
 let pill=document.createElement('span');pill.className='pill '+(on?'on':'off');pill.textContent=on?'ON':'OFF';
 let btn=document.createElement('button');btn.className=on?'danger':'primary';btn.textContent=label;btn.onclick=fn;
 row.append(what,pill,btn);box.append(row);
}
function drawSwitches(s){
 let box=document.getElementById('switches');box.replaceChildren();let h=s.healer||{};
 switchRow(box,'Monitor','Master switch. Nothing runs on the tablet (scans, chat sending, Help All) while this is OFF.',!!s.monitor,s.monitor?'Turn OFF':'Turn ON',toggle);
 switchRow(box,'Help All','ON: Ron sits on the Alliance Help page and hammers the Help All button several times a second, helps or not; background checks pause. Turn it OFF from Discord (!ron helpall off) so he never leaves the page. The World Map help pop-up (two shaking hands) is always tapped, ON or OFF.',!!h.enabled,h.enabled?'Turn OFF':'Turn ON',()=>helptoggle(!h.enabled));
 switchRow(box,'Rescue mode','Backup that gets the tablet back to the World Map if Ron is stuck, and posts each step in Discord. OFF unless you turn it on (here or !ron rescue on).',!!s.rescue,s.rescue?'Turn OFF':'Turn ON',()=>run(async()=>api('rescue_enable',{enabled:!s.rescue})));
 let w=(s.world_chat_preview||{}).enabled;
 switchRow(box,'Read World Map chat strip','Lets Ron see !ron commands typed in alliance chat without opening chat.',!!w,w?'Turn OFF':'Turn ON',()=>run(async()=>api('world_chat_enable',{enabled:!w})));
}
function stepRow(box,done,optional,title,desc,btnLabel,fn){
 let r=document.createElement('div');r.className='step';
 let m=document.createElement('div');m.className='mark';m.textContent=done?'✅':(optional?'➖':'🟠');
 let body=document.createElement('div');body.className='body';let b=document.createElement('b');b.textContent=title+(optional&&!done?' (optional)':'');let d=document.createElement('div');d.textContent=desc;body.append(b,d);
 r.append(m,body);
 if(fn){let btn=document.createElement('button');btn.className=done?'':'primary';btn.textContent=done?'Re-teach':btnLabel;btn.onclick=fn;r.append(btn)}
 box.append(r);
}

let lastStatus={},wizIndex=0,wizSel=null,wizDims=[1200,1920],wizStartPt=null,wizOpen=false,wizUrl=null;
const WIZ=[
 {id:'chat_input',type:'point',point:'chat.input',required:true,title:'Chat message box',what:'the box where you type a chat message',
  steps:['On the tablet, open Alliance Chat (tap the chat strip at the bottom of the World Map). Leave the keyboard closed.','Click ① Refresh picture. The tablet screen appears below.','Click ONCE on the box where you type messages. A red dot shows where you clicked.','Click ② Save this.'],
  done:s=>!!((s.screens||{}).chat||{}).input_tap},
 {id:'chat_send',type:'point',point:'chat.send',required:true,title:'Chat Send button',what:'the Send button next to the chat box',
  steps:['Stay on Alliance Chat on the tablet.','Click ① Refresh picture.','Click ONCE on the Send button.','Click ② Save this.'],
  done:s=>!!((s.screens||{}).chat||{}).send_tap},
 {id:'chat_preview',type:'rect',required:false,title:'World Map → Chat button',what:'the chat strip you tap to open Alliance Chat',
  steps:['On the tablet, go to the World Map (the main map with the chat strip at the bottom).','Click ① Refresh picture.','Drag a box around the chat strip you tap to open Alliance Chat.','Click ② Save this. Use “Test” afterwards to check Ron taps the right place.'],
  done:s=>!!(((s.calibration||{}).buttons||{}).chat_preview)},
 {id:'world_chat',type:'region',required:false,title:'World Map chat text strip',what:'the lines of chat text on the World Map',
  steps:['On the tablet, stay on the World Map.','Click ① Refresh picture.','Drag a box around just the lines of chat text at the bottom (not the buttons).','Click ② Save this. This lets Ron read “!ron” commands without opening chat.'],
  done:s=>!!(s.world_chat_preview||{}).region},
 {id:'alliance_button',type:'rect',required:false,title:'Help All 1/4 · Alliance button',what:'the Alliance button on the bottom bar',
  steps:['Help All is opened in 4 taps: Alliance → Help → Help All, plus the World Map Help icon. This is the first one.','On the tablet, go to the World Map.','Click ① Refresh picture.','Drag a box around the Alliance button on the bottom bar, then click ② Save this.'],
  done:s=>!!(((s.calibration||{}).buttons||{}).alliance_button)},
 {id:'alliance_help_button',type:'rect',required:false,title:'Help All 2/4 · Help button in the Alliance menu',what:'the Help button inside the Alliance menu',
  steps:['On the tablet, tap Alliance so the Alliance menu is open.','Click ① Refresh picture.','Drag a box around the Help button in that menu, then click ② Save this.'],
  done:s=>!!(((s.calibration||{}).buttons||{}).alliance_help_button)},
 {id:'help_all_button',type:'rect',required:false,title:'Help All 3/4 · Help All button',what:'the green Help All button',
  steps:['On the tablet, tap Help in the Alliance menu so the Help page is open (the page with the green Help All button).','Click ① Refresh picture.','Drag a box around the green Help All button, then click ② Save this.'],
  done:s=>!!(((s.calibration||{}).buttons||{}).help_all_button)},
 {id:'help_icon',type:'helpicon',required:false,title:'Help All 4/4 · World Map Help icon',what:'the Help icon that appears on the World Map when an ally asks for help',
  steps:['This is the icon Ron taps whenever he sees it. It only shows on the World Map while someone needs help.','Go to the World Map and wait until the Help icon is showing (ask an ally to request help if needed).','Click ① Refresh picture, then drag a tight box around just the round Help icon (leave out the countdown timer under it).','Click ② Save this. Make sure the Help All switch in section 1 is ON afterwards.'],
  done:s=>!!(s.healer||{}).calibrated},
];
function wizSay(text,cls){let e=document.getElementById('wizstatus');e.textContent=text||'';e.className=cls||''}
function wizOverlay(){
 let r=document.getElementById('wizrect'),d=document.getElementById('wizdot'),step=WIZ[wizIndex];
 r.style.display=d.style.display='none';
 if(!wizSel||!step)return;
 if(step.type==='point'){d.style.display='block';d.style.left=(wizSel[0]/wizDims[0]*100)+'%';d.style.top=(wizSel[1]/wizDims[1]*100)+'%'}
 else{let[x,y,w,h]=wizSel;r.style.display='block';r.style.left=(x/wizDims[0]*100)+'%';r.style.top=(y/wizDims[1]*100)+'%';r.style.width=(w/wizDims[0]*100)+'%';r.style.height=(h/wizDims[1]*100)+'%'}
}
function wizRender(){
 const s=lastStatus,total=WIZ.length;
 document.getElementById('wizbody').style.display=wizIndex<total?'block':'none';
 document.getElementById('wizsummary').style.display=wizIndex<total?'none':'block';
 let doneCount=WIZ.filter(x=>x.done(s)).length;
 document.getElementById('wizbar').style.width=(doneCount/total*100)+'%';
 if(wizIndex>=total){wizSummary();return}
 const step=WIZ[wizIndex],done=step.done(s);
 document.getElementById('wiztitle').textContent='Step '+(wizIndex+1)+' of '+total+': '+step.title+(step.required?'':' (optional)');
 document.getElementById('wizcount').textContent=doneCount+' of '+total+' saved'+(done?' · this one is already saved (you can redo it)':'');
 let ol=document.getElementById('wizsteps');ol.replaceChildren();for(const t of step.steps){let li=document.createElement('li');li.textContent=t;ol.append(li)}
 document.getElementById('wizsave').textContent=step.type==='check'?'② Check & Save':'② Save this';
 document.getElementById('wiznext').textContent=done?'Next ▶':'Skip ▶';document.getElementById('wiznext').className=done?'primary':'';
 document.getElementById('wiztest').style.display=(step.type==='region'||step.type==='check')?'none':'inline-block';
 wizSel=null;wizOverlay();
 document.getElementById('wizsel').textContent=step.type==='check'?'Nothing to draw here — just click ② Check & Save with the Help page open on the tablet.':step.type==='point'?'Nothing selected yet. Click on '+step.what+'.':'Nothing selected yet. Drag a box around '+step.what+'.';
 wizSay('');
}
function wizSummary(){
 const s=lastStatus,box=document.getElementById('wizsummary');box.replaceChildren();
 const missingReq=WIZ.filter(x=>x.required&&!x.done(s)),missingOpt=WIZ.filter(x=>!x.required&&!x.done(s));
 document.getElementById('wiztitle').textContent=missingReq.length?'Almost there':'Setup complete';
 document.getElementById('wizcount').textContent=WIZ.filter(x=>x.done(s)).length+' of '+WIZ.length+' saved';
 let h=document.createElement('div');h.className='banner '+(missingReq.length?'todo':'ok');
 h.textContent=missingReq.length?'🟠 Still needed: '+missingReq.map(x=>x.title).join(', '):'✅ Everything required is saved'+(missingOpt.length?' ('+missingOpt.length+' optional item(s) skipped)':' — nothing left to do');
 box.append(h);
 for(const [i,x] of WIZ.entries()){let r=document.createElement('div');r.className='step';let m=document.createElement('div');m.className='mark';m.textContent=x.done(s)?'✅':(x.required?'🟠':'➖');let b=document.createElement('div');b.className='body';let t=document.createElement('b');t.textContent=x.title+(x.required?'':' (optional)');b.append(t);let btn=document.createElement('button');btn.textContent=x.done(s)?'Redo':'Teach';btn.onclick=()=>{wizIndex=i;wizRender();wizRefresh()};r.append(m,b,btn);box.append(r)}
 let f=document.createElement('p');let fb=document.createElement('button');fb.className='primary';fb.textContent='Finish';fb.onclick=wizClose;f.append(fb);box.append(f);
}
async function wizStart(index){
 wizOpen=true;
 let first=WIZ.findIndex(x=>x.required&&!x.done(lastStatus));if(first<0)first=WIZ.findIndex(x=>!x.done(lastStatus));if(first<0)first=0;
 wizIndex=(typeof index==='number')?index:first;
 document.getElementById('wizard').style.display='block';
 try{if(lastStatus.monitor){await api('monitor',{enabled:false});try{sessionStorage.setItem('ron_wiz_paused','1')}catch(_){}document.getElementById('wizpause').textContent='⏸ Ron’s monitor is paused while you set up (the tablet can’t be used by two things at once). It restarts when you press Finish or Close.'}else document.getElementById('wizpause').textContent=''}catch(e){wizSay(e.message,'err')}
 await status();wizRender();document.getElementById('wizard').scrollIntoView({behavior:'smooth',block:'start'});wizRefresh();
}
async function wizClose(){
 wizOpen=false;document.getElementById('wizard').style.display='none';
 let paused=false;try{paused=sessionStorage.getItem('ron_wiz_paused')==='1'}catch(_){}
 if(paused){try{await api('monitor',{enabled:true});sessionStorage.removeItem('ron_wiz_paused')}catch(e){say(e.message,true)}}
 await status();say('Setup closed'+(paused?' — monitor resumed':''));
}
function wizPrev(){if(wizIndex>0){wizIndex--;wizRender();wizRefresh()}}
function wizNext(){if(wizIndex<WIZ.length){wizIndex++;wizRender();if(wizIndex<WIZ.length)wizRefresh()}}
async function wizRefresh(){
 const img=document.getElementById('wizimg'),pending=document.getElementById('wizpending');
 pending.textContent='Loading the tablet picture…';pending.style.display='block';
 try{
  const r=await fetch('/api/frame',{headers:{'X-Ron-Key':key},cache:'no-store'});
  if(!r.ok){let d='HTTP '+r.status;try{d=(await r.json()).error||d}catch(_){}throw Error(d)}
  const blob=await r.blob();if(!blob.size)throw Error('The tablet returned an empty picture');
  const url=URL.createObjectURL(blob);
  await new Promise((ok,bad)=>{img.onload=ok;img.onerror=()=>bad(Error('Picture could not be shown'));img.src=url}).catch(e=>{URL.revokeObjectURL(url);throw e});
  wizDims=[img.naturalWidth,img.naturalHeight];if(wizUrl)URL.revokeObjectURL(wizUrl);wizUrl=url;
  img.style.display='block';pending.style.display='none';wizSel=null;wizOverlay();
 }catch(e){img.style.display='none';pending.textContent='Could not load the tablet picture: '+e.message+'. Check the USB cable, then press ① Refresh picture.';wizSay(e.message,'err')}
}
function wizXY(e){let r=document.getElementById('wizimg').getBoundingClientRect();return [Math.max(0,Math.min(wizDims[0]-1,Math.round((e.clientX-r.left)*wizDims[0]/r.width))),Math.max(0,Math.min(wizDims[1]-1,Math.round((e.clientY-r.top)*wizDims[1]/r.height)))]}
(function(){const img=document.getElementById('wizimg');
 img.addEventListener('pointerdown',e=>{wizStartPt=wizXY(e);img.setPointerCapture(e.pointerId)});
 img.addEventListener('pointerup',e=>{if(!wizStartPt)return;const step=WIZ[wizIndex];if(!step)return;const end=wizXY(e),st=wizStartPt;wizStartPt=null;
  if(step.type==='point'){wizSel=end;document.getElementById('wizsel').textContent='Selected point '+end.join(', ')+'. If the red dot is on '+step.what+', click ② Save this.'}
  else{wizSel=[Math.min(st[0],end[0]),Math.min(st[1],end[1]),Math.abs(st[0]-end[0]),Math.abs(st[1]-end[1])];
   document.getElementById('wizsel').textContent=(wizSel[2]<15||wizSel[3]<15)?'That box is too small — drag a bigger box around '+step.what+'.':'Selected a '+wizSel[2]+' × '+wizSel[3]+' box. If it covers '+step.what+', click ② Save this.'}
  wizOverlay();wizSay('')});})();
async function wizSave(){
 const step=WIZ[wizIndex];if(!step)return;
 if(step.type==='check'){try{const r=await api('help_check',{});await status();wizRender();if(!r.panel)wizSay('The tablet is not showing the Help page. Open Alliance → Help on the tablet, click ① Refresh picture, then try again.','err');else if(!r.button)wizSay('Help page found, but no green Help All button is showing right now (it only lights up while there are requests). Try again when it is green.','err');else wizSay('✔ Saved: Help page and green Help All button found. Click Next ▶ to continue.','ok')}catch(e){wizSay(e.message,'err')}return}
 if(!wizSel){wizSay('Nothing to save yet — '+(step.type==='point'?'click on ':'drag a box around ')+step.what+' in the picture first.','err');return}
 try{
  if(step.type==='point')await api('point',{name:step.point,coords:wizSel});
  else if(step.type==='rect')await api('teach_button',{name:step.id,rect:wizSel});
  else if(step.type==='helpicon')await api('help_template',{crop:wizSel});
  else await api('world_chat_region',{crop:wizSel});
  await status();wizRender();wizSay('✔ Saved: '+step.title+'. Click Next ▶ to continue.','ok');
 }catch(e){wizSay('Not saved: '+e.message,'err')}
}
async function wizTest(){
 const step=WIZ[wizIndex];if(!step)return;
 try{
  if(step.type==='point'){if(!wizSel){wizSay('Select the spot first, then test it.','err');return}await api('action',{step:{tap:wizSel,wait:.7},record:false});await wizRefresh();wizSay('Tapped that spot on the tablet. Check the tablet reacted as expected.','ok')}
  else if(step.type==='helpicon'){const r=await api('help_icon_test',{});document.getElementById('wizstatus').style.whiteSpace='pre-line';wizSay(helpIconVerdict(r),r.match?'ok':'err')}
  else if(step.type==='rect'){if(!step.done(lastStatus)){wizSay('Save it first, then test.','err');return}await api('teach_tap',{name:step.id,record:false});await wizRefresh();wizSay('Tapped the saved button. Check the tablet reacted as expected.','ok')}
 }catch(e){wizSay(e.message,'err')}
}
function drawBanner(s){
 const box=document.getElementById('setupbanner');box.replaceChildren();
 const missing=WIZ.filter(x=>x.required&&!x.done(s)).map(x=>x.title);
 if(!s.hotbot_connected)missing.push('HotBot connection');
 const optional=WIZ.filter(x=>!x.required&&!x.done(s)).length;
 const d=document.createElement('div');d.className='banner '+(missing.length?'todo':'ok');
 const t=document.createElement('span');
 t.textContent=missing.length?'🟠 SETUP INCOMPLETE — still needed: '+missing.join(', '):'✅ SETUP COMPLETE — Discord → Alliance Chat is ready'+(optional?' ('+optional+' optional item(s) not done'+(WIZ.some(x=>/^Help All/.test(x.title)&&!x.done(s))?' — Help All needs its 4 steps':'')+')':'');
 d.append(t);
 if(missing.length||optional){let b=document.createElement('button');b.className='primary';b.textContent=missing.length?'Continue setup':'Teach the optional items';b.onclick=()=>wizStart();d.append(b)}
 let paused=false;try{paused=sessionStorage.getItem('ron_wiz_paused')==='1'}catch(_){}
 if(paused&&!s.monitor&&!wizOpen){let b=document.createElement('button');b.textContent='Monitor is paused from setup — Resume';b.onclick=async()=>{try{await api('monitor',{enabled:true});sessionStorage.removeItem('ron_wiz_paused')}catch(e){say(e.message,true)}await status()};d.append(b)}
 box.append(d);
}
function drawChecklist(s){
 let box=document.getElementById('checklist');box.replaceChildren();
 stepRow(box,!!s.hotbot_connected,false,'Connected to HotBot (Discord)','If not green: edit /etc/ron-burgundy/bridge.env on the Pi (RON_BRIDGE_URL and RON_BRIDGE_TOKEN), then restart the service.',null,null);
 stepRow(box,!!s.monitor,false,'Monitor is ON','Use the Monitor switch above.',null,null);
 WIZ.forEach((x,i)=>stepRow(box,x.done(s),!x.required,x.title,'Needed for: '+({chat_input:'typing Discord messages into chat',chat_send:'sending Discord messages into chat',chat_preview:'opening chat reliably',world_chat:'reading !ron commands from the map',alliance_button:'reopening the Help page',alliance_help_button:'reopening the Help page',help_all_button:'pressing Help All',help_icon:'tapping the World Map Help icon whenever it appears'})[x.id],'Teach it',()=>wizStart(i)));
}
function setCard(id,cls,value,detail){let c=document.getElementById(id);if(!c)return;c.className='card '+cls;c.querySelector('.value').textContent=value;c.querySelector('.detail').textContent=detail||''}
function drawCards(s){
 setCard('cardmonitor',s.monitor?(s.error?'warn':'good'):'bad',s.monitor?'Running':'Paused',s.error?s.error:'Last scan: '+s.last_tick);
 let h=s.healer||{};
 setCard('cardhelp',h.enabled?'good':'warn',h.enabled?'ON':'OFF','Presses: '+(h.help_all_presses||0)+' · '+(h.last_action||'—')+(s.help_reopen_ready?' · can reopen Help page':' · teach Alliance + Help buttons to reopen it'));
 setCard('cardchat',s.chat_send_ready?'good':'bad',s.chat_send_ready?'Ready':'Needs calibration',s.chat_send_ready?'Chat input and Send are taught.':'Press “Start guided setup” in section 2.');
 setCard('cardlink',s.hotbot_connected?'good':'bad',s.hotbot_connected?'Connected':'Not connected','Pending updates: '+(s.pending_hotbot||0));
 setCard('cardversion','good',s.release_tag||s.application_version,'Automatic updates: '+((s.automatic_updates||{}).enabled?'on':'off'));
 let n=document.getElementById('calnotice'),notes=s.calibration_notes||[];
 n.style.display=notes.length?'block':'none';n.textContent=notes.length?'Restored from your saved backups: '+notes.join('; '):'';
}
function ago(iso){if(!iso)return 'never';let t=new Date(iso);if(isNaN(t))return String(iso);let d=Math.max(0,(Date.now()-t)/1000);if(d<60)return Math.round(d)+' s ago';if(d<3600)return Math.round(d/60)+' min ago';if(d<86400)return Math.round(d/3600)+' h ago';return Math.round(d/86400)+' d ago'}
function inTime(ms){let m=Math.round(ms/60000);if(m<60)return Math.max(m,1)+' min';let h=Math.floor(m/60);if(h<48)return h+' h '+(m%60)+' min';return Math.round(h/24)+' days'}
function localShort(d){return d.toLocaleString([], {weekday:'short',day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'})}
function utcStamp(t){return t?String(t).replace(' UTC','Z').replace(' ','T'):null}
function glanceCard(box,label,value,detail,cls){let c=document.createElement('div');c.className='card '+cls;for(const [k,v] of [['label',label],['value',value],['detail',detail]]){let e=document.createElement('div');e.className=k;e.textContent=v;c.append(e)}box.append(c)}
const KIND_NAMES={calendar:'Event calendar scan',mail:'Mail scan',task_list:'Task list scan',chat:'Alliance chat read',help:'Help check',notice:'Alliance notice read',personal:'Personal message read',chat_send:'Discord → Alliance Chat message',help_control:'Help All on/off request'};
function drawGlance(s){
 const box=document.getElementById('glance');box.replaceChildren();const h=s.healer||{};
 glanceCard(box,'Help All presses',String(h.help_all_presses||0),'Last press: '+ago(h.last_pressed_utc),h.help_all_presses?'good':'warn');
 glanceCard(box,'Help All',h.enabled?'ON':'OFF',h.last_action||'No activity yet',h.enabled?'good':'warn');
 const sends=(s.recent_jobs||[]).filter(j=>j.kind==='chat_send');const last=sends[0];
 glanceCard(box,'Last Discord → chat message',last?(last.status==='completed'?'Sent':last.status==='failed'?'Failed':last.status==='uncertain'?'Unconfirmed':'Waiting'):'None yet',last?ago(last.created_utc):'Nothing has been sent from Discord',last?(last.status==='completed'?'good':last.status==='failed'||last.status==='uncertain'?'bad':'warn'):'warn');
 glanceCard(box,'Last tablet scan',ago(utcStamp(s.last_tick)),s.monitor?'Monitor is running':'Monitor is paused',s.monitor?'good':'bad');
 glanceCard(box,'Problems',s.error?'Yes':'None',s.error||'Ron reports no errors',s.error?'bad':'good');
 document.getElementById('last').textContent='';
}
function drawUpcoming(s){
 const box=document.getElementById('upcoming');box.replaceChildren();const now=Date.now(),week=now+7*86400000;
 const all=(s.calendar_schedule||[]).map(e=>({...e,a:Date.parse(e.start_utc||''),b:Date.parse(e.end_utc||'')}));
 const exact=all.filter(e=>!isNaN(e.a)&&!isNaN(e.b)),unsure=all.length-exact.length;
 const live=exact.filter(e=>e.a<=now&&now<e.b).sort((x,y)=>x.b-y.b),soon=exact.filter(e=>e.a>now&&e.a<=week).sort((x,y)=>x.a-y.a);
 document.getElementById('calendarsummary').textContent=exact.length+' events with confirmed times'+(unsure?' · '+unsure+' still need their exact times (run the calendar check under Tools)':'');
 const group=(title,rows,fmt,cls)=>{if(!rows.length)return;let t=document.createElement('h3');t.textContent=title;box.append(t);for(const e of rows){let r=document.createElement('div');r.className='ev '+cls;let n=document.createElement('span');n.className='t';n.textContent=e.title;let w=document.createElement('span');w.className='when';w.textContent=fmt(e);r.append(n,w);box.append(r)}};
 group('Happening now',live,e=>'ends in '+inTime(e.b-now)+' · '+localShort(new Date(e.b)),'now');
 group('Next 7 days',soon,e=>'starts in '+inTime(e.a-now)+' · '+localShort(new Date(e.a)),'');
 if(!live.length&&!soon.length){let p=document.createElement('p');p.className='muted';p.textContent=exact.length?'Nothing starting in the next 7 days.':'No event times collected yet. Open Tools below and run the calendar check.';box.append(p)}
}
function drawActivity(s){
 const box=document.getElementById('activity');box.replaceChildren();
 const jobs=s.recent_jobs||[];
 if(!jobs.length){let p=document.createElement('p');p.className='muted';p.textContent='Nothing requested from Discord yet. Try “!ron check calendar” in Discord.';box.append(p);return}
 for(const j of jobs){let r=document.createElement('div');r.className='act';let ic=document.createElement('span');ic.className='ic';ic.textContent={completed:'✅',failed:'❌',uncertain:'⚠️'}[j.status]||'⏳';let n=document.createElement('span');n.textContent=(KIND_NAMES[j.kind]||j.kind)+' — '+({completed:'done',failed:'failed',uncertain:'sent, not confirmed',queued:'waiting',running:'in progress',processing:'reading screenshots'}[j.status]||j.status);let a=document.createElement('span');a.className='ago';a.textContent=ago(j.created_utc);r.append(ic,n,a);box.append(r)}
}
function scheduleText(kind,r){
 const pad=n=>String(n).padStart(2,'0');
 if(r.cadence==='daily')return 'once a day at '+pad(r.utc_hour||0)+':'+pad(r.utc_minute||0)+' UTC';
 if(r.cadence==='hourly')return 'every hour at :'+pad(r.utc_minute||0);
 if(r.cadence==='every_other_hour')return 'every 2 hours at :'+pad(r.utc_minute||0);
 if(r.cadence==='hybrid')return 'at '+(r.utc_hours||[]).map(x=>pad(x)+':'+pad(r.utc_minute||0)).join(', ')+' UTC';
 if(r.cadence==='periodic')return 'every '+(r.interval_seconds||0)+' seconds';
 return 'only when asked from Discord';
}
const SCHEDULE_FIELDS={calendar:[{key:'utc_hour',label:'hour (UTC)',min:0,max:23,dflt:0},{key:'utc_minute',label:'minute',min:0,max:59,dflt:5}],mail:[{key:'utc_minute',label:'minute past each hour',min:0,max:59,dflt:0}],task_list:[{key:'utc_hours',label:'hours (UTC, comma separated)',list:true},{key:'utc_minute',label:'minute',min:0,max:59,dflt:15}],notice:[{key:'utc_minute',label:'minute past',min:0,max:59,dflt:20}],chat:[{key:'interval_seconds',label:'every (seconds)',min:10,max:3600,dflt:120}],help:[{key:'interval_seconds',label:'every (seconds)',min:10,max:3600,dflt:600}]};
const SCHEDULE_NAMES={calendar:'Event calendar',mail:'Mail',task_list:'Task list',chat:'Alliance chat reading',help:'Help check (older method)',notice:'Alliance notices',personal:'Personal messages'};
function busy(box){return box.contains(document.activeElement)&&document.activeElement.tagName==='INPUT'}
function drawSettings(s){
 const box=document.getElementById('ronschedules');
 if(!busy(box)){box.replaceChildren();
  for(const [kind,rule] of Object.entries(s.check_schedules||{})){
   let row=document.createElement('div');row.className='setrow';
   let what=document.createElement('div');what.className='what';let b=document.createElement('b');b.textContent=SCHEDULE_NAMES[kind]||kind;let d=document.createElement('div');d.textContent=scheduleText(kind,rule);what.append(b,d);
   let pill=document.createElement('span');pill.className='pill '+(rule.enabled?'on':'off');pill.textContent=rule.enabled?'ON':'OFF';
   let btn=document.createElement('button');btn.className=rule.enabled?'danger':'primary';btn.textContent=rule.enabled?'Turn OFF':'Turn ON';
   btn.onclick=async()=>{try{await api('ron_schedule',{kind,enabled:!rule.enabled});await status();say((SCHEDULE_NAMES[kind]||kind)+' is now '+(rule.enabled?'OFF':'ON'))}catch(e){say(e.message,true)}};
   row.append(what);
   const fields=SCHEDULE_FIELDS[kind]||[];const inputs={};
   if(fields.length){let wrap=document.createElement('div');wrap.className='muted';wrap.style.cssText='display:flex;gap:8px;align-items:center;flex-wrap:wrap';
    for(const f of fields){let l=document.createElement('span');l.textContent=f.label;let inp=document.createElement('input');inp.type=f.list?'text':'number';if(!f.list){inp.min=f.min;inp.max=f.max}inp.style.width=f.list?'130px':'80px';let cur=rule[f.key];inp.value=f.list?(cur||[]).join(','):(cur??f.dflt);inputs[f.key]=[inp,f];wrap.append(l,inp)}
    let sv=document.createElement('button');sv.textContent='Save times';
    sv.onclick=async()=>{try{const body={kind,enabled:!!rule.enabled};for(const [k,[inp,f]] of Object.entries(inputs)){body[k]=f.list?inp.value.split(',').map(x=>parseInt(x,10)).filter(x=>!isNaN(x)):Number(inp.value)}await api('ron_schedule',body);await status();say((SCHEDULE_NAMES[kind]||kind)+' times saved')}catch(e){say(e.message,true)}};
    wrap.append(sv);row.append(wrap)}
   row.append(pill,btn);box.append(row);
  }
 }
 const hs=document.getElementById('helpsettings'),cfg=s.help_settings||{};
 if(!busy(hs)&&!hs.contains(document.activeElement)){hs.replaceChildren();
  const sel=(title,desc,opts,cur,key,parse)=>{let row=document.createElement('div');row.className='setrow';let what=document.createElement('div');what.className='what';let b=document.createElement('b');b.textContent=title;let d=document.createElement('div');d.textContent=desc;what.append(b,d);let sl=document.createElement('select');let best=opts.reduce((a,o)=>Math.abs(o[1]-cur)<Math.abs(a[1]-cur)?o:a,opts[0]);for(const o of opts){let op=new Option(o[0],o[1]);op.selected=o===best;sl.add(op)}sl.onchange=async()=>{try{await api('help_settings',{[key]:parse(sl.value)});await status();say(title+' saved')}catch(e){say(e.message,true)}};row.append(what,sl);hs.append(row)};
  sel('Icon sensitivity','How closely the World Map Help icon must match what you taught. If Ron misses the icon, go looser.',[['Strict',.07],['Normal',.12],['Loose',.2],['Very loose',.28]],cfg.max_error??.12,'max_error',Number);
  sel('Check speed','How long Ron waits between screen checks while the Help All switch is ON and he is pressing Help All (a little random each time). Shorter = presses sooner after a request appears but keeps the tablet and Pi busier. Does not affect the Help icon reaction time above.',[['Fast (0.25 s)',250],['Normal (0.3 s)',300],['Relaxed (0.6 s)',600]],cfg.fast_interval_ms??300,'fast_interval_ms',x=>parseInt(x,10));
  let row=document.createElement('div');row.className='setrow';let what=document.createElement('div');what.className='what';let b=document.createElement('b');b.textContent='Test the Help icon';let d=document.createElement('div');d.id='helptestresult';d.textContent=cfg.icon_taught?'Press the button for a plain-English list of what is working and what is stopping Help All (best with a Help icon showing on the World Map).':'No Help icon taught yet — use “Start guided setup”, step Help All 4/4.';d.style.whiteSpace='pre-line';what.append(b,d);let bt=document.createElement('button');bt.textContent='Test now';bt.onclick=helpIconTest;row.append(what,bt);hs.append(row);
 }
}
function drawHuman(s){
 const box=document.getElementById('humansettings'),t=s.timing||{};
 if(busy(box))return;box.replaceChildren();
 const rows=[
  ['tap_jitter_px','Tap spread (pixels)','Every tap lands a random distance from the exact target, up to this many pixels, and presses for a natural 45–130 ms. Buttons you taught are tapped at a random point inside them.',0,10,1],
  ['reaction_min_seconds','Reaction time — shortest (seconds)','Ron waits a random time like a person noticing the Help icon before tapping it.',0,30,.5],
  ['reaction_max_seconds','Reaction time — longest (seconds)','',0,60,.5],
  ['wait_jitter_seconds','Pause variation (seconds)','Extra random seconds added to the waits between steps so timing is never identical.',0,3,.5],
  ['schedule_jitter_seconds','Scan start spread (seconds)','Scheduled scans start a random number of seconds late (different each time).',0,600,10]];
 for(const [key,title,desc,min,max,step] of rows){let row=document.createElement('div');row.className='setrow';let what=document.createElement('div');what.className='what';let b=document.createElement('b');b.textContent=title;what.append(b);if(desc){let d=document.createElement('div');d.textContent=desc;what.append(d)}
  let inp=document.createElement('input');inp.type='number';inp.min=min;inp.max=max;inp.step=step;inp.value=t[key]??0;
  let sv=document.createElement('button');sv.textContent='Save';sv.onclick=async()=>{try{await api('human_settings',{[key]:Number(inp.value)});await status();say(title+' saved')}catch(e){say(e.message,true)}};
  row.append(what,inp,sv);box.append(row)}
}
async function helpIconTest(){
 const out=document.getElementById('helptestresult');out.textContent='Checking the tablet…';
 try{const r=await api('help_icon_test',{});out.textContent=helpIconVerdict(r)}catch(e){out.textContent=e.message}
}
function helpIconVerdict(r){
 if(r.lines&&r.lines.length)return r.lines.map(l=>(l.startsWith('OK')?'✅ ':'❌ ')+l.slice(4)).join('\n');
 return 'No result';
}
function drawReminders(s){
 const box=document.getElementById('remindplan');if(!box)return;box.replaceChildren();
 const plan=s.reminder_plan||{},c=plan.config||{},d=c.digest||{},st=c.store||{};
 const add=(t,cls)=>{const p=document.createElement('p');p.className=cls||'muted';p.textContent=t;box.append(p)};
 const hh=x=>(x||[]).map(h=>(h<1?Math.round(h*60)+' min':h+' h')).join(' + ');
 add('Daily briefing: '+(d.on?('ON at '+String(d.hour).padStart(2,'0')+':'+String(d.minute).padStart(2,'0')+' UTC — what ends within '+d.ending_hours+' h, open stores, events starting in '+d.ahead_days+' days'):'OFF'),'');
 add('End warnings ('+(c.selected||[]).join(', ')+'): '+hh(c.end_hours)+' before the end. Store events: '+(st.on?hh(st.hours)+' before the store closes'+(st.with_daily?', and added to the daily Stamina/Arena reminders':''):'OFF'),'');
 add('Change any of this in Discord: !ron remind help','muted');
 const rows=plan.upcoming||[];
 if(!rows.length){add('No end reminders are scheduled yet. They appear once Ron has a confirmed end time for a selected event (run a Calendar check).','muted');return}
 const t=document.createElement('table');t.style.width='100%';
 const head=t.insertRow();for(const h of ['When (your time)','Event','Reminder'])head.insertCell().textContent=h;
 for(const r of rows){const row=t.insertRow();row.insertCell().textContent=new Date(r.when_utc).toLocaleString([], {weekday:'short',day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'});row.insertCell().textContent=r.event;row.insertCell().textContent=r.what+(r.evidence==='calendar'?' (calendar estimate)':'')}
 box.append(t);
}
function drawAlerts(){
 const list=document.getElementById('ronalerts'),all=(lastStatus.alerts||[]),q=(document.getElementById('alertsearch').value||'').toLowerCase();
 list.replaceChildren();let shown=all.filter(x=>x.name.toLowerCase().includes(q));
 for(const item of shown){let row=document.createElement('label');row.className='arow';let name=document.createElement('span');name.textContent=item.name;let input=document.createElement('input');input.type='checkbox';input.checked=item.enabled;
  input.onchange=async()=>{try{await api('ron_alert',{name:item.name,enabled:input.checked});item.enabled=input.checked;countAlerts();say(item.name+' notification: '+(input.checked?'ON':'OFF'))}catch(e){input.checked=!input.checked;say(e.message,true)}};row.append(name,input);list.append(row)}
 if(!shown.length){let p=document.createElement('p');p.className='muted';p.style.padding='10px';p.textContent='No events match.';list.append(p)}
 countAlerts();
}
function countAlerts(){let all=lastStatus.alerts||[];document.getElementById('alertcount').textContent=all.filter(x=>x.enabled).length+' of '+all.length+' on'}
async function alertsAll(on){if(!confirm('Turn ALL event notifications '+(on?'ON':'OFF')+'?'))return;try{await api('ron_alerts_all',{enabled:on});await status();say('All event notifications '+(on?'ON':'OFF'))}catch(e){say(e.message,true)}}
function drawRonControl(s){lastStatus=s;drawBanner(s);drawCards(s);drawSwitches(s);drawChecklist(s);if(wizOpen)wizRender();
 document.getElementById('bridgeinfo').textContent=s.hotbot_connected?'Connected to HotBot. These choose which event reminders Ron may send to Discord.':'HotBot not connected yet — nothing is lost, it will sync when connected.';
 drawGlance(s);drawUpcoming(s);drawActivity(s);drawSettings(s);drawHuman(s);drawReminders(s);if(!document.getElementById('alertsearch').matches(':focus'))drawAlerts();
}
(async()=>{try{await status()}catch(e){say(e.message,true)}})();setInterval(()=>{status().catch(()=>{})},12000);
</script></body></html>'''



class Handler(BaseHTTPRequestHandler):
    server_version = "RonLocal/1.0"

    @property
    def ctl(self):
        return self.server.controller

    def _authorized(self):
        qs = parse_qs(urlparse(self.path).query)
        supplied = self.headers.get("X-Ron-Key", "") or (qs.get("token") or [""])[0]
        return hmac.compare_digest(supplied, self.server.secret)

    def send_bytes(self, payload: bytes, mimetype="application/json", status=200):
        self.send_response(status)
        self.send_header("Content-Type", mimetype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def send_json(self, obj, status=200):
        self.send_bytes(json.dumps(obj).encode(), status=status)

    def do_GET(self):
        if not self._authorized():
            self.send_json({"error": "Access denied. Use the dashboard URL provided during installation."}, 403)
            return
        try:
            path = urlparse(self.path)
            if path.path == "/":
                self.send_bytes(PAGE.encode("utf-8"), "text/html; charset=utf-8")
            elif path.path == "/api/status":
                self.send_json(self.ctl.status())
            elif path.path == "/api/readings":
                # Authenticated export; no local file paths accepted.
                records = [dict(id=r[0],kind=r[1],text=r[2],seen_utc=r[3]) for r in
                           self.ctl.journal.db.execute("SELECT id,kind,text,first_seen_utc FROM events ORDER BY rowid DESC LIMIT 10000")]
                self.send_bytes(json.dumps({"readings": records},ensure_ascii=False,indent=2).encode("utf-8"),"application/json")
            elif path.path == "/api/calendar_schedule":
                self.send_bytes(json.dumps({"events":self.ctl.journal.calendar_schedule(250)},ensure_ascii=False,indent=2).encode("utf-8"),"application/json")
            elif path.path == "/api/survey_download":
                self.send_bytes(self.ctl.survey_zip(), "application/zip")
            elif path.path == "/api/frame":
                self.send_bytes(self.ctl.frame(), "image/png")
            elif path.path == "/api/screen":
                kind = (parse_qs(path.query).get("kind") or ["chat"])[0]
                if kind not in CROP_NAMES:
                    raise ValueError("Unknown screen")
                self.send_bytes(self.ctl.capture(kind), "image/png")
            else:
                self.send_json({"error": "Not found"}, 404)
        except (ValueError, RuntimeError, subprocess.SubprocessError, OSError) as exc:
            LOG.exception("GET request failed")
            self.send_json({"error": str(exc)}, 400)

    def do_POST(self):
        if not self._authorized():
            self.send_json({"error": "Access denied"}, 403)
            return
        try:
            if int(self.headers.get("Content-Length", "0")) > 8000:
                raise ValueError("Request too large")
            payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}")
            if not isinstance(payload, dict):
                raise ValueError("Invalid request")
            path = urlparse(self.path).path
            ctl = self.ctl
            if path == "/api/monitor":
                ctl.set_monitor(payload.get("enabled"))
            elif path == "/api/survey":
                self.send_json(ctl.automatic_survey())
                return
            elif path == "/api/begin":
                ctl.begin_route(payload.get("route", ""))
            elif path == "/api/finish":
                ctl.finish_route()
            elif path == "/api/cancel":
                with ctl.lock:
                    ctl.recording = ""
                    ctl.steps = []
            elif path == "/api/action":
                ctl.run_action(payload.get("step"), record=payload.get("record") is True)
            elif path == "/api/teach_button":
                ctl.teach_button(payload.get("name", ""), payload.get("rect"))
            elif path == "/api/teach_icon":
                ctl.teach_icon(payload.get("name", ""), payload.get("rect"))
            elif path == "/api/teach_tap":
                ctl.tap_taught_button(payload.get("name", ""), record=payload.get("record") is True)
            elif path == "/api/teach_canyon_template":
                ctl.copy_foundry_to_canyon()
            elif path == "/api/crop":
                ctl.set_crop(payload.get("kind", ""), payload.get("crop"))
            elif path == "/api/marker":
                ctl.set_marker(payload.get("kind", ""), payload.get("marker", ""))
            elif path == "/api/point":
                ctl.set_point(payload.get("name", ""), payload.get("coords"))
            elif path == "/api/ron_alert":
                self.ctl.control.set_alert(payload.get('name',''),payload.get('enabled'))
            elif path == "/api/ron_schedule":
                kind=payload.get('kind','')
                if kind not in DEFAULT_SCHEDULE or type(payload.get('enabled')) is not bool:
                    raise ValueError('Invalid schedule')
                changes={'enabled':payload['enabled']}
                if 'interval_seconds' in payload:
                    seconds=payload['interval_seconds']
                    if kind not in ('chat','help') or type(seconds) is not int or not 10<=seconds<=3600:
                        raise ValueError('Interval must be 10-3600 seconds (chat or Help only)')
                    changes['interval_seconds']=seconds
                    if kind=='help':
                        with self.ctl.lock:
                            self.ctl.conf.setdefault('help',{})['interval_seconds']=seconds
                            self.ctl.save()
                for field,high in (('utc_hour',23),('utc_minute',59)):
                    if field in payload:
                        value=payload[field]
                        if type(value) is not int or not 0<=value<=high or kind not in ('calendar','mail','task_list','notice'):
                            raise ValueError(field+' must be 0-'+str(high))
                        changes[field]=value
                if 'utc_hours' in payload:
                    hours=payload['utc_hours']
                    if (kind!='task_list' or not isinstance(hours,list) or not 1<=len(hours)<=8
                            or any(type(h) is not int or not 0<=h<=23 for h in hours)):
                        raise ValueError('Task list hours must be 1-8 numbers between 0 and 23')
                    changes['utc_hours']=sorted(set(hours))
                # Stored as a local override: HotBot's copy is re-synced every few seconds
                # and used to silently undo toggles made here.
                self.ctl.control.override_schedule(kind,**changes)
            elif path == "/api/help_template":
                ctl.save_help_template(payload.get("crop"))
            elif path == "/api/help_icon_test":
                self.send_json(ctl.help_icon_test())
                return
            elif path == "/api/human_settings":
                ctl.set_human_settings(payload)
            elif path == "/api/help_settings":
                ctl.set_help_settings(payload)
            elif path == "/api/ron_alerts_all":
                names=[x['name'] for x in self.ctl.control.alert_list()]
                self.ctl.control.set_all_alerts(payload.get('enabled'),names)
            elif path == "/api/help_check":
                self.send_json(ctl.help_check())
                return
            elif path == "/api/help_enable":
                ctl.set_help_enabled(payload.get("enabled"), payload.get("marker"))
            elif path == "/api/world_chat_region":
                ctl.set_world_chat_region(payload.get('crop'))
            elif path == "/api/rescue_enable":
                ctl.set_rescue(payload.get("enabled"))
            elif path == "/api/world_chat_enable":
                ctl.set_world_chat_enabled(payload.get('enabled'))
            elif path == "/api/mail_detail_marker":
                ctl.set_mail_detail_marker(payload.get("category", ""), payload.get("marker", ""))
            else:
                self.send_json({"error": "Not found"}, 404)
                return
            self.send_json({"ok": True})
        except (ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError, OSError) as exc:
            LOG.exception("POST request failed")
            self.send_json({"error": str(exc)}, 400)

    def log_message(self, fmt, *args):
        LOG.info("%s %s", self.address_string(), fmt % args)


def serve(controller: LocalController, host="0.0.0.0", port=8765, secret=None):
    http = ThreadingHTTPServer((host, port), Handler)
    http.controller = controller
    http.secret = secret or key_or_create()
    offline = threading.Thread(target=controller.offline_ocr_loop, name="ron-offline-monitor-ocr", daemon=True)
    offline.start()
    link_thread = threading.Thread(target=controller.link.run, args=(controller.stop_flag,),
                                   name='ron-hotbot-link',daemon=True)
    link_thread.start()
    worker = threading.Thread(target=controller.monitor_loop, name="ron-local-monitor", daemon=True)
    worker.start()
    preview_worker = threading.Thread(target=controller.world_preview_capture_loop,
                                      name="ron-world-chat-preview-queue", daemon=True)
    preview_worker.start()
    healer_worker = threading.Thread(target=controller.help_loop, name="ron-fast-alliance-help", daemon=True)
    healer_worker.start()
    report = controller.survey_report
    if isinstance(report, dict) and report.get("processing_readings") and report.get("run_id"):
        folder = Path(controller.conf["data_dir"]) / "surveys" / report["run_id"]
        if (folder / "report.json").is_file():
            threading.Thread(target=controller._process_survey_evidence,
                             args=(folder, report["run_id"]), name="ron-resume-ocr", daemon=True).start()
    try:
        http.serve_forever(poll_interval=.5)
    finally:
        controller.stop_flag.set()
        http.server_close()
        worker.join(timeout=10)
        healer_worker.join(timeout=10)
        preview_worker.join(timeout=10)
        offline.join(timeout=10)
        link_thread.join(timeout=2)
        controller.journal.close()
        controller.control.close()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    controller = LocalController(CONFIG_PATH)
    LOG.info("Pi-only dashboard starting; monitor=%s", controller.conf["monitor_enabled"])
    serve(controller)


if __name__ == "__main__":
    main()
