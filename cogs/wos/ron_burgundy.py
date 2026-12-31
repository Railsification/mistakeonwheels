# cogs/wos/ron_burgundy.py
from __future__ import annotations
__version__ = '1.20.0'
"""HotBot-side Ron control; the Raspberry Pi initiates every connection.

Ron is configured independently in every HotBot guild. Existing Pi clients
that omit guild_id continue to work; their observations fan out to configured
guilds, each with independent alerts, jobs and council feature channels.

v1.5.0: no guild is "primary" for Ron any more. WoS Alliance Chat readings and
Pi capabilities fan out to every configured guild, /ron chat_send and
/ron chat_recent work in every configured guild, and one shared tablet job queue
is de-duplicated across guilds. Adds simple `!ron ...` prefix commands for
everyday use and Help All controls (Discord and an officer-armed WoS chat form).
v1.11.8: a newer scanner can redo a scan for 24 hours instead of 6.
v1.20.0: The planner's scan and shared plans answer pages on other sites too (CORS), so the copy of the
planner on GitHub Pages works for people whose internet can't find HotBot's Railway link.
v1.19.0: Shared alliance plans on the /map planner: anyone with the link saves an alliance's plan for
everyone (/map/plan/<tag>), every alliance can see every plan, and the last 30 saves of each are kept to go back to.
v1.18.0: The territory planner is served at HotBot's own /map link, so anyone can open it without a Claude
account, and it loads the latest banner scan from /map/banners.json by itself.
v1.17.0: Banner sweep views are read on the Pi (scanner 1.30.0+); HotBot only merges the names it is sent,
so the sweep no longer uses Railway CPU or uploads screenshots. Pictures from older scanners still work.
v1.16.0: Alliance Chat is no longer copied into Discord (it is still read for in-game !ron commands and
/ron chat_recent). Each sweep view reply carries the X:Y HotBot read, so Ron corrects where he is.
v1.15.1: HotBot reads the game's X:Y off each sweep view and places banners from it.
v1.15.0: banner sweep resumes: HotBot keeps the banners and the 10-tile cells already covered until a sweep
finishes, sends only the cells left, and posts banners.json even when a run stops part way.
v1.14.1: banner sweep runs again once (its first run hit the 96 KB upload limit); HotBot reports the words it saw on each view.
v1.14.0: Ron Pi on GitHub with automatic releases. Rescue mode is OFF unless turned on (`!ron rescue on|off|status`
or the Pi dashboard switch); the scanner only rescues when it is on. Map scans run only when asked (no automatic
banner sweep, no automatic retry when the scanner updates). Full chat check every 5 minutes (saved 2-minute
settings move to 5). Discord posts once per version when HotBot, the Pi or the map scanner updates.
v1.13.6: rescue stage 'chat' (Ron closed the chat screen).
v1.13.5: rescue stage 'cancel' (Ron tapped Cancel on the Quit game? box).
v1.13.4: rescue stage 'world' (Ron tapped the World button).
v1.13.3: the rescue picture and the banner sweep reads were refused as too large (413) by the 96 KB
request limit; both now stream the picture in like the map pictures do.
v1.13.2: POST /ron/rescue/image posts what the tablet shows in Ron's channels (at most one every 5 minutes).
v1.13.1: rescue 'look' reports are only logged, never posted. A failed automatic banner sweep is no longer
retried each time a newer scanner arrives (it kept Ron's monitor paused for hours).
v1.13.0: POST /ron/rescue. The Pi's rescue watchdog (map scanner 1.19.0) reports when it woke the tablet,
opened the game, pressed Back or reopened the game to get Ron home; each is posted in Ron's channels.
v1.12.1: Ron types "Ron: Help All is now ON/OFF" in Alliance Chat whenever the Pi reports that
Help All actually switched (from Discord, WoS chat or the dashboard), so the alliance can see it.
v1.12.0: `!ron map banners` sweeps every bit of land at the close zoom where each banner shows its
"[TAG]Alliance Banner" name. HotBot reads the names with tesseract as the views arrive and posts
banners.json at the end, for the territory planner. Runs once by itself when scanner 1.18.0 reports in.
v1.11.7: `!ron map nodes` follows the new APX roads.
v1.11.6: needs scanner 1.17.3, which does not mistake dark ground at night for a button.
v1.11.5: needs scanner 1.17.2, which checks the Resources panel before it starts on the nodes.
v1.11.4: needs scanner 1.17.1, which is not fooled by white map labels.
v1.11.3: needs scanner 1.17.0, which cannot drift into the next state while looking for nodes.
v1.11.2: needs scanner 1.16.1, which goes one zoom step closer for the nodes.
v1.11.1: `!ron map nodes` photographs the land along MAP_NODE_ROUTE at the zoom that shows resource nodes.
v1.11.0: `!ron map nodes` looks for alliance resource nodes.
v1.10.8: needs scanner 1.14.0, which survives adb dropping out mid-scan.
v1.10.7: needs scanner 1.13.1, which goes back for gaps in the map.
v1.10.6: a map scan finished by a scanner that is now too old is done again by the newer one, once.
v1.10.5: map scans need scanner 1.12.0, which photographs the state overview.
v1.10.4: the private link also keeps the zoom steps (-01, -02 ... before .jpg).
v1.10.3: the map scanner's latest view of the tablet is kept as one picture behind a private link in the bot log.
v1.10.2: map scans hand over to scanner 1.10.0, which reads the map coordinates without tesseract.
v1.10.1: a scan running on a scanner older than MAP_SCANNER_MIN is handed over to the newer one.
v1.10.0: a map scan ends with ONE message and one ZIP (attached when small enough, otherwise a private
download link that works for 3 days). No pictures are posted along the way.
v1.9.2: map scan waits are much shorter (acts as soon as the Pi confirms a monitor switch, tells the
scanner at once about a newer version) and `!ron map status` says what is happening now.
v1.9.1: map scan recovery also covers a tablet or adb that does not answer, a failed scan starts again
by itself when a newer scanner arrives on the Pi, and every scan step is written to the bot log.
v1.9.0: `!ron map` photographs the whole state map. HotBot pauses the Pi monitor, the Pi scanner
(tools/ron_map) scrolls the map and sends the pictures, HotBot posts them where the command was used
and puts the monitor back how it was. If the tablet is not on the map, Ron's own monitor is switched
on to bring it back, then the scan starts again by itself. State survives restarts.
v1.8.1: no waiting. HotBot posts the daily "Before reset" message on its own clock (default 23:45 UTC,
`!ron daily time`), listing Stamina, Arena, Tyrant likes, stores closing at reset and events ending at
reset. Pi Stamina/Arena notices are folded in, never posted separately. In WoS chat: the @all line,
then one separate line per extra (likes, stores/events ending).
v1.8.0: the daily Stamina and Arena reminders are ONE plain Discord message (no deadline line,
no "action required" banner). In WoS Alliance Chat Ron types one "@all" Stamina + Arena line, then a
separate line only when there is something extra to do (e.g. Tyrant likes, which also joins the
Discord message that day).
v1.7.0: post-Frostdragon-Tyrant "like for gems" reminder. Every day of the like window
(default 3 days, starting the UTC day the Tyrant battle finishes) Ron posts in each Ron channel at
23:45 UTC (15 min before reset) and types one line in WoS Alliance Chat. It starts itself from Pi
Tyrant battle notices, or with `!ron likes start`; adjust with `!ron likes days|time|chat|stop`.
Runs on HotBot alone; no Pi change.
v1.6.1: reminders cover every event: major events + all stores by default, `!ron remind all on`
for the rest, `add`/`remove` per event.
v1.6.0: adjustable event reminders. `!ron remind ...` sets the daily "Event briefing", the
"ends in 24 h / 1 h" warnings (per event or for all), which events get them, and Frostdragon-style
store reminders ("finalise your purchases"). Settings travel to the Pi in `rules['__reminders__']`
and per-event keys, so no protocol change. Sync/rules are otherwise untouched.
v1.5.3: `!ron monitor on|off|status` starts/stops the Pi monitor from Discord (applies even
while the monitor is off).
v1.5.2: Help All from WoS Alliance Chat is OPEN by default (any R4/R5 can type
`!ron helpall on|off` any time). OCR cannot prove a sender's rank, so `!ron helpall lock`
restricts it to Discord officers and `unlock` reopens it. `arm [min]` still opens a locked window.
v1.5.1: `!ron dashboard` and `/ron dashboard` privately give officers the Pi dashboard link
(kept in memory only, never saved to disk).
"""
import asyncio
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import time
from pathlib import Path
from datetime import datetime, timezone, timedelta, date as date_cls, time as time_cls
from typing import Any

import discord
from aiohttp import web
from discord import app_commands
from discord.ext import commands

from core.command_scope import bind_public_cog
from core.storage import (configured_guild_ids, global_json_path, load_global_json, load_guild_json,
                          save_global_json, save_guild_json, primary_data_guild_id)
from core.logger import info, err

DATA = 'ron_control.json'
# One tablet, so one map scan at a time for the whole bot (global, not per guild).
MAP_DATA = 'ron_map_scan.json'
MAP_ACTIVE = ('queued', 'running', 'recovering')
MAP_PAUSE_LIMIT = timedelta(minutes=4)    # wait this long for the monitor to report OFF
MAP_RECOVER_TIME = timedelta(seconds=100)   # give Ron's own navigation this long to find the map
MAP_QUEUE_LIMIT = timedelta(minutes=15)   # nobody collected it
MAP_SILENT_LIMIT = timedelta(minutes=12)  # scanner went quiet
MAP_MAX_RECOVERIES = 3
MAP_SCANNER_MIN = '1.17.5'                # a scan on anything older restarts on the newer scanner
# State tiles: the new APX roads and hive site in state 2222 (December 2026).
MAP_NODE_ROUTE = [
 [[598, 332], [647, 374], [696, 374], [738, 416], [794, 465], [808, 485]], [[700, 400], [700, 435], [760, 435], [760, 400]],
 [[318, 655], [318, 577], [262, 521], [234, 490], [178, 465], [143, 430], [143, 330], [143, 240], [143, 160]],
 [[171, 250], [237, 262], [290, 300], [320, 325]], [[143, 430], [143, 520]],
]
MAP_BANNER_DATA = 'ron_map_banners.json'
MAP_BANNER_TAG = 'sweep-2'                 # the banner sweep runs by itself once for each tag
MAP_LABEL_LIFT = .035                      # a name sits this far (share of screen height) below its banner


def scanner_version(name):
 """(1, 18, 0) from 'ron-map-scan/1.18.0'; (0, 0, 0) for anything else."""
 found = re.fullmatch(r'ron-map-scan/(\d+)\.(\d+)\.(\d+)', str(name or ''))
 return tuple(map(int, found.groups())) if found else (0, 0, 0)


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


def read_view(data):
 """Tesseract over one close-up view, three ways: [(tag, kind, x, y)] and the picture size."""
 import pytesseract
 from PIL import Image
 import numpy as np
 img = Image.open(io.BytesIO(data)).convert('RGB')
 a = np.asarray(img)
 found, seen = [], []
 gray = img.convert('L')
 passes = ((gray.resize((int(img.width * 1.5), int(img.height * 1.5))), 1.5),     # reads most names
           (Image.fromarray(255 - a[:, :, 0]), 1.0),                              # yellow and white names
           (Image.fromarray(np.where(a.max(2) >= 212, 0, 255).astype(np.uint8)), 1.0))
 spot = None
 for pic, k in passes:
  d = pytesseract.image_to_data(pic, config='--psm 11', output_type=pytesseract.Output.DICT)
  words = [{'text': t, 'left': l / k, 'top': tp / k, 'width': w / k, 'height': h / k}
           for t, l, tp, w, h in zip(d['text'], d['left'], d['top'], d['width'], d['height']) if str(t).strip()]
  seen += [v['text'] for v in words if len(v['text']) > 3 and v['text'] not in seen]
  if spot is None:
   low = ' '.join(v['text'] for v in sorted(words, key=lambda v: (round(v['top'] / 20), v['left'])) if v['top'] > .7 * img.height)
   hit = re.search(r'X\s*[:;.]?\s*(\d{1,4})\D{0,4}Y\s*[:;.]?\s*(\d{1,4})', low)
   if hit and int(hit.group(1)) < 1200 and int(hit.group(2)) < 1200:
    spot = (int(hit.group(1)), int(hit.group(2)))
  for f in parse_labels(words):
   if not any(g[1] == f[1] and abs(g[2] - f[2]) < 60 and abs(g[3] - f[3]) < 25 for g in found):
    found.append(f)
 return found, img.size, seen, spot


def merge_labels(items, found, at, off, size):
 """Add names read on one view to items [[tag, kind, x, y, seen, votes]]. Returns how many were read.

 The same banner shows on several views; its tag is whatever was read most often."""
 w, h = size
 for tag, kind, px, py in found:
  dx, dy = px - w / 2, py - h / 2 - MAP_LABEL_LIFT * h
  x = at[0] + off[0][0] * dx + off[0][1] * dy
  y = at[1] + off[1][0] * dx + off[1][1] * dy
  for it in items:
   if it[1] == kind and max(abs(it[2] - x), abs(it[3] - y)) <= 2.5:
    while len(it) < 6:
     it.append({it[0]: it[4]})
    it[2], it[3], it[4] = (it[2] * it[4] + x) / (it[4] + 1), (it[3] * it[4] + y) / (it[4] + 1), it[4] + 1
    it[5][tag] = it[5].get(tag, 0) + 1
    it[0] = max(it[5], key=it[5].get)
    break
  else:
   items.append([tag, kind, x, y, 1, {tag: 1}])
 return len(found)


MAP_USABLE = (.06, .14, .94, .80)          # same as the scanner's USABLE


def covered_cells(at, off, size, cell=10):
 """10-tile cells whose middle was inside the usable part of one view."""
 import numpy as np
 w, h = size
 m = np.array(off, float)
 try:
  inv = np.linalg.inv(m)
 except np.linalg.LinAlgError:
  return set()
 x0, y0, x1, y1 = MAP_USABLE
 corners = [m @ np.array([x * w - w / 2, y * h - h / 2]) + np.array(at) for x in (x0, x1) for y in (y0, y1)]
 lo, hi = np.min(corners, 0), np.max(corners, 0)
 out = set()
 for cy in range(max(0, int(lo[1] // cell)), min(119, int(hi[1] // cell)) + 1):
  for cx in range(max(0, int(lo[0] // cell)), min(119, int(hi[0] // cell)) + 1):
   px = inv @ (np.array([(cx + .5) * cell, (cy + .5) * cell]) - np.array(at)) + np.array([w / 2, h / 2])
   if x0 * w <= px[0] <= x1 * w and y0 * h <= px[1] <= y1 * h:
    out.add(f'{cx},{cy}')
 return out


def cells_left(runs, done):
 """Land cell runs [[row, first, last]] without the cells in done ('x,y' strings)."""
 out = []
 for row, a, b in runs:
  start = None
  for c in range(a, b + 2):
   keep = c <= b and f'{c},{row}' not in done
   if keep and start is None:
    start = c
   if not keep and start is not None:
    out.append([row, start, c - 1])
    start = None
 return out


def banners_file(items, made):
 """What the territory planner loads."""
 rows = [[it[0], it[1], round(it[2]), round(it[3])] for it in items]
 return json.dumps({'made': made, 'banners': [[t, x, y] for t, k, x, y in rows if k == 'Banner'],
                    'other': [r for r in rows if r[1] != 'Banner']}, separators=(',', ':')).encode()


MAP_RETRY_WINDOW = timedelta(hours=24)     # a newer scanner may retry a scan that failed this recently
MAP_IMAGE_MAX = 8 * 1024 * 1024
MAP_ZIP_MAX = 250 * 1024 * 1024           # the Railway volume is 500 MB
MAP_ZIP_KEEP = timedelta(days=3)
MAP_ATTACH_MAX = 9 * 1024 * 1024          # Discord's limit for a normal server is 10 MB
JOBS = {'calendar', 'mail', 'task_list', 'chat', 'help', 'notice', 'personal', 'chat_send'}
# Jobs that carry their own payload and are never offered as a plain /ron check.
RON_GLOBAL = 'ron_shared.json'                # rescue mode and announced versions (one Pi for every guild)
RESCUE_STAGES = {
 'opened': 'The game was not on screen, so Ron opened it.',
 'back': 'A box was open over the game, so Ron pressed Back to close it.',
 'world': 'The tablet was not on the World Map, so Ron tapped the World button.',
 'cancel': 'Ron tapped Cancel on the Quit game? box.',
 'chat': 'Ron closed the chat screen.',
 'restarted': 'Ron closed and reopened the game to get back to the World Map.',
 'stuck': 'Ron cannot get the tablet back to the World Map.',
 'home': 'The tablet is back on the World Map.',
 'look': '',
}
CONTROL_JOBS = {'help_control', 'monitor_control'}
ALL_JOBS = JOBS | CONTROL_JOBS
HELPALL_ARM_MAX_MINUTES = 24 * 60
HELPALL_ARM_DEFAULT_MINUTES = 30
DEFAULT_SCHEDULE = {
 'calendar': {'enabled': True, 'cadence': 'daily', 'utc_hour': 0, 'utc_minute': 5},
 'mail': {'enabled': True, 'cadence': 'hourly', 'utc_minute': 0},
 'task_list': {'enabled': True, 'cadence': 'hybrid', 'utc_hours': [1,7,13,19], 'utc_minute': 15},
 'chat': {'enabled': True, 'cadence': 'periodic', 'interval_seconds': 300},
 'help': {'enabled': False, 'cadence': 'periodic', 'interval_seconds': 600},
 'notice': {'enabled': True, 'cadence': 'every_other_hour', 'utc_minute': 20},
 'personal': {'enabled': False, 'cadence': 'trigger'},
}
DEFAULT_ALERTS = {
 'Foundry Battle': True, 'Canyon Clash': True, 'Bear Hunt': True,
 'Fortress Battles': True, 'Crazy Joe': True, 'Alliance Championship': True,
 "Dragonborn's Truck": False, 'Frostwind Journey': False,
 'Frostdragon Tyrant': True, 'Tundra Arms League': True, 'Sunfire Castle': True,
 "Dragonborn's Truck — spend reminder": True,
 'Task List': False, 'Alliance Mail': False, 'System Mail': False,
 'Arena': True, 'Stamina': True,
 'Treasure Hunter': True, 'Tundra Trading Station': True,
 'Brothers in Arms': True, 'Mercenary Prestige': True,
}


# After a Frostdragon Tyrant battle the alliance can "like" the Tyrant for gems
# for a few days. Ron reminds 15 minutes before each daily reset in that window.
TYRANT_LIKES_DEFAULTS = {'on': True, 'chat': True, 'days': 3, 'hour': 23, 'minute': 45,
                         'start_date': None, 'stopped_date': None, 'source': '',
                         'updated_utc': None, 'sent': {}}
TYRANT_LIKES_TITLE = 'Frostdragon Tyrant likes'
TYRANT_LIKES_CHAT = 'Before reset: like the Frostdragon Tyrant for free gems.'
TYRANT_LIKES_LINE = 'Like the Frostdragon Tyrant for free gems (day {n} of {days})'
# Daily reset reminders from the Pi are combined into one message per UTC day.
DAILY_RESET_ITEMS = {'Stamina': ('Collect your Stamina and Intel rewards', 'collect your Stamina and Intel'),
                     'Arena': ('Use your Arena attempts', 'use your Arena attempts')}
DAILY_RESET_DEFAULTS = {'on': True, 'hour': 23, 'minute': 45, 'chat': True}
DAILY_STORE_NAME = re.compile(r'\b(store|shop|trading|market|exchange)\b', re.I)
DAILY_RESET_EXTRA = re.compile(r'\b(store|shop)\b', re.I)
TYRANT_BATTLE_TITLE = re.compile(r'frost\s*dragon\s+tyrant', re.I)
# Pi notices about the Tyrant store, sign-up or event end are not the battle itself.
TYRANT_NOT_BATTLE = re.compile(r'\b(end|ends|ending|ended|store|shop|spend|purchase|closes?|sign[ -]?up|regist\w*)\b', re.I)


def tyrant_likes_cfg(b):
 """Saved like-window settings merged over the defaults, with sane types."""
 saved = b.get('tyrant_likes') if isinstance(b.get('tyrant_likes'), dict) else {}
 cfg = {**json.loads(json.dumps(TYRANT_LIKES_DEFAULTS)), **saved}
 cfg['on'], cfg['chat'] = bool(cfg['on']), bool(cfg['chat'])
 for key, low, high, fallback in (('days', 1, 14, 3), ('hour', 0, 23, 23), ('minute', 0, 59, 45)):
  value = cfg.get(key)
  cfg[key] = value if type(value) is int and low <= value <= high else fallback
 for key in ('start_date', 'stopped_date'):
  if not (isinstance(cfg.get(key), str) and PLAN_DATE.fullmatch(cfg[key])):
   cfg[key] = None
 cfg['sent'] = {k: v for k, v in cfg['sent'].items() if isinstance(k, str)} if isinstance(cfg['sent'], dict) else {}
 return cfg


def tyrant_like_due(cfg, now):
 """UTC day (YYYY-MM-DD) whose like reminder is due now, or None.

 Due from the configured time until that day's 00:00 UTC reset, once per day,
 for `days` consecutive UTC days starting on the battle's UTC day.
 """
 if not cfg.get('on') or not cfg.get('start_date'):
  return None
 start = date_cls.fromisoformat(cfg['start_date'])
 today = now.astimezone(timezone.utc).date()
 if not 0 <= (today - start).days < cfg['days']:
  return None
 if now < datetime.combine(today, time_cls(cfg['hour'], cfg['minute']), timezone.utc):
  return None
 return None if today.isoformat() in cfg['sent'] else today.isoformat()


def tyrant_like_number(cfg, day):
 """Day number inside the like window for a UTC day not yet reminded, else None."""
 if not cfg.get('on') or not cfg.get('start_date') or day in cfg['sent']:
  return None
 n = (date_cls.fromisoformat(day) - date_cls.fromisoformat(cfg['start_date'])).days + 1
 return n if 1 <= n <= cfg['days'] else None


def daily_reset_day(kind, data, now=None):
 """(UTC day, reset time) for a Pi daily Stamina/Arena reminder, else None."""
 if kind != 'notification' or not isinstance(data, dict) or data.get('title') not in DAILY_RESET_ITEMS:
  return None
 if data.get('action_required') is not True:
  return None
 deadline = parsed_utc(data.get('deadline_utc'))
 now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
 if deadline is None or (deadline.hour, deadline.minute, deadline.second) != (0, 0, 0):
  return None
 if not timedelta(0) < deadline - now <= timedelta(hours=2):
  return None
 day = (deadline - timedelta(days=1)).date().isoformat()
 if data.get('event_date') not in (None, day):
  return None
 return day, deadline


def daily_reset_cfg(b):
 saved = b.get('daily_reset_cfg') if isinstance(b.get('daily_reset_cfg'), dict) else {}
 cfg = {**DAILY_RESET_DEFAULTS, **saved}
 cfg['on'], cfg['chat'] = bool(cfg['on']), bool(cfg['chat'])
 for key, high, fallback in (('hour', 23, 23), ('minute', 59, 45)):
  if not (type(cfg.get(key)) is int and 0 <= cfg[key] <= high):
   cfg[key] = fallback
 return cfg


def ending_at_reset(b, reset):
 """(stores closing, events ending) at this reset, from verified calendar end times."""
 stores, events, seen = [], [], set()
 for e in (b.get('events') or {}).values():
  if not isinstance(e, dict) or e.get('time_evidence') != 'detail_popup' or e.get('duration_source') == 'rule':
   continue
  title = str(e.get('title') or '').strip()
  end = parsed_utc(e.get('end_utc'))
  if not safe_title(title) or end is None or title.casefold() in seen:
   continue
  if not reset - timedelta(hours=1) < end <= reset + timedelta(minutes=5):
   continue
  rule = (b.get('rules') or {}).get(title)
  rule = rule if isinstance(rule, dict) else {}
  # Officers' mutes: the whole event, or only its end warnings.
  if b['alerts'].get(title) is False and rule.get('end_on') is not True:
   if not (DAILY_STORE_NAME.search(title) or rule.get('kind') == 'shop'):
    continue
  if b['alerts'].get(title + ' — ending reminder') is False or rule.get('end_on') is False:
   continue
  store = bool(DAILY_STORE_NAME.search(title) or rule.get('kind') == 'shop' or 'shop_window_hours' in rule)
  if is_battle_slot_event(title) and not store:
   continue  # a battle's calendar cycle end is not a real deadline
  seen.add(title.casefold())
  (stores if store else events).append(title)
 return sorted(stores), sorted(events)


def daily_reset_chat(titles):
 """The single @all Alliance Chat line for the combined daily reminder."""
 parts = [DAILY_RESET_ITEMS[t][1] for t in ('Stamina', 'Arena') if t in titles]
 if not parts:
  return None
 text = '@all Before reset: ' + ', and '.join(parts) + '.'
 return text if CHAT_TEXT.fullmatch(text) else None


def tyrant_battle_day(kind, data, now):
 """UTC day a Pi-reported Tyrant battle finishes, or None if this is not one."""
 if kind not in ('task', 'notification') or not isinstance(data, dict):
  return None
 title = str(data.get('title') or '')
 text = ' '.join(str(data.get(k) or '') for k in ('title', 'summary', 'purpose', 'text'))
 if (not TYRANT_BATTLE_TITLE.search(title) or 'like' in title.casefold()
     or data.get('currency') or TYRANT_NOT_BATTLE.search(text)):
  return None
 battle = parsed_utc(data.get('deadline_utc')) or parsed_utc(data.get('start_utc'))
 if battle is None or not (now - timedelta(days=2) <= battle <= now + timedelta(days=3)):
  return None
 # A battle runs well under an hour; one starting at 23:30 UTC finishes the next day.
 return (battle + timedelta(hours=1)).date().isoformat()


def utcnow():
 return datetime.now(timezone.utc).isoformat()


def baseline():
 return {'schema': 1, 'revision': 1, 'alerts': dict(DEFAULT_ALERTS),
         'schedules': json.loads(json.dumps(DEFAULT_SCHEDULE)), 'rules': {}, 'jobs': [],
         'events': {}, 'receipts': {}, 'updated_ids': {}, 'research': {},
         'channel_id': 0, 'last_seen': None, 'deliveries': {},
         'event_baseline_at': None, 'plans': {}, 'plan_editors': [], 'proposals': {},
         'chat_messages': {}, 'chat_command_seen': {}, 'bridge_capabilities': {},
         'helpall': {'chat_locked': False, 'armed_until': None, 'armed_by': '', 'desired': None,
                     'updated_utc': None, 'updated_by': ''},
         'tyrant_likes': json.loads(json.dumps(TYRANT_LIKES_DEFAULTS)),
         'daily_reset': {}, 'daily_reset_cfg': dict(DAILY_RESET_DEFAULTS)}


def normalize(raw):
 b = baseline()
 if isinstance(raw, dict):
  for k in b:
   if k not in raw:
    continue
   # last_seen begins as None but becomes an ISO-8601 string after Pi polls.
   # Comparing only against the baseline type discarded the persisted timestamp.
   if k in ('last_seen', 'event_baseline_at'):
    if raw[k] is None or isinstance(raw[k], str):
     b[k] = raw[k]
   elif isinstance(raw[k], type(b[k])):
    b[k] = raw[k]
 # Preserve explicit per-server choices, but pick up newly added alert types.
 b['alerts'] = {**DEFAULT_ALERTS, **b['alerts']}
 # Legacy guilds saved task_list as trigger-only. Keep their enabled toggle,
 # but migrate the scan cadence to include periodic checks.
 saved_task = b['schedules'].get('task_list')
 if isinstance(saved_task, dict):
  task = {**DEFAULT_SCHEDULE['task_list'], **saved_task}
  if task.get('cadence') == 'trigger':
   task['cadence'] = 'hybrid'
  b['schedules']['task_list'] = task
 # The full chat check moved from every 2 minutes to every 5 (random 4-6 on the Pi).
 # Only the old default moves; any other saved choice is kept.
 saved_chat = b['schedules'].get('chat')
 if isinstance(saved_chat, dict) and saved_chat.get('interval_seconds') == 120:
  b['schedules']['chat'] = {**saved_chat, 'interval_seconds': 300}
 b['tyrant_likes'] = tyrant_likes_cfg(b)
 return b


def safe_title(s):
 return isinstance(s, str) and 1 <= len(s.strip()) <= 110 and '\n' not in s


def parsed_utc(value):
 if not isinstance(value, str) or not value.strip():
  return None
 try:
  date = datetime.fromisoformat(value.strip().replace('Z', '+00:00'))
  return date.astimezone(timezone.utc) if date.tzinfo else None
 except ValueError:
  return None


def event_is_current(data, now=None):
 """Never announce an expired or stale scan as a current event."""
 # Pre-v2.5.3 cached event dates do not prove what time a game popup showed.
 if data.get('time_evidence') != 'detail_popup' or data.get('status') != 'times_from_popup':
  return False
 now = now or datetime.now(timezone.utc)
 observed = parsed_utc(data.get('observed_utc'))
 if observed is None or not (-timedelta(minutes=5) <= now-observed <= timedelta(hours=6)):
  return False
 end = parsed_utc(data.get('end_utc'))
 if end is not None:
  return end > now
 visible_end = data.get('visible_end_date')
 if isinstance(visible_end, str):
  try:
   return datetime.fromisoformat(visible_end[:10]).date() >= now.date()
  except ValueError:
   pass
 start = parsed_utc(data.get('start_utc'))
 if start is not None:
  return start > now
 visible_start = data.get('visible_start_date')
 if isinstance(visible_start, str):
  try:
   return datetime.fromisoformat(visible_start[:10]).date() >= now.date()
  except ValueError:
   pass
 return False


# A calendar popup for these activities describes an event cycle or a
# registration window. The actual battle/session times come from the Task List
# or the alliance-selected slot, never the Calendar start/end timestamp.
BATTLE_SLOT_EVENTS = frozenset({
 'foundry battle', 'canyon clash', 'tundra arms league',
 'frostdragon tyrant', 'sunfire castle', 'fortress battles',
 'alliance championship',
})


def is_battle_slot_event(title):
 return str(title).casefold().strip() in BATTLE_SLOT_EVENTS


def event_changes(previous, data):
 fields = ('start_utc', 'end_utc', 'visible_start_date', 'visible_end_date')
 return [field for field in fields if previous.get(field) != data.get(field)]


def alert_text(title, data):
 """None means intentionally silent, not a delivery failure."""
 safe = discord.utils.escape_mentions(str(title)[:110])
 if data.get('currency'):
  if data.get('expiry_confirmed') is not True:
   return None
  expire = parsed_utc(data.get('end_utc'))
  if expire is None or expire <= datetime.now(timezone.utc):
   return None
  currency = discord.utils.escape_mentions(str(data['currency'])[:80])
  return f'**WoS · {safe}**\nSpend remaining **{currency}** before <t:{int(expire.timestamp())}:F>. This is a confirmed final-spending reminder near closing time.'
 if data.get('notice_type') == 'ron_note':
  value=' '.join(str(data.get('text') or '').split())
  if not value:return None
  return discord.utils.escape_mentions(value[:400])
 if data.get('notice_type') == 'rescue':
  value=' '.join(str(data.get('text') or '').split())
  if not value:return None
  return '**Ron rescue**\n'+discord.utils.escape_mentions(value[:300])
 if data.get('notice_type') == 'chat_mirror':
  return None   # Alliance Chat is not copied into Discord; copies queued before 1.16.0 stay silent
 if data.get('notice_type') == 'daily_reset':
  # Plain checklist: no deadline line, no "action required" banner.
  lines = [discord.utils.escape_mentions(' '.join(str(x).split())[:200]) for x in data.get('lines') or []]
  lines = [x for x in lines if x]
  if not lines:
   return None
  return '**Before reset**\n' + '\n'.join('• ' + x for x in lines[:8])
 if data.get('notice_type') == 'urgent_text' and data.get('briefing') is True:
  # Daily briefing: keep its line breaks, no "action required" banner.
  text = str(data.get('summary') or '').strip().replace(chr(96)*3, chr(39)*3)
  if not text:
   return None
  return f'**WoS · {safe}**\n' + discord.utils.escape_mentions(text[:1700])
 if data.get('notice_type') == 'urgent_text':
  summary = str(data.get('summary') or '').strip().replace(chr(96)*3, chr(39)*3)
  if not summary:
   return None
  short = discord.utils.escape_mentions(' '.join(summary.split())[:1300])
  deadline = parsed_utc(data.get('deadline_utc'))
  when = f'\nDeadline <t:{int(deadline.timestamp())}:F>' if deadline else ''
  return f'**WoS · {safe}: action required**\n{short}{when}'
 if data.get('notice_type') not in ('new_event', 'schedule_changed'):
  return None
 # Even a one-hour Calendar popup is not evidence of an alliance-selected
 # legion/battle slot. Task List reminders arrive as separate urgent notices.
 if is_battle_slot_event(title):
  return None
 if data.get('status') != 'times_from_popup' or not event_is_current(data):
  return None
 # A seven-day calendar cycle is NOT a week-long Foundry/Canyon/Castle
 # battle. Only announce a verified single-session slot, never a long
 # event-banner span. Phase and deadline notices come from the Pi plugins.
 start_window = parsed_utc(data.get('start_utc'))
 end_window = parsed_utc(data.get('end_utc'))
 if start_window and end_window and end_window-start_window > timedelta(hours=4):
  return None
 start = parsed_utc(data.get('start_utc'))
 # Rule-derived durations are not confirmed end times and must never
 # appear as precise Discord deadlines.
 end = parsed_utc(data.get('end_utc')) if data.get('duration_source') != 'rule' else None
 if start is None and end is None:
  return None
 change = data['notice_type'] == 'schedule_changed'
 header = f'**WoS · {safe} {"schedule changed" if change else "scheduled"}**'
 fields = set(data.get('changed_fields', []))
 details = []
 if start and (not change or 'start_utc' in fields):
  details.append(f'Starts <t:{int(start.timestamp())}:F>')
 if end and (not change or 'end_utc' in fields):
  details.append(f'Ends <t:{int(end.timestamp())}:F>')
 if not details:
  return None
 return header + '\n' + '\n'.join(details)


CHAT_COMMAND = re.compile(r'^!ron\s+(help|status|events|bear|fortress|calendar|mail|task)\s*[.!]?$',re.I)
# Help All control from WoS chat. Anyone can read the state; changing it works only
# while a Discord officer has armed it (see helpall_armed()). OCR never proves WHO
# typed a line, so the authority comes from the Discord officer, not the chat name.
HELPALL_COMMAND = re.compile(r'^!ron\s+help\s*all\s+(on|off|status)\s*[.!]?$',re.I)
CHAT_TEXT = re.compile(r'^[A-Za-z0-9 .,!?@#:/()_+=-]{1,180}$')


def chat_reply(verb, b):
 """Only public, read-only responses; no player authority inferred from OCR."""
 if verb == 'help':
  return 'Ron commands: !ron help, status, events, bear, fortress, helpall status. Officers control scans in Discord.'
 if verb == 'status':
  stamp=parsed_utc(b.get('last_seen'))
  return 'Ron connected to Discord.' if stamp and datetime.now(timezone.utc)-stamp < timedelta(minutes=5) else 'Ron is reconnecting.'
 if verb == 'events':
  count=sum(bool(isinstance(e,dict) and e.get('time_evidence')=='detail_popup' and event_is_current(e))
            for e in b.get('events',{}).values())
  return (f'Ron has {count} recently confirmed event window(s); Discord /ron events has details.'
          if count else 'No verified event times right now; ask an officer to check Discord.')
 if verb in ('bear','fortress'):
  return 'Please check your alliance schedule or ask an R4 for confirmed times.'
 return 'For security, only Discord officers can request tablet scans.'


def helpall_armed(b, now=None):
    """True while a Discord officer has opened a temporary Help All chat window."""
    row = b.get('helpall') if isinstance(b, dict) else None
    until = parsed_utc(row.get('armed_until')) if isinstance(row, dict) else None
    return bool(until and until > (now or datetime.now(timezone.utc)))


def helpall_chat_allowed(b, now=None):
    """WoS chat may change Help All unless an officer locked it (and no window is open)."""
    row = b.get('helpall') if isinstance(b, dict) else None
    locked = bool(row.get('chat_locked')) if isinstance(row, dict) else False
    return (not locked) or helpall_armed(b, now)


_ASCII_FIXES = str.maketrans({
 '\u2018': None, '\u2019': None, '\u201c': None, '\u201d': None, '`': None,
 '\u2013': '-', '\u2014': '-', '\u2026': '...', '\u00a0': ' ',
 '\n': ' ', '\r': ' ', '\t': ' ',
})
CHAT_TEXT_HELP = ('Use 1-180 characters: letters, numbers, spaces and . , ! ? @ # : / ( ) _ + = - only '
                  '(apostrophes and quotes are removed automatically).')


def wos_chat_text(message):
    """Normalise a Discord message into what the tablet keyboard can type, or None."""
    if not isinstance(message, str):
        return None
    cleaned = ' '.join(message.translate(_ASCII_FIXES).split())
    return cleaned if CHAT_TEXT.fullmatch(cleaned) else None


def expire_stale_jobs(b, now=None):
    """Mark queued/running tablet-message jobs past their expiry as failed.

    Without this a message the Pi never collected stayed 'queued' for ever and
    blocked every later /ron chat_send ("already queued").  Returns True if changed.
    """
    now = now or datetime.now(timezone.utc)
    changed = False
    for job in b.get('jobs', []):
        if (isinstance(job, dict) and job.get('kind') in ('chat_send', 'help_control', 'monitor_control')
                and job.get('state') in ('queued', 'running')):
            expiry = parsed_utc(job.get('expires_utc'))
            if expiry is not None and expiry <= now:
                job['state'] = 'failed'
                job['detail'] = 'Expired before the Pi completed it'
                job['updated_utc'] = utcnow()
                changed = True
    return changed


def routine_chat_reminder(item, now=None):
 """Provide one safe, expiring Alliance Chat copy of the daily Stamina alert.

 No arbitrary Pi/OCR text is ever echoed to game chat. Discord's independently
 configured Ron feature channels continue to receive their normal alert.
 """
 if not isinstance(item, dict) or item.get('kind') != 'notification':
  return None
 data=item.get('data')
 if not isinstance(data, dict) or any((
     data.get('title') != 'Stamina',
     data.get('purpose') != 'daily_stamina',
     data.get('rule_source') != 'daily routine',
     data.get('action_required') is not True,
 )):
  return None
 deadline=parsed_utc(data.get('deadline_utc'))
 now=now or datetime.now(timezone.utc)
 if deadline is None or now.tzinfo is None:
  return None
 if (deadline.hour,deadline.minute,deadline.second,deadline.microsecond) != (0,0,0,0):
  return None
 now=now.astimezone(timezone.utc)
 if not timedelta(0) < deadline-now <= timedelta(hours=1):
  return None
 # The alert belongs to the UTC day that ends at this reset.
 if data.get('event_date') != (deadline-timedelta(days=1)).date().isoformat():
  return None
 message='Stamina reset reminder: collect unclaimed Stamina and Intel rewards before 00:00 UTC.'
 return (message, deadline.isoformat()) if CHAT_TEXT.fullmatch(message) else None


PLAN_EVENTS = {'bia': 'Brothers in Arms', 'svs': 'SvS Preparation'}
PLAN_DATE = re.compile(r'^20\d{2}-\d{2}-\d{2}$')


def validate_alliance_plan(code, start_day, plan_day, instructions):
 '''Require explicit UTC event start and day number, not a guessed schedule.'''
 if code not in PLAN_EVENTS:
  raise ValueError('Event must be bia or svs')
 try:
  parsed = datetime.strptime(start_day, '%Y-%m-%d').date()
 except (TypeError, ValueError):
  raise ValueError('Start must be YYYY-MM-DD (UTC)') from None
 if parsed.year < 2025 or parsed.year > 2035:
  raise ValueError('Start date outside supported range')
 days = 2 if code == 'bia' else 5
 if type(plan_day) is not int or not 1 <= plan_day <= days:
  raise ValueError(f'{code} day must be 1–{days}')
 if not isinstance(instructions,str) or not 8 <= len(instructions.strip()) <= 950:
  raise ValueError('Instructions must be 8–950 characters')
 return start_day, str(plan_day), instructions.strip()


def can_manage(interaction):
 u = interaction.user
 return isinstance(u, discord.Member) and (
  u.guild_permissions.manage_guild or u.guild_permissions.administrator)



# The planner's scan and shared plans may be read and saved from the planner's copy on other sites (GitHub Pages).
PLANNER_CORS = {'Access-Control-Allow-Origin': '*'}

class RonBurgundyCog(commands.Cog):
 ron = app_commands.Group(name='ron', description='Ron Burgundy game monitoring and alerts')
 HELP_META = {
  'title': 'Ron Burgundy monitoring',
  'summary': 'View detected WoS events, control alerts and queue Pi checks.',
  'goal': 'Keep WoS schedule and Discord announcements in sync.',
  'how_to_play': 'Use /council feature_channel_add with feature ron; use /ron events, /ron alert, /ron check, and /ron schedule. Everyday shortcuts: !ron status, !ron say <message>, !ron helpall on|off.',
  'rules': 'Server managers manage their own server. The Pi only pushes changed facts.',
  'details': 'No Discord command accesses the tablet directly; the Pi collects queued requests.',
 }

 def __init__(self, bot):
  self.bot = bot
  self.secret = os.getenv('RON_BRIDGE_SECRET', '').strip()
  # Kept for callers and Pi clients configured before multi-guild support.
  self.guild_id = primary_data_guild_id(bot)
  self.port = int(os.getenv('PORT', '0') or 0)
  self._runner = None
  self._dashboard_link = None  # (url, received_utc); memory only, it contains the Pi's key
  self._lock = asyncio.Lock()
  self._research_lock = asyncio.Lock()
  self._change = asyncio.Event()
  self._likes_task = None
  self._map_task = None
  self._map_posting = set()
  self._map_version = None
  self._rescue_picture_at = None
  bind_public_cog(self, bot)
  # Mark interrupted sends uncertain; never replay them automatically.
  for guild_id in self._guild_ids():
   b = self._read(guild_id)
   changed = False
   for record in b['deliveries'].values():
    if isinstance(record, dict) and record.get('state') == 'sending':
     record['state'] = 'uncertain'
     changed = True
   if changed:
    self._save(b, guild_id)

 def _guild_ids(self):
  """Only HotBot's configured Discord guilds can own Ron data/routes."""
  ids = configured_guild_ids(self.bot)
  if self.guild_id and self.guild_id not in ids:
   ids.insert(0, self.guild_id)
  return list(dict.fromkeys(ids))

 def _read(self, guild_id=None):
  return normalize(load_guild_json(
   int(guild_id or self.guild_id), DATA, baseline()))

 def _save(self, b, guild_id=None):
  save_guild_json(int(guild_id or self.guild_id), DATA, b)

 def _signal(self, b, guild_id=None):
  b['revision'] = int(b['revision']) + 1
  self._save(b, guild_id)
  self._change.set()
  self._change = asyncio.Event()

 async def cog_load(self):
  # The like reminder needs only Discord (plus the Pi for the in-game line),
  # so it runs even when the Pi bridge is not configured.
  self._likes_task = asyncio.create_task(self._tyrant_likes_loop())
  self._map_task = asyncio.create_task(self._map_loop())
  if not self.secret or not self._guild_ids() or not self.port:
   info('Ron bridge inactive: configure RON_BRIDGE_SECRET, guild IDs and Railway PORT')
   return
  app = web.Application(client_max_size=96*1024)
  app.add_routes([
   web.get('/ron/health', self.health),
   web.get('/ron/control', self.control),
   web.post('/ron/sync', self.sync),
   web.post('/ron/research', self.research),
   web.post('/ron/rescue', self.rescue),
   web.post('/ron/rescue/image', self.rescue_image),
   web.get('/ron/map/next', self.map_next),
   web.post('/ron/map/status', self.map_status),
   web.post('/ron/map/image', self.map_image),
   web.post('/ron/map/zip', self.map_zip),
   web.get('/ron/map/file/{name}', self.map_file),
   web.post('/ron/map/read', self.map_read),
   web.get('/map', self.planner_page),                 # anyone with the link, no Claude account needed
   web.get('/map/banners.json', self.planner_banners),
   web.get('/map/plans', self.planner_plans),
   web.get('/map/plan/{tag}', self.planner_plan_get),
   web.post('/map/plan/{tag}', self.planner_plan_save),
  ])
  runner = web.AppRunner(app, access_log=None)
  await runner.setup()
  try:
   await web.TCPSite(runner, host='0.0.0.0', port=self.port).start()
  except Exception:
   await runner.cleanup()
   raise
  self._runner = runner
  info('Ron bridge enabled on Railway PORT (multi-guild)')

 @commands.Cog.listener('on_ready')
 async def announce_release(self):
  """Post once per HotBot Ron version that it is live (saved, so reconnects never repeat it)."""
  try:
   async with self._lock:
    states = {}
    changed = self._note_version('hotbot', __version__,
                                 f'HotBot Ron updated to {__version__} — live on Railway.', states, self._guild_ids())
    for gid in changed:
     self._save(states[gid], gid)
   if changed:
    await self._deliver_pending()
  except Exception as exc:
   err(f'Ron version notice failed: {type(exc).__name__}')

 async def cog_unload(self):
  if self._map_task:
   self._map_task.cancel()
   self._map_task = None
  if self._likes_task:
   self._likes_task.cancel()
   self._likes_task = None
  if self._runner:
   await self._runner.cleanup()
   self._runner = None

 def _auth(self, request):
  header = request.headers.get('Authorization', '')
  if not self.secret or not header.startswith('Bearer ') or not hmac.compare_digest(
   header[7:], self.secret):
   raise web.HTTPUnauthorized()

 async def _manager(self, interaction):
  if interaction.guild_id not in self._guild_ids() or not can_manage(interaction):
   await interaction.response.send_message(
    'Manage Server permission is required in this configured HotBot server.',
    ephemeral=True)
   return False
  return True

 async def health(self, request):
  return web.json_response({'service': 'ron-burgundy', 'version': __version__})

 def _control_revision(self, target_guild=None):
  """Legacy polling revision changes when ANY configured guild changes."""
  if target_guild is not None:
   return self._read(target_guild)['revision']
  gids = self._guild_ids()
  if len(gids) == 1:
   return self._read(gids[0])['revision']
  revisions = [(gid, self._read(gid)['revision']) for gid in gids]
  digest = hashlib.sha256(json.dumps(revisions, separators=(',', ':')).encode()).hexdigest()
  return int(digest[:14], 16)

 def _requested_guild(self, request, source=None):
  """Optional explicitly targeted guild for newer Pi clients.

  A missing guild stays in legacy mode: readings fan out to configured guilds.
  """
  raw = (source.get('guild_id') if isinstance(source, dict) else None)
  if raw is None:
   raw = request.query.get('guild_id')
  if raw is None:
   return None
  try:
   gid = int(raw)
  except (ValueError, TypeError):
   raise web.HTTPBadRequest(text='Invalid guild_id')
  if gid not in self._guild_ids():
   raise web.HTTPBadRequest(text='Unknown guild_id')
  return gid

 async def control(self, request):
  self._auth(request)
  target_guild = self._requested_guild(request)
  try:
   rev = int(request.query.get('revision', '0'))
   wait = min(25, max(0, int(request.query.get('wait', '0'))))
  except ValueError:
   raise web.HTTPBadRequest(text='Invalid query')

  async with self._lock:
   primary = self._read(target_guild)
   pending = any(
    j.get('state') == 'queued'
    for gid in ([target_guild] if target_guild is not None else self._guild_ids())
    for j in self._read(gid)['jobs'] if isinstance(j, dict))
   event = self._change if rev == self._control_revision(target_guild) and not pending and wait else None
  if event:
   try:
    await asyncio.wait_for(event.wait(), timeout=wait)
   except asyncio.TimeoutError:
    pass

  async with self._lock:
   gids = [target_guild] if target_guild is not None else self._guild_ids()
   guilds = {}
   all_jobs = []
   now = datetime.now(timezone.utc)
   for gid in gids:
    b = self._read(gid)
    try:
     stamp = datetime.fromisoformat(b['last_seen']) if b.get('last_seen') else None
    except (TypeError, ValueError):
     stamp = None
    if stamp is None or (now - stamp).total_seconds() > 180:
     b['last_seen'] = utcnow()
     self._save(b, gid)
    if expire_stale_jobs(b):
     self._save(b, gid)
    jobs = [
     {**{'id': j['id'], 'kind': j['kind'], 'guild_id': gid},
      **({'text': j['text'], 'expires_utc': j['expires_utc']}
         if j.get('kind')=='chat_send' else {}),
      **({'enabled': j['enabled'], 'expires_utc': j['expires_utc']}
         if j.get('kind') in ('help_control', 'monitor_control') else {})}
    for j in b['jobs'] if isinstance(j, dict) and j.get('state') == 'queued'
     and isinstance(j.get('id'), str) and j.get('kind') in ALL_JOBS
     and (j.get('kind')!='chat_send' or
          (isinstance(j.get('text'),str) and isinstance(j.get('expires_utc'),str)))
     and (j.get('kind') not in ('help_control', 'monitor_control') or
          (type(j.get('enabled')) is bool and isinstance(j.get('expires_utc'),str)))]
    all_jobs.extend(jobs)
    guilds[str(gid)] = {
     'revision': b['revision'], 'alerts': b['alerts'],
     'schedules': b['schedules'], 'rules': b['rules'], 'jobs': jobs[:12],
     'plans': b['plans']}
   # Keep the original top-level protocol for pre-existing Pi bridge clients.
   primary = self._read(target_guild)
   return web.json_response({
    'revision': self._control_revision(target_guild), 'alerts': primary['alerts'],
    'schedules': primary['schedules'], 'rules': primary['rules'],
    'plans': primary['plans'], 'jobs': all_jobs[:12], 'guilds': guilds,
    'rescue': self._rescue_on(),
   })

 def _apply_update(self, b, item, guild_id):
  """Apply and persist one observation for one guild; return accepted ID."""
  ident = item.get('id')
  kind = item.get('kind')
  data = item.get('data')
  if not isinstance(ident, str) or not re.fullmatch(r'[A-Za-z0-9_-]{10,100}', ident):
   return None
  if kind not in ('event', 'task', 'mail', 'notification', 'reminder', 'status', 'research', 'plan_proposal', 'chat', 'capabilities', 'rescue') or not isinstance(data, dict):
   return None
  if ident in b['updated_ids']:
   return ident
  self._note_tyrant_battle(b, kind, data)

  should_notify = False
  notice = data
  name = str(data.get('title') or kind)
  if kind == 'rescue':
   # The Pi dashboard's Rescue switch. Applied once (in sync), here only acknowledged.
   if type(data.get('enabled')) is not bool:
    return None
  elif kind == 'capabilities':
   capabilities={k:bool(data.get(k)) for k in
       ('chat_capture_enabled','chat_send_calibrated','monitor_enabled',
        'healer_enabled','healer_calibrated')}
   pressed=parsed_utc(data.get('healer_last_pressed_utc'))
   if pressed:capabilities['healer_last_pressed_utc']=pressed.isoformat()
   release=str(data.get('pi_release') or '')
   if re.fullmatch(r'ron-pi-v\d+\.\d+\.\d+', release):
    capabilities['pi_release']=release
   b['bridge_capabilities']=capabilities
  elif kind == 'chat':
   # Alliance Chat is read for in-game !ron commands and kept for /ron chat_recent.
   # It is never copied into Discord. Replies to in-game commands are decided once
   # per reading, in _chat_followups(), because there is only one tablet to type with.
   line=str(data.get('text') or '').strip()
   source=data.get('source')
   observed=parsed_utc(data.get('observed_utc'))
   if source!='alliance_chat' or not (4<=len(line)<=250 if line.startswith('!') else 9<=len(line)<=250) or observed is None:
    return None
   if abs((datetime.now(timezone.utc)-observed).total_seconds()) > 600:
    # Stale offline OCR must be acknowledged without ever being announced;
    # rejecting it would block the Pi's durable outbox forever.
    b['updated_ids'][ident]=utcnow()
    return ident
   b['chat_messages'][ident]={'text':line,'observed_utc':data['observed_utc']}
   if len(b['chat_messages'])>200:
    for old in list(b['chat_messages'])[:-150]:b['chat_messages'].pop(old,None)
  elif kind == 'event':
   title = data.get('title', '')
   if not safe_title(title):
    return None
   key = hashlib.sha256((title.casefold() + '|' + str(
    data.get('visible_start_date') or data.get('start_utc') or '')).encode()).hexdigest()[:32]
   previous = b['events'].get(key)
   # A newly connected Pi sends its existing calendar history in batches.
   # Baseline that history silently for 30 minutes (durable across restarts).
   if b.get('event_baseline_at') is None:
    b['event_baseline_at'] = utcnow()
   seeded = parsed_utc(b.get('event_baseline_at'))
   baseline_period = seeded is None or datetime.now(timezone.utc)-seeded < timedelta(minutes=30)
   previous_verified = (isinstance(previous, dict)
                        and previous.get('status') == 'times_from_popup'
                        and previous.get('time_evidence') == 'detail_popup')
   changes = event_changes(previous, data) if previous_verified else []
   b['events'][key] = data
   b['alerts'].setdefault(title, bool(data.get('default_alert', False)))
   is_verified = (data.get('status') == 'times_from_popup'
                  and data.get('time_evidence') == 'detail_popup')
   # Upgrading an old calendar guess into a confirmed popup is NOT a
   # game schedule change. Preserve the cache but never send a fake alert.
   meaningful = previous is None or (previous_verified and bool(changes))
   # The baseline is a cache load, not a new alliance announcement.
   # A genuine correction between two verified popups need not wait.
   confirmed_correction = (previous_verified
                           and any(f in changes for f in ('start_utc', 'end_utc')))
   should_notify = (bool(b['alerts'].get(title, False))
                    and (not baseline_period or confirmed_correction)
                    and meaningful and is_verified and event_is_current(data))
   if should_notify:
    notice = {**data, 'notice_type': 'schedule_changed' if previous else 'new_event',
              'changed_fields': changes}
  elif kind == 'plan_proposal':
   # In-game OCR is untrusted, even when it appears to name an officer.
   # Store it privately; only an authorised Discord user can approve it.
   event = data.get('event')
   summary = str(data.get('text') or '').strip()
   source = str(data.get('source') or '')
   if event not in ('bia', 'svs') or len(summary) < 20 or len(summary) > 500 or source not in (
       'alliance_mail', 'alliance_notice', 'personal_message', 'chat'):
    return None
   b['proposals'][ident] = {'event':event,'text':summary,'source':source,
                            'observed_utc':utcnow()}
   if len(b['proposals']) > 40:
    for oldkey in list(b['proposals'])[:-35]:
     b['proposals'].pop(oldkey, None)
  elif kind == 'research':
   guide = str(data.get('summary') or '').strip()
   if safe_title(name) and 20 <= len(guide) <= 4700:
    link = str(data.get('source') or '').strip()
    if link.startswith('https://') and len(link) <= 350:
     guide += '\nSource: ' + link
    b['research'][name] = guide[:5000]
  elif kind == 'status':
   job_id = data.get('job_id')
   if isinstance(job_id, str):
    for job in b['jobs']:
     if isinstance(job, dict) and job.get('id') == job_id:
      state = str(data.get('status', 'failed'))
      if state in ('queued', 'running', 'processing', 'completed', 'failed', 'uncertain'):
       job['state'] = state
       job['detail'] = str(data.get('detail') or '')[:260]
       job['updated_utc'] = utcnow()
  elif kind == 'reminder':
   should_notify = (bool(b['alerts'].get(name, False)) and bool(data.get('currency'))
                    and data.get('expiry_confirmed') is True)
  elif kind in ('task', 'mail', 'notification'):
   if kind == 'notification' and data.get('event_rule') is True:
    b['alerts'].setdefault(name, True)
   reset_day = daily_reset_day(kind, data)
   if reset_day is not None:
    # Held briefly and posted together with its partner (Stamina + Arena).
    if b['alerts'].get(name, False):
     self._hold_daily_reset(b, reset_day, name, data)
    b['updated_ids'][ident] = utcnow()
    b['last_seen'] = utcnow()
    return ident
   # OCR changes and routine tasks are retained privately. Explicit urgent
   # notifications must be structured before they can be announced.
   should_notify = bool(b['alerts'].get(name, False)) and data.get('action_required') is True
   if should_notify:
    notice = {**data, 'notice_type': 'urgent_text'}

  if should_notify:
   for cid in dict.fromkeys(self.bot.settings.feature_channels(guild_id, 'ron')):
    item_id = ident + ':' + str(cid)
    b['deliveries'].setdefault(item_id, {
     'id': ident, 'channel_id': int(cid), 'title': name,
     'data': notice, 'state': 'queued'})
  b['updated_ids'][ident] = utcnow()
  if len(b['updated_ids']) > 2500:
   for k in list(b['updated_ids'])[:-1800]:
    b['updated_ids'].pop(k, None)
  if len(b['events']) > 350:
   for k in list(b['events'])[:-250]:
    b['events'].pop(k, None)
  b['jobs'] = b['jobs'][-250:]
  if len(b['deliveries']) > 2400:
   for k in list(b['deliveries']):
    if len(b['deliveries']) <= 1800:
     break
    if b['deliveries'][k].get('state') == 'delivered':
     b['deliveries'].pop(k, None)
  b['last_seen'] = utcnow()
  return ident

 async def sync(self, request):
  self._auth(request)
  try:
   payload = await request.json()
  except (ValueError, TypeError):
   raise web.HTTPBadRequest()
  updates = payload.get('updates') if isinstance(payload, dict) else None
  if not isinstance(updates, list) or len(updates) > 12:
   raise web.HTTPBadRequest(text='Invalid updates')
  target_guild = self._requested_guild(request, payload)
  ack = []
  async with self._lock:
   guild_ids = self._guild_ids()
   states = {}
   changed = set()
   for item in updates:
    if not isinstance(item, dict):
     continue
    item_target = self._requested_guild(request, item) if 'guild_id' in item else target_guild
    # Status receipts from legacy Pi clients are routed by job ID when possible.
    self._note_dashboard_link(item)
    if item_target is not None:
     targets = [item_target]
    elif item.get('kind') == 'status':
     job_id = item.get('data', {}).get('job_id') if isinstance(item.get('data'), dict) else None
     targets = [gid for gid in guild_ids if any(
      isinstance(j, dict) and j.get('id') == job_id
      for j in states.setdefault(gid, self._read(gid))['jobs'])]
     if not targets:
      targets = [self.guild_id]
    else:
     targets = guild_ids
    accepted = True
    was_new = item.get('kind') == 'chat' and any(
     item.get('id') not in states.setdefault(gid, self._read(gid))['updated_ids'] for gid in targets)
    caps_new = item.get('kind') == 'capabilities' and any(
     item.get('id') not in states.setdefault(gid, self._read(gid))['updated_ids'] for gid in targets)
    rescue_new = item.get('kind') == 'rescue' and any(
     item.get('id') not in states.setdefault(gid, self._read(gid))['updated_ids'] for gid in targets)
    healer_before = self._healer_state(states, targets) if caps_new else None
    for gid in targets:
     b = states.setdefault(gid, self._read(gid))
     result = self._apply_update(b, item, gid)
     if result is None:
      accepted = False
     else:
      changed.add(gid)
    if accepted and targets:
     ack.append(item['id'])
     if was_new:
      # One tablet, one reply: decided once across every configured guild.
      changed.update(self._chat_followups(item, states, guild_ids))
     if caps_new:
      changed.update(self._helpall_announce(healer_before, states, targets, guild_ids))
      release = (item.get('data') or {}).get('pi_release')
      if isinstance(release, str) and re.fullmatch(r'ron-pi-v\d+\.\d+\.\d+', release):
       changed.update(self._note_version('pi', release, 'Ron Pi updated to ' + release + ' — installed and running.',
                                         states, guild_ids))
     if rescue_new:
      on = (item.get('data') or {}).get('enabled') is True
      changed.update(self._set_rescue(on, 'the Pi dashboard', states, guild_ids))
     # The daily Stamina/Arena chat line is now typed once by _daily_reset_tick()
     # together with the combined Discord message (see routine_chat_reminder()).
   # All guild state (including queued deliveries) is durable before ack.
   for gid in changed:
    self._save(states[gid], gid)
  await self._deliver_pending()
  await self._daily_reset_tick()
  return web.json_response({'ack': ack})


 # ---- post-Tyrant "like for gems" reminder ------------------------------------------

 def _note_tyrant_battle(self, b, kind, data, now=None):
  """Open (or move forward) the like window when the Pi reports a Tyrant battle."""
  now = now or datetime.now(timezone.utc)
  day = tyrant_battle_day(kind, data, now)
  if day is None:
   return
  cfg = tyrant_likes_cfg(b)
  # Never reopen a window an officer stopped, and never move it backwards.
  if not cfg['on'] or cfg['stopped_date'] == day or (cfg['start_date'] and cfg['start_date'] >= day):
   return
  cfg.update(start_date=day, source='Pi Tyrant battle notice', updated_utc=utcnow())
  b['tyrant_likes'] = cfg

 async def _tyrant_likes_tick(self, now=None):
  """Queue today's like reminder in every guild whose window is due. Idempotent."""
  now = now or datetime.now(timezone.utc)
  queued = False
  async with self._lock:
   guild_ids = self._guild_ids()
   chat = None
   for gid in guild_ids:
    b = self._read(gid)
    cfg = tyrant_likes_cfg(b)
    day = tyrant_like_due(cfg, now)
    if day is None:
     continue
    if daily_reset_cfg(b)['on']:
     continue  # included in the daily "Before reset" message
    # Mark the day first: a restart can never post the same day twice.
    cfg['sent'][day] = utcnow()
    for old in sorted(cfg['sent'])[:-20]:
     cfg['sent'].pop(old, None)
    b['tyrant_likes'] = cfg
    reset = datetime.combine(date_cls.fromisoformat(day) + timedelta(days=1), time_cls(0), timezone.utc)
    number = (date_cls.fromisoformat(day) - date_cls.fromisoformat(cfg['start_date'])).days + 1
    payload = {'title': TYRANT_LIKES_TITLE, 'notice_type': 'daily_reset', 'source': 'tyrant_likes',
               'lines': [TYRANT_LIKES_LINE.format(n=number, days=cfg['days'])]}
    notice_id = 'tyrantlikes_' + day.replace('-', '')
    channels = list(dict.fromkeys(self.bot.settings.feature_channels(gid, 'ron')))
    for cid in channels:
     b['deliveries'].setdefault(notice_id + ':' + str(cid), {
      'id': notice_id, 'channel_id': int(cid), 'title': TYRANT_LIKES_TITLE,
      'data': payload, 'state': 'queued'})
     queued = True
    if cfg['chat'] and channels and chat is None:
     chat = (gid, day, reset)
    self._save(b, gid)
   if chat is not None:
    gid, day, reset = chat
    self._queue_reset_chat(guild_ids, gid, 'chat_tyrantlike_' + day.replace('-', ''),
                           TYRANT_LIKES_CHAT, reset)
  if queued:
   await self._deliver_pending()

 def _queue_reset_chat(self, guild_ids, gid, job_id, text, reset):
  """Queue one Alliance Chat line once for every guild (one tablet). Caller holds the lock."""
  caps = self._capabilities_for(guild_ids)
  exists = any(isinstance(j, dict) and j.get('id') == job_id
               for g in guild_ids for j in self._read(g)['jobs'])
  # Only if Send is calibrated; the line expires at reset so it is never typed late.
  if exists or not text or (caps and not caps.get('chat_send_calibrated')):
   return False
  home = self._read(gid)
  home['jobs'].append({'id': job_id, 'kind': 'chat_send', 'text': text,
                       'expires_utc': reset.isoformat(), 'created_utc': utcnow(), 'state': 'queued'})
  home['jobs'] = home['jobs'][-250:]
  self._signal(home, gid)
  return True

 def _hold_daily_reset(self, b, reset_day, title, data):
  """Fold a Pi daily Stamina/Arena notice into today's message (never posted on its own)."""
  day, deadline = reset_day
  groups = b.setdefault('daily_reset', {})
  group = groups.get(day)
  if not isinstance(group, dict):
   group = {'state': 'waiting', 'deadline_utc': deadline.isoformat(), 'titles': [], 'extra': []}
   groups[day] = group
   for old in sorted(groups)[:-10]:
    groups.pop(old, None)
  if title not in group.setdefault('titles', []):
   group['titles'].append(title)
  # The Pi may add a store line ("store daily on"); keep only that kind of extra line.
  extra = group.setdefault('extra', [])
  for line in str(data.get('summary') or '').splitlines():
   line = ' '.join(line.split())[:200]
   if line and DAILY_RESET_EXTRA.search(line) and line not in extra and len(extra) < 3:
    extra.append(line)

 def _daily_reset_lines(self, b, day, reset, take_likes=False):
  """(Discord lines, chat extras, likes taken) for the UTC day ending at `reset`."""
  group = (b.get('daily_reset') or {}).get(day)
  group = group if isinstance(group, dict) else {}
  lines, chat = [], []
  titles = [t for t in ('Stamina', 'Arena') if b['alerts'].get(t, False)]
  lines += [DAILY_RESET_ITEMS[t][0] for t in titles]
  cfg = tyrant_likes_cfg(b)
  number = tyrant_like_number(cfg, day)
  if number is not None:
   lines.append(TYRANT_LIKES_LINE.format(n=number, days=cfg['days']))
   if cfg['chat']:
    chat.append(TYRANT_LIKES_CHAT)
   if take_likes:
    cfg['sent'][day] = utcnow()
    for old in sorted(cfg['sent'])[:-20]:
     cfg['sent'].pop(old, None)
    b['tyrant_likes'] = cfg
  pi_store = list(group.get('extra') or [])
  stores, events = ending_at_reset(b, reset)
  stores = [t for t in stores if not any(t.casefold() in x.casefold() for x in pi_store)]
  lines += pi_store
  lines += [f'{t} closes at reset - spend what you have left' if DAILY_STORE_NAME.search(t)
            else f'{t} store closes at reset - spend what you have left' for t in stores]
  lines += [f'{t} ends at reset' for t in events]
  names = [x for x in (wos_chat_text(t) for t in stores + events) if x]
  if names:
   text = 'Also ending at reset: ' + ', '.join(names) + '. Spend or claim what you have left.'
   while len(text) > 180 and len(names) > 1:
    names.pop()
    text = 'Also ending at reset: ' + ', '.join(names) + ' and more. Spend or claim what you have left.'
   if CHAT_TEXT.fullmatch(text):
    chat.append(text)
  return lines, titles, chat, number is not None

 async def _daily_reset_tick(self, now=None):
  """At the set time, post today's single "Before reset" message once per guild,
  then the @all chat line and one separate chat line per extra. No waiting."""
  now = now or datetime.now(timezone.utc)
  queued = False
  async with self._lock:
   guild_ids = self._guild_ids()
   today = now.date()
   day = today.isoformat()
   reset = datetime.combine(today + timedelta(days=1), time_cls(0), timezone.utc)
   chat_plan = None
   for gid in guild_ids:
    b = self._read(gid)
    cfg = daily_reset_cfg(b)
    if not cfg['on'] or now < datetime.combine(today, time_cls(cfg['hour'], cfg['minute']), timezone.utc):
     continue
    groups = b.setdefault('daily_reset', {})
    group = groups.setdefault(day, {'titles': [], 'extra': []})
    if group.get('state') == 'posted':
     continue
    # Mark first: a restart can never post the same day twice.
    group['state'] = 'posted'
    group['posted_utc'] = utcnow()
    for old in sorted(groups)[:-10]:
     groups.pop(old, None)
    lines, titles, extras, _ = self._daily_reset_lines(b, day, reset, take_likes=True)
    channels = list(dict.fromkeys(self.bot.settings.feature_channels(gid, 'ron')))
    nid = 'dailyreset_' + day.replace('-', '')
    if lines:
     for cid in channels:
      b['deliveries'].setdefault(nid + ':' + str(cid), {
       'id': nid, 'channel_id': int(cid), 'title': 'Before reset',
       'data': {'notice_type': 'daily_reset', 'lines': lines}, 'state': 'queued'})
      queued = True
    if channels and cfg['chat'] and chat_plan is None and (titles or extras):
     chat_plan = (gid, titles, extras)
    self._save(b, gid)
   if chat_plan is not None:
    gid, titles, extras = chat_plan
    tag = day.replace('-', '')
    # The @all line first, then a separate line for each extra thing to do.
    self._queue_reset_chat(guild_ids, gid, 'chat_dailyreset_' + tag, daily_reset_chat(titles), reset)
    for n, text in enumerate(extras):
     job = 'chat_tyrantlike_' + tag if text == TYRANT_LIKES_CHAT else f'chat_dailyextra_{tag}_{n}'
     self._queue_reset_chat(guild_ids, gid, job, text, reset)
  if queued:
   await self._deliver_pending()

 async def _tyrant_likes_loop(self):
  wait_ready = getattr(self.bot, 'wait_until_ready', None)
  if wait_ready:
   await wait_ready()
  await self._deliver_pending()  # resume anything queued before a restart
  while True:
   try:
    await self._tyrant_likes_tick()
    await self._daily_reset_tick()
   except asyncio.CancelledError:
    raise
   except Exception as exc:
    err('Ron Tyrant like reminder check failed: ' + type(exc).__name__)
   await asyncio.sleep(30)

 def _tyrant_likes_summary(self, b, now=None):
  now = now or datetime.now(timezone.utc)
  cfg = tyrant_likes_cfg(b)
  at = f"{cfg['hour']:02d}:{cfg['minute']:02d} UTC"
  lines = ['**Frostdragon Tyrant likes reminder**',
           f"Reminders: **{'ON' if cfg['on'] else 'OFF'}** — daily at {at} for **{cfg['days']}** day(s) "
           'from the UTC day the Tyrant battle finishes',
           f"Also typed in WoS Alliance Chat: **{'yes' if cfg['chat'] else 'no'}**"]
  if cfg['start_date']:
   start = date_cls.fromisoformat(cfg['start_date'])
   last = start + timedelta(days=cfg['days'] - 1)
   state = 'active' if start <= now.date() <= last else 'finished' if now.date() > last else 'upcoming'
   lines.append(f"Window: {start.isoformat()} to {last.isoformat()} UTC (**{state}**)"
                + (f" — started by {cfg['source']}" if cfg['source'] else ''))
  else:
   lines.append('Window: none. It starts automatically from a Pi Tyrant battle notice, or use `!ron likes start`.')
  lines.append('Change: `!ron likes start [YYYY-MM-DD]` · `stop` · `days 3` · `time 23:45` · `chat on|off` · `on|off`')
  return discord.utils.escape_mentions('\n'.join(lines))[:1900]

 async def _likes_edit(self, ctx, mutate):
  async with self._lock:
   b = self._read(ctx.guild.id)
   cfg = tyrant_likes_cfg(b)
   reply = mutate(cfg)
   cfg['updated_utc'] = utcnow()
   b['tyrant_likes'] = cfg
   self._save(b, ctx.guild.id)
  await ctx.send(discord.utils.escape_mentions(reply), allowed_mentions=discord.AllowedMentions.none())

 # ---- shared tablet helpers (one Pi, one tablet, every configured guild) ----

 def _job_home(self, states, guild_ids):
  """Guild whose queue carries a tablet job: first with Ron channels, else first."""
  for gid in guild_ids:
   if self.bot.settings.feature_channels(gid, 'ron'):
    return gid
  return guild_ids[0] if guild_ids else self.guild_id

 def _active_tablet_job(self, kind, states=None):
  """Any queued/running job of this kind in ANY guild (single shared tablet)."""
  for gid in self._guild_ids():
   b = (states or {}).get(gid) or self._read(gid)
   if any(isinstance(j, dict) and j.get('kind') == kind and j.get('state') in ('queued', 'running')
          for j in b['jobs']):
    return True
  return False

 def _capabilities_for(self, guild_ids):
  """Newest-known Pi capabilities; every guild receives the same report."""
  merged = {}
  for gid in guild_ids:
   merged.update({k: v for k, v in (self._read(gid).get('bridge_capabilities') or {}).items()})
  return merged

 def _append_chat_job(self, b, text, minutes=5, ident=None):
  b['jobs'].append({'id': ident or 'chat_' + secrets.token_hex(12), 'kind': 'chat_send',
                    'text': text, 'state': 'queued', 'created_utc': utcnow(),
                    'expires_utc': (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()})
  b['jobs'] = b['jobs'][-250:]
  b['revision'] = int(b['revision']) + 1
  self._change.set()
  self._change = asyncio.Event()

 def _append_monitor_job(self, b, enabled, source):
  b['jobs'].append({'id': 'mon_' + secrets.token_hex(12), 'kind': 'monitor_control',
                    'enabled': bool(enabled), 'source': source, 'state': 'queued',
                    'created_utc': utcnow(),
                    'expires_utc': (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()})
  b['jobs'] = b['jobs'][-250:]
  b['revision'] = int(b['revision']) + 1
  self._change.set()
  self._change = asyncio.Event()

 async def _set_monitor(self, guild_id, enabled, author_id):
  async with self._lock:
   b = self._read(guild_id)
   for gid in self._guild_ids():
    other = self._read(gid)
    if expire_stale_jobs(other):
     self._save(other, gid)
    if gid == guild_id:
     b = other
   if self._active_tablet_job('monitor_control'):
    return 'A Monitor change is already waiting for the Pi.'
   self._append_monitor_job(b, enabled, 'discord:' + str(author_id))
   self._signal(b, guild_id)
  return (f'Monitor **{"ON" if enabled else "OFF"}** requested. The Pi applies it within about a minute, '
          'even if the monitor is currently off. Check with `!ron monitor status`.')

 def _append_help_job(self, b, enabled, source):
  b['jobs'].append({'id': 'help_' + secrets.token_hex(12), 'kind': 'help_control',
                    'enabled': bool(enabled), 'source': source, 'state': 'queued',
                    'created_utc': utcnow(),
                    'expires_utc': (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()})
  b['jobs'] = b['jobs'][-250:]
  state = b.setdefault('helpall', baseline()['helpall'])
  state['desired'] = bool(enabled)
  state['updated_utc'] = utcnow()
  state['updated_by'] = str(source)[:80]
  b['revision'] = int(b['revision']) + 1
  self._change.set()
  self._change = asyncio.Event()

 # ---- shared Ron settings (one tablet, one Pi): rescue mode and announced versions ----

 def _ron_global(self):
  raw = load_global_json(RON_GLOBAL, {})
  raw = raw if isinstance(raw, dict) else {}
  raw['rescue_enabled'] = raw.get('rescue_enabled') is True
  raw['versions'] = raw.get('versions') if isinstance(raw.get('versions'), dict) else {}
  return raw

 def _rescue_on(self):
  return self._ron_global()['rescue_enabled']

 def _queue_note(self, states, guild_ids, ident, text):
  """Queue one plain Ron post in every configured guild's Ron channels. Returns changed guilds."""
  touched = set()
  for gid in guild_ids:
   b = states.setdefault(gid, self._read(gid))
   for cid in dict.fromkeys(self.bot.settings.feature_channels(gid, 'ron')):
    b['deliveries'].setdefault(ident + ':' + str(cid), {
     'id': ident, 'channel_id': int(cid), 'title': 'Ron',
     'data': {'notice_type': 'ron_note', 'text': text}, 'state': 'queued'})
    touched.add(gid)
  return touched

 def _note_version(self, key, version, text, states, guild_ids):
  """Post once per new version (HotBot, Pi, map scanner); restarts never repeat it."""
  g = self._ron_global()
  if g['versions'].get(key) == version:
   return set()
  g['versions'][key] = version
  save_global_json(RON_GLOBAL, g)
  return self._queue_note(states, guild_ids, 'version_' + key + '_' + re.sub(r'[^A-Za-z0-9]', '_', version)[:60], text)

 def _set_rescue(self, on, source, states, guild_ids):
  g = self._ron_global()
  if g['rescue_enabled'] == on:
   return set()
  g['rescue_enabled'] = on
  save_global_json(RON_GLOBAL, g)
  self._change.set()
  self._change = asyncio.Event()
  info(f'Ron rescue mode {"ON" if on else "OFF"} ({source})')
  return self._queue_note(states, guild_ids, 'rescue_mode_' + secrets.token_hex(6),
                          f'**Ron rescue mode {"ON" if on else "OFF"}** (from {source}).'
                          + (' Ron will get the tablet back to the World Map if it is stuck, and post each step here.'
                             if on else ' No rescue steps or rescue posts until it is turned on again.'))

 def _healer_state(self, states, guild_ids):
  """Last reported Help All state (True/False), or None if the Pi never reported one."""
  for gid in guild_ids:
   caps = states.setdefault(gid, self._read(gid)).get('bridge_capabilities') or {}
   if 'healer_enabled' in caps:
    return bool(caps['healer_enabled'])
  return None

 def _helpall_announce(self, before, states, targets, guild_ids):
  """Type one Alliance Chat line when the Pi reports Help All really switched.

  The first report after setup only sets the baseline. The line is queued once,
  in one guild, because every guild shares the same tablet, and only when Send
  is calibrated (never queue text the tablet cannot type).
  """
  after = self._healer_state(states, targets)
  if before is None or after is None or before == after:
   return set()
  caps = {}
  for gid in targets:
   caps.update(states.setdefault(gid, self._read(gid)).get('bridge_capabilities') or {})
  if not caps.get('chat_send_calibrated'):
   return set()
  home_gid = self._job_home(states, guild_ids)
  home = states.setdefault(home_gid, self._read(home_gid))
  self._append_chat_job(home, 'Ron: Help All is now ' + ('ON' if after else 'OFF') + '.', minutes=10)
  return {home_gid}

 def _chat_followups(self, item, states, guild_ids):
  """One decision per WoS chat reading: read-only replies and Help All control.

  Returns the set of guild IDs whose state changed.  The reply job is queued once,
  in a single guild, because every guild shares the same Pi tablet.
  """
  changed = set()
  data = item.get('data') if isinstance(item.get('data'), dict) else {}
  line = str(data.get('text') or '').strip()
  observed = parsed_utc(data.get('observed_utc'))
  now = datetime.now(timezone.utc)
  if (data.get('source') != 'alliance_chat' or observed is None
      or abs((now - observed).total_seconds()) > 600 or not line.startswith('!')):
   return changed
  home_gid = self._job_home(states, guild_ids)
  home = states.setdefault(home_gid, self._read(home_gid))

  def seen_recently(key, minutes):
   stamps = [parsed_utc((states.setdefault(g, self._read(g)).get('chat_command_seen') or {}).get(key))
             for g in guild_ids]
   latest = max((x for x in stamps if x), default=None)
   return latest is not None and now - latest < timedelta(minutes=minutes)

  def remember(key):
   seen = home.setdefault('chat_command_seen', {})
   seen[key] = utcnow()
   if len(seen) > 30:
    for old in list(seen)[:-20]:
     seen.pop(old, None)
   changed.add(home_gid)

  def say(text):
   caps = self._capabilities_for(guild_ids)
   if caps and not caps.get('chat_send_calibrated'):
    return  # Never queue replies the tablet cannot type.
   if CHAT_TEXT.fullmatch(text):
    self._append_chat_job(home, text)
    changed.add(home_gid)

  found = CHAT_COMMAND.fullmatch(line)
  if found:
   verb = found.group(1).casefold()
   if not seen_recently(verb, 10):
    remember(verb)
    say(chat_reply(verb, home))
   return changed
  found = HELPALL_COMMAND.fullmatch(line)
  if not found:
   return changed
  action = found.group(1).casefold()
  caps = self._capabilities_for(guild_ids)
  if action == 'status':
   if not seen_recently('helpall_status', 2):
    remember('helpall_status')
    say('Help All is ' + ('ON' if caps.get('healer_enabled') else 'OFF')
        + '. Officers can change it from Discord.')
   return changed
  armed = all(helpall_chat_allowed(states.setdefault(g, self._read(g)), now) for g in guild_ids)
  if not armed:
   if not seen_recently('helpall_denied', 10):
    remember('helpall_denied')
    say('Help All chat control is locked by a Discord officer.')
   return changed
  key = 'helpall_' + action
  if seen_recently(key, 1) or self._active_tablet_job('help_control', states):
   return changed
  remember(key)
  self._append_help_job(home, action == 'on', 'wos_chat')
  say('Help All ' + action.upper() + ' requested.')
  return changed

 DASHBOARD_URL = re.compile(r'^http://(?:\d{1,3}\.){3}\d{1,3}:\d{2,5}/\?token=[A-Za-z0-9_-]{10,80}$')

 def _note_dashboard_link(self, item):
  """Remember the Pi's LAN dashboard link in memory only (it contains the Pi's key)."""
  data = item.get('data') if isinstance(item, dict) else None
  if (isinstance(item, dict) and item.get('kind') == 'capabilities' and isinstance(data, dict)
      and isinstance(data.get('dashboard_url'), str) and self.DASHBOARD_URL.fullmatch(data['dashboard_url'])):
   self._dashboard_link = (data['dashboard_url'], utcnow())

 def _dashboard_message(self):
  if not self._dashboard_link:
   return ('The Pi has not reported its dashboard address yet. It does this every couple of minutes '
           'once Pi v2.9.1+ is running and connected; try again shortly.')
  url, seen = self._dashboard_link
  return (f'**Ron dashboard** (last confirmed {seen[:16].replace("T", " ")} UTC)\n{url}\n'
          'Open it on a device on the same home network as the Pi. The link contains the Pi key, '
          'so do not share it.')

 async def _queue_chat_message(self, guild_id, message):
  """Queue one Alliance Chat message for the shared tablet; returns user feedback."""
  text = wos_chat_text(message)
  if text is None:
   return CHAT_TEXT_HELP
  async with self._lock:
   b = self._read(guild_id)
   caps = self._capabilities_for(self._guild_ids())
   if caps and not caps.get('chat_send_calibrated'):
    return 'WoS chat Send is not calibrated on the Pi yet. No message queued.'
   for gid in self._guild_ids():
    other = self._read(gid)
    if expire_stale_jobs(other):
     self._save(other, gid)
    if gid == guild_id:
     b = other
   if self._active_tablet_job('chat_send'):
    return 'A WoS chat message is already waiting for the tablet. Try again in a minute, or check status.'
   self._append_chat_job(b, text)
   self._signal(b, guild_id)
  return 'Queued for WoS Alliance Chat: ' + discord.utils.escape_mentions(text) + '\nThis is NOT confirmation it was sent; check status.'

 async def _queue_check(self, guild_id, kind):
  async with self._lock:
   b = self._read(guild_id)
   active = next((j for j in b['jobs'] if isinstance(j, dict) and
                  j.get('kind') == kind and j.get('state') in ('queued', 'running', 'processing')), None)
   if active:
    return 'Already queued'
   b['jobs'].append({'id': 'check_' + secrets.token_hex(12), 'kind': kind,
                     'state': 'queued', 'created_utc': utcnow()})
   self._signal(b, guild_id)
  return 'Queued'

 async def _set_helpall(self, guild_id, enabled, author_id):
  async with self._lock:
   b = self._read(guild_id)
   for gid in self._guild_ids():
    other = self._read(gid)
    if expire_stale_jobs(other):
     self._save(other, gid)
    if gid == guild_id:
     b = other
   if self._active_tablet_job('help_control'):
    return 'A Help All change is already waiting for the Pi.'
   self._append_help_job(b, enabled, 'discord:' + str(author_id))
   self._signal(b, guild_id)
  return (f'Help All **{"ON" if enabled else "OFF"}** requested. The Pi applies it within a minute; '
          'use `!ron status` to confirm. Turning it ON works best while the Pi can reach the Help page '
          '(see status).')

 def _status_lines(self, guild_id):
  b = self._read(guild_id)
  jobs = [j for j in b['jobs'] if isinstance(j, dict) and j.get('kind') in ALL_JOBS]
  pending = sum(j.get('state') in ('queued', 'running', 'processing') for j in jobs)
  caps = self._capabilities_for(self._guild_ids())
  delivery_errors = sum(x.get('state') in ('failed', 'uncertain')
                        for x in b['deliveries'].values() if isinstance(x, dict))
  lines = [f"Pi last contact: {b['last_seen'] or 'Never'}",
           f"Active/pending checks: {pending}",
           f"Saved calendar records (including history): {len(b['events'])}"]
  if jobs:
   lines.append('Recent checks:')
   for job in jobs[-5:][::-1]:
    name = str(job.get('kind', '?')).replace('_', ' ').title()
    detail = discord.utils.escape_mentions(str(job.get('detail') or '')[:180])
    lines.append(f"- {name}: **{job.get('state', '?')}**" + (f' — {detail}' if detail else ''))
  chat_state = ('Ready for calibrated sends' if caps.get('chat_send_calibrated')
                else 'Needs chat input/Send calibration')
  lines.append(f'Chat reading: {"enabled" if caps.get("chat_capture_enabled") else "not yet confirmed"}; sending: {chat_state}')
  lines.append('Pi monitor: ' + ('**ON**' if caps.get('monitor_enabled') else '**OFF**' if 'monitor_enabled' in caps else 'unknown (no report yet)'))
  if caps.get('pi_release'):
   lines.append(f"Pi version: {caps['pi_release']}")
  lines.append('Rescue mode: ' + ('**ON**' if self._rescue_on() else '**OFF**'))
  healer = 'ON' if caps.get('healer_enabled') else 'OFF'
  healer_ready = 'calibrated' if caps.get('healer_calibrated') else 'no Help icon calibration (Help page must be open or Alliance/Help buttons taught)'
  lines.append(f'Alliance Help All: {healer} ({healer_ready})')
  if caps.get('healer_last_pressed_utc'):
   lines.append(f'Last Help All tap: {caps["healer_last_pressed_utc"]}')
  lines.append('WoS chat Help All control: ' + ('open to anyone typing in Alliance Chat'
               if helpall_chat_allowed(b) else 'LOCKED (unlock with !ron helpall unlock)'))
  likes = tyrant_likes_cfg(b)
  lines.append('Tyrant likes reminder: ' + ('OFF' if not likes['on'] else
               f"window from {likes['start_date']} UTC for {likes['days']} day(s)" if likes['start_date']
               else 'ON, waiting for the next Tyrant battle'))
  lines.append(f'Failed/uncertain notification deliveries: {delivery_errors}')
  return lines

 async def _deliver_pending(self, limit=12):
  """Resume unsent notifications across guilds; do not replay uncertain sends."""
  for _ in range(limit):
   async with self._lock:
    selected = None
    for gid in self._guild_ids():
     b = self._read(gid)
     key = next((k for k, v in b['deliveries'].items()
                 if isinstance(v, dict) and v.get('state') == 'queued'), None)
     if key is not None:
      item = b['deliveries'][key]
      item['state'] = 'sending'
      item['attempts'] = int(item.get('attempts', 0)) + 1
      self._save(b, gid)
      selected = (gid, key, item)
      break
    if selected is None:
     return
   gid, key, item = selected
   # Old queued calendar dumps and stale alerts are deliberately suppressed.
   if alert_text(item['title'], item['data']) is None:
    async with self._lock:
     b = self._read(gid)
     record = b['deliveries'].get(key)
     if record and record.get('state') == 'sending':
      record['state'] = 'suppressed'
      record['updated_utc'] = utcnow()
      self._save(b, gid)
    continue
   ok = await self._send_notification(item['title'], item['data'], item['channel_id'], gid)
   async with self._lock:
    b = self._read(gid)
    target = b['deliveries'].get(key)
    if target and target.get('state') == 'sending':
     target['state'] = 'delivered' if ok else 'failed'
     target['updated_utc'] = utcnow()
     self._save(b, gid)

 async def _send_notification(self, title, data, cid, guild_id=None):
  message = alert_text(title, data)
  if message is None:
   return True  # Legacy compatibility; suppressed notifications are not errors.
  try:
   channel = self.bot.get_channel(int(cid)) or await self.bot.fetch_channel(int(cid))
   expected_guild = int(guild_id or self.guild_id)
   if (not isinstance(channel, (discord.TextChannel, discord.Thread))
       or not channel.guild or channel.guild.id != expected_guild
       or cid not in self.bot.settings.feature_channels(expected_guild, 'ron')):
    return False
   member = channel.guild.me
   if member is not None and not channel.permissions_for(member).send_messages:
    return False
   await channel.send(message, allowed_mentions=discord.AllowedMentions.none())
   return True
  except (discord.Forbidden, discord.HTTPException, ValueError, TypeError) as exc:
   err(f'Ron notification could not post in council-configured channel: {type(exc).__name__}')
   return False

 async def _announce(self, title, data, guild_id=None):
  """Compatibility entrypoint, now using only council channel assignments."""
  gid = int(guild_id or self.guild_id)
  results = []
  for cid in dict.fromkeys(self.bot.settings.feature_channels(gid, 'ron')):
   results.append(await self._send_notification(title, data, cid, gid))
  return all(results) if results else False

 async def _research_guide(self, title, target_guild=None):
  """Cache one sourced guide per event name, reusable by Pi and /ron info.

  Multi-guild legacy Pi requests fill all configured guild caches. Never
  invent a live alliance schedule from generic public documentation.
  """
  if not safe_title(title):
   raise web.HTTPBadRequest(text='Invalid event name')
  guilds = [target_guild] if target_guild is not None else self._guild_ids()
  async with self._research_lock:
   async with self._lock:
    cached = next((self._read(gid)['research'].get(title) for gid in guilds
                   if self._read(gid)['research'].get(title)), None)
    if cached:
     # Older installations cached only the primary guild. Safely share the
     # same public event guide with other configured HotBot guilds.
     for gid in guilds:
      b=self._read(gid)
      if title not in b['research']:
       b['research'][title]=cached
       self._save(b,gid)
     return cached, True
   key = os.getenv('OPENAI_API_KEY', '').strip()
   if not key:
    raise web.HTTPServiceUnavailable(text='Event research unavailable: OPENAI_API_KEY not configured on Railway')
   try:
    from openai import AsyncOpenAI
    client = AsyncOpenAI(api_key=key, timeout=36)
    response = await client.responses.create(
     model=os.getenv('RON_RESEARCH_MODEL', 'gpt-4.1-mini'),
     tools=[{'type': 'web_search'}], store=False,
     input=('Research the Whiteout Survival event ' + title + '. '
            'Write a concise, practical guide for alliance members and leaders: '
            'what it is, what players actually need to do, relevant sign-up and preparation, '
            'event phases, and any currency or shop that needs spending before expiry. '
            'Use official Century Games support and reputable WoS community guides. '
            'Give source URLs. Distinguish confirmed information from uncertainty. '
            'Never invent current or upcoming in-game event dates, times, or a shop expiry.'),
     max_output_tokens=650)
    result = str(response.output_text).strip()[:5000]
    if not result:
     raise ValueError('Empty event research response')
   except Exception as exc:
    err('Ron event research unavailable: ' + type(exc).__name__)
    raise web.HTTPServiceUnavailable(text='Event research temporarily unavailable') from exc
   async with self._lock:
    for gid in guilds:
     b=self._read(gid)
     b['research'][title]=result
     self._save(b,gid)
   return result, False

 async def research(self, request):
  """Authenticated Pi route; never returns invented game-state dates."""
  self._auth(request)
  target_guild = self._requested_guild(request)
  try:
   data = await request.json()
  except (ValueError, TypeError):
   raise web.HTTPBadRequest()
  title = data.get('title', '') if isinstance(data, dict) else ''
  result, cached = await self._research_guide(title, target_guild)
  return web.json_response({'result': result, 'cached': cached})

 def _write_plan(self, b, code, start_day, plan_day, instructions, author_id, guild_id=None):
  start_day, day, content = validate_alliance_plan(code,start_day,plan_day,instructions)
  entry = b['plans'].get(code)
  if not isinstance(entry,dict) or entry.get('start_date') != start_day:
   entry={'start_date':start_day,'days':{}}
  entry.setdefault('days',{})[day]=content
  entry['updated_by']=str(author_id)
  entry['updated_utc']=utcnow()
  b['plans'][code]=entry
  # A late same-day correction must reach members; preloaded plans are delivered
  # by the Pi near day rollover. Persist queued Discord sends before response.
  today=datetime.now(timezone.utc)
  target=datetime.combine(datetime.strptime(start_day,'%Y-%m-%d').date()
      + timedelta(days=plan_day-1),datetime.min.time(),timezone.utc)
  if target+timedelta(hours=1) <= today < target+timedelta(days=1):
   notice_id='planmanual_'+hashlib.sha256((code+'|'+start_day+'|'+day+'|'+content).encode()).hexdigest()[:32]
   title=PLAN_EVENTS[code]
   payload={'title':title,'summary':f'{title} day {day} — updated alliance instructions: {content}',
            'notice_type':'urgent_text','action_required':True,'source':'approved_discord_plan'}
   for cid in dict.fromkeys(self.bot.settings.feature_channels(int(guild_id), 'ron')) if guild_id else ():
    b['deliveries'].setdefault(notice_id+':'+str(cid),{
     'id':notice_id,'channel_id':int(cid),'title':title,'data':payload,'state':'queued'})
  return PLAN_EVENTS[code],day

 def _plan_display(self,b):
  lines=[]
  for code,title in PLAN_EVENTS.items():
   row=b['plans'].get(code, {})
   if not isinstance(row,dict) or not row.get('days'):
    lines.append(f'{title}: no approved plan')
    continue
   lines.append(f'**{title}**, starts {row.get("start_date", "?")} UTC')
   for number, content in sorted(row.get('days',{}).items()):
    lines.append(f'Day {number}: {discord.utils.escape_mentions(str(content))[:240]}')
  return '\n'.join(lines)[:1900]

 @ron.command(name='plan_set',description='Preload an approved BiA or SvS alliance plan for a UTC date')
 @app_commands.choices(event=[app_commands.Choice(name='Brothers in Arms',value='bia'),
                        app_commands.Choice(name='SvS Preparation',value='svs')])
 async def plan_set_cmd(self,interaction:discord.Interaction,event:app_commands.Choice[str],
                        start_date:str,day:int,instructions:str):
  if not await self._manager(interaction):return
  try:
   validate_alliance_plan(event.value,start_date,day,instructions)
  except ValueError as exc:
   await interaction.response.send_message(str(exc),ephemeral=True)
   return
  async with self._lock:
   b=self._read(interaction.guild_id)
   title,day_num=self._write_plan(b,event.value,start_date,day,instructions,interaction.user.id,interaction.guild_id)
   self._signal(b,interaction.guild_id)
  await self._deliver_pending()
  await interaction.response.send_message(
   f'Saved **{title} day {day_num}** starting {start_date} UTC; Pi will receive the approved plan.',ephemeral=True)

 @ron.command(name='plan',description='View approved alliance BiA and SvS day-by-day plans')
 async def plan_cmd(self,interaction:discord.Interaction):
  if not await self._manager(interaction):return
  await interaction.response.send_message(self._plan_display(self._read(interaction.guild_id)),ephemeral=True)

 @ron.command(name='plan_editor',description='Allow or revoke a Discord member sending private Ron plans')
 async def plan_editor_cmd(self,interaction:discord.Interaction,user:discord.User,allow:bool):
  if not await self._manager(interaction):return
  if user.bot:
   await interaction.response.send_message('Bot accounts cannot be approved plan editors.',ephemeral=True)
   return
  async with self._lock:
   b=self._read(interaction.guild_id)
   editors=set(int(n) for n in b['plan_editors'] if str(n).isdigit())
   if allow:editors.add(user.id)
   else:editors.discard(user.id)
   b['plan_editors']=sorted(editors)
   self._signal(b,interaction.guild_id)
  await interaction.response.send_message(f'Private plan editing {"enabled" if allow else "revoked"} for {user.mention}.',ephemeral=True)

 @ron.command(name='plan_pending',description='View unverified alliance message/notice plan suggestions')
 async def plan_pending_cmd(self,interaction:discord.Interaction):
  if not await self._manager(interaction):return
  proposals=list(self._read(interaction.guild_id)['proposals'].items())[-6:]
  content='\n'.join(f'`{ident}` {item.get("event")}: {discord.utils.escape_mentions(item.get("text", "")[:170])}'
                     for ident,item in proposals)
  await interaction.response.send_message(content[:1900] or 'No pending OCR plan suggestions.',ephemeral=True)

 @ron.command(name='plan_approve',description='Approve an OCR suggestion as an alliance plan day')
 async def plan_approve_cmd(self,interaction:discord.Interaction,proposal_id:str,start_date:str,day:int):
  if not await self._manager(interaction):return
  async with self._lock:
   b=self._read(interaction.guild_id)
   proposal=b['proposals'].get(proposal_id)
   if not proposal:
    message='Unknown proposal ID.'
   else:
    try:
     title,daynum=self._write_plan(b,proposal['event'],start_date,day,proposal['text'],interaction.user.id,interaction.guild_id)
    except ValueError as exc:
     message=str(exc)
    else:
     del b['proposals'][proposal_id]
     self._signal(b,interaction.guild_id)
     message=f'Approved {title} day {daynum} from an OCR suggestion.'
  await self._deliver_pending()
  await interaction.response.send_message(message,ephemeral=True)

 @commands.Cog.listener('on_message')
 async def ron_private_plan(self,message:discord.Message):
  """Authorised private message format: ron plan bia | YYYY-MM-DD | 1 | Instructions."""
  if not isinstance(message.channel,discord.DMChannel) or message.author.bot:return
  raw=(message.content or '').strip()
  if not raw.lower().startswith('ron plan '):return
  parts=[chunk.strip() for chunk in raw[9:].split('|',3)]
  if len(parts)!=4:
   await message.channel.send('Format: ron plan bia | YYYY-MM-DD | 1 | Instructions (or svs).')
   return
  event,date_text,day_str,instructions=parts
  try:
   parsed_day=int(day_str)
   validate_alliance_plan(event.lower(),date_text,parsed_day,instructions)
  except ValueError as exc:
   await message.channel.send(str(exc))
   return
  eligible=[]
  for gid in self._guild_ids():
   if not self.bot.settings.feature_channels(gid,'ron'):continue
   b=self._read(gid)
   approved=message.author.id in b['plan_editors']
   if not approved:
    guild=self.bot.get_guild(gid)
    member=guild.get_member(message.author.id) if guild else None
    if member is None and guild:
     try:member=await guild.fetch_member(message.author.id)
     except (discord.Forbidden,discord.NotFound,discord.HTTPException):pass
    approved=bool(member and (member.guild_permissions.manage_guild or member.guild_permissions.administrator))
   if approved:eligible.append(gid)
  if len(eligible)!=1:
   await message.channel.send('Not authorised, or more than one Ron server matches. Use /ron plan_set in the intended server.')
   return
  gid=eligible[0]
  async with self._lock:
   b=self._read(gid)
   title,number=self._write_plan(b,event.lower(),date_text,parsed_day,instructions,message.author.id,gid)
   self._signal(b,gid)
  await self._deliver_pending()
  await message.channel.send(f'Saved {title} day {number} starting {date_text} UTC.')

 @ron.command(name='status', description='View Pi health and recent Ron check outcomes')
 async def status_cmd(self, interaction: discord.Interaction):
  if not await self._manager(interaction):
   return
  await interaction.response.send_message(
   '\n'.join(self._status_lines(interaction.guild_id))[:1900], ephemeral=True)

 @ron.command(name='dashboard', description='Privately get the link to the Ron Pi dashboard (setup, switches, calibration)')
 async def dashboard_cmd(self, interaction: discord.Interaction):
  if not await self._manager(interaction):
   return
  await interaction.response.send_message(self._dashboard_message(), ephemeral=True)

 @ron.command(name='events', description='Show verified WoS events; request fresh scan if needed')
 async def events_cmd(self, interaction: discord.Interaction):
  if not await self._manager(interaction):
   return
  b = self._read(interaction.guild_id)
  now = datetime.now(timezone.utc)
  # One accurate occurrence per name is more helpful than a week of duplicate
  # OCR bars. Old calendar guesses remain in storage but never become a date.
  by_name = {}
  calendar_cycles = set()
  unverified = 0
  for event in b['events'].values():
   if not isinstance(event, dict) or not safe_title(event.get('title')):
    continue
   start = parsed_utc(event.get('start_utc'))
   end = parsed_utc(event.get('end_utc'))
   seen = parsed_utc(event.get('observed_utc'))
   if (event.get('time_evidence') != 'detail_popup'
       or event.get('status') != 'times_from_popup'
       or event.get('duration_source') == 'rule'
       or start is None or end is None or start >= end or seen is None):
    unverified += 1
    continue
   if end <= now or seen > now + timedelta(minutes=5):
    continue
   # Do not treat a historical import as a current game-state verification.
   # Active events require a recent observation; future starts stay eligible
   # for a week so the schedule does not disappear between daily checks.
   age = now - seen
   if age > (timedelta(hours=72) if start <= now else timedelta(days=7)):
    unverified += 1
    continue
   name = str(event['title']).strip()
   # Calendar cycles must never be presented as verified battle starts.
   # Legitimate multi-day event dates are useful as an approximate calendar
   # window, but extreme windows are likely OCR/title association errors.
   if is_battle_slot_event(name):
    calendar_cycles.add(name)
    continue
   if end-start > timedelta(days=14):
    unverified += 1
    continue
   key = name.casefold()
   is_active = start <= now
   # Active first; otherwise the next upcoming occurrence. Most recently
   # verified observation wins when two captures refer to the same event.
   priority = (0 if is_active else 1,
               -seen.timestamp() if is_active else start.timestamp(),
               -seen.timestamp())
   previous = by_name.get(key)
   if previous is None or priority < previous[0]:
    by_name[key] = (priority, name, start, end, is_active)
  rows = sorted(by_name.values(), key=lambda row: row[0])[:20]
  lines = []
  for _, name, start, end, active in rows:
   safe = discord.utils.escape_mentions(name)
   if end-start > timedelta(hours=4):
    # A multi-day calendar popup only establishes a displayed date RANGE,
    # not a precise activity start, deadline or battle hour.
    lines.append(f'**{safe}** — Calendar window: '
                 f'<t:{int(start.timestamp())}:D>–<t:{int(end.timestamp())}:D>; '
                 'exact event timing not confirmed')
   elif active:
    lines.append(f'**{safe}** — ACTIVE; verified end <t:{int(end.timestamp())}:F>')
   else:
    lines.append(f'**{safe}** — verified start <t:{int(start.timestamp())}:F>')
  if calendar_cycles:
   names = ', '.join(discord.utils.escape_mentions(n) for n in sorted(calendar_cycles))
   lines.append('Battle/registration cycles seen in Calendar: ' + names
                + '. Actual times must come from Task List or alliance schedules.')
  if not lines:
   # Avoid a rapid and endless check-loop when calibration or OCR is failing.
   async with self._lock:
    latest = self._read(interaction.guild_id)
    calendar_jobs = [j for j in latest['jobs'] if isinstance(j, dict)
                     and j.get('kind') == 'calendar']
    last = calendar_jobs[-1] if calendar_jobs else None
    waiting = bool(last and last.get('state') in ('queued', 'running', 'processing'))
    stamped = parsed_utc(last.get('created_utc')) if last else None
    recent = bool(stamped and now - stamped < timedelta(minutes=30))
    if waiting:
     message = 'Calendar check is still queued or processing. /ron status shows progress.'
    elif recent:
     reason = discord.utils.escape_mentions(str(last.get('detail') or 'No verified game times were produced')[:260])
     message = ('No verified current event times. Last calendar check: '
                f"{last.get('state','unknown')} — {reason}. "
                'Use /ron check Calendar to retry when the tablet is ready.')
    else:
     latest['jobs'].append({'id':'check_'+secrets.token_hex(12),
                            'kind':'calendar', 'state':'queued', 'created_utc':utcnow()})
     self._signal(latest, interaction.guild_id)
     message = ('No verified current event times. Requested one calendar check. '
                'Use /ron status to see its result or failure reason.')
  else:
   message = '\n'.join(lines)
  await interaction.response.send_message(message[:1900], ephemeral=True)

 @ron.command(name='alerts', description='Show available event notifications')
 async def alerts_cmd(self, interaction: discord.Interaction):
  if not await self._manager(interaction):
   return
  b = self._read(interaction.guild_id)
  lines = [f"{'ON' if val else 'OFF'} — {key}" for key, val in sorted(b['alerts'].items())]
  await interaction.response.send_message(('\n'.join(lines) or 'No alert types yet.')[:1900], ephemeral=True)

 @ron.command(name='alert', description='Enable or disable notifications for any detected event')
 @app_commands.describe(event='Exact event name from /ron alerts', enabled='True sends announcements when this event changes')
 async def alert_cmd(self, interaction: discord.Interaction, event: str, enabled: bool):
  if not await self._manager(interaction):
   return
  if not safe_title(event):
   await interaction.response.send_message('Invalid event name.', ephemeral=True)
   return
  async with self._lock:
   b = self._read(interaction.guild_id)
   b['alerts'][event.strip()] = enabled
   self._signal(b, interaction.guild_id)
  await interaction.response.send_message(
   f"Notifications for **{discord.utils.escape_mentions(event)}**: {'ON' if enabled else 'OFF'}", ephemeral=True)

 @ron.command(name='rule', description='Set event duration/category without touching Pi scripts')
 @app_commands.choices(category=[app_commands.Choice(name=n.title(), value=n)
                                 for n in ('event', 'shop', 'alliance', 'phased')])
 async def rule_cmd(self, interaction: discord.Interaction, event: str,
                    category: app_commands.Choice[str], days: app_commands.Range[int, 1, 30],
                    currency: str=''):
  if not await self._manager(interaction):
   return
  if not safe_title(event) or len(currency) > 80:
   await interaction.response.send_message('Invalid event name or currency.', ephemeral=True)
   return
  rule = {'kind': category.value, 'days': days}
  if currency.strip() and category.value == 'shop':
   rule['spend_currency'] = currency.strip()
   rule['reminder_hours_before_end'] = 1
  async with self._lock:
   b = self._read(interaction.guild_id)
   b['rules'][event.strip()] = rule
   self._signal(b, interaction.guild_id)
  await interaction.response.send_message(
   f'Event rule updated for {discord.utils.escape_mentions(event)}. The Pi will receive it on its next connection.',
   ephemeral=True)

 @ron.command(name='info', description='Read or research a sourced WoS event guide')
 async def info_cmd(self, interaction: discord.Interaction, event: str):
  if not await self._manager(interaction):
   return
  if not safe_title(event):
   await interaction.response.send_message('Invalid event name.', ephemeral=True)
   return
  b = self._read(interaction.guild_id)
  result = b['research'].get(event)
  if result:
   await interaction.response.send_message(
    discord.utils.escape_mentions(str(result))[:1900], ephemeral=True)
   return
  # Web research may exceed Discord's initial response deadline.
  await interaction.response.defer(thinking=True, ephemeral=True)
  try:
   result, _ = await self._research_guide(event, interaction.guild_id)
   reply = discord.utils.escape_mentions(str(result))[:1900]
  except web.HTTPServiceUnavailable:
   reply = 'Research is unavailable. Check the OpenAI API configuration on Railway.'
  await interaction.followup.send(reply, ephemeral=True)

 @ron.command(name='interval', description='Set the interval for chat or Alliance Help checks')
 @app_commands.choices(kind=[app_commands.Choice(name='Chat', value='chat'),
                             app_commands.Choice(name='Alliance Help', value='help')])
 async def interval_cmd(self, interaction: discord.Interaction,
                        kind: app_commands.Choice[str], seconds: app_commands.Range[int, 5, 3600]):
  if not await self._manager(interaction):
   return
  async with self._lock:
   b = self._read(interaction.guild_id)
   b['schedules'][kind.value]['interval_seconds'] = seconds
   self._signal(b, interaction.guild_id)
  await interaction.response.send_message(
   f'{kind.value} interval set to {seconds} seconds UTC-independent; Pi will sync.', ephemeral=True)

 @ron.command(name='channel', description='Compatibility: add a Ron channel through council settings')
 async def channel_cmd(self, interaction: discord.Interaction, channel: discord.TextChannel):
  if not await self._manager(interaction):
   return
  if channel.guild.id != interaction.guild_id:
   await interaction.response.send_message('Channel must belong to this server.', ephemeral=True)
   return
  me = interaction.guild.me if interaction.guild else None
  if me is not None and not channel.permissions_for(me).send_messages:
   await interaction.response.send_message('HotBot cannot send messages in that channel.', ephemeral=True)
   return
  async with self._lock:
   self.bot.settings.add_feature_channel(interaction.guild_id, 'ron', channel.id)
  await interaction.response.send_message(
   f'Ron feature **ron** added to {channel.mention}; council feature settings updated.',
   ephemeral=True)

 @ron.command(name='retry_failed', description='Retry failed Ron notifications after resolving channel permissions')
 async def retry_failed_cmd(self, interaction: discord.Interaction):
  if not await self._manager(interaction):
   return
  gid = interaction.guild_id
  async with self._lock:
   b = self._read(gid)
   count = 0
   for record in b['deliveries'].values():
    if isinstance(record, dict) and record.get('state') == 'failed':
     record['state'] = 'queued'
     count += 1
   self._save(b, gid)
  await self._deliver_pending()
  await interaction.response.send_message(
   f'Retried {count} failed notifications. Uncertain deliveries require manual review to avoid duplicates.',
   ephemeral=True)

 @ron.command(name='chat_send',description='Send one approved message to WoS Alliance Chat')
 async def chat_send_cmd(self,interaction:discord.Interaction,message:str):
  if not await self._manager(interaction):return
  # Works in every configured HotBot server; the single tablet queue is shared.
  msg=await self._queue_chat_message(interaction.guild_id,message)
  await interaction.response.send_message(msg[:1900],ephemeral=True)

 @ron.command(name='diagnose',description='Queue Chat, Task List, Mail, Calendar and Help checks')
 async def diagnose_cmd(self,interaction:discord.Interaction):
  if not await self._manager(interaction):return
  queued=[];existing=[]
  async with self._lock:
   b=self._read(interaction.guild_id)
   for kind in ('chat','task_list','mail','calendar','help'):
    if any(j.get('kind')==kind and j.get('state') in ('queued','running','processing')
           for j in b['jobs'] if isinstance(j,dict)):
     existing.append(kind)
    else:
     b['jobs'].append({'id':'check_'+secrets.token_hex(12),'kind':kind,
                       'state':'queued','created_utc':utcnow()})
     queued.append(kind)
   if queued:self._signal(b,interaction.guild_id)
  await interaction.response.send_message(
    f"Queued together: {', '.join(queued) or 'none'}. "
    f"Already running: {', '.join(existing) or 'none'}. "
    'The Pi executes one tablet action at a time; /ron status will show results and failures.',ephemeral=True)

 @ron.command(name='chat_recent',description='Review recent OCR chat readings privately')
 async def chat_recent_cmd(self,interaction:discord.Interaction):
  if not await self._manager(interaction):return
  b=self._read(interaction.guild_id)
  rows=list(b['chat_messages'].values())[-12:]
  result='\n'.join(discord.utils.escape_mentions(str(x.get('text',''))[:220]) for x in rows)
  await interaction.response.send_message(result[:1900] or 'No recent recognised WoS chat yet.',ephemeral=True)

 @ron.command(name='check', description='Queue one check for the Pi, without opening the game on Railway')
 @app_commands.choices(kind=[app_commands.Choice(name=k.replace('_', ' ').title(), value=k)
                             for k in sorted(JOBS)])
 async def check_cmd(self, interaction: discord.Interaction, kind: app_commands.Choice[str]):
  if not await self._manager(interaction):
   return
  gid = interaction.guild_id
  async with self._lock:
   b = self._read(gid)
   active = next((j for j in b['jobs'] if isinstance(j, dict) and
                  j.get('kind') == kind.value and j.get('state') in ('queued','running','processing')), None)
   if active:
    result = 'Already queued'
   else:
    b['jobs'].append({'id': 'check_' + secrets.token_hex(12), 'kind': kind.value,
                      'state': 'queued', 'created_utc': utcnow()})
    self._signal(b, gid)
    result = 'Queued'
  await interaction.response.send_message(
   f'{result}: {kind.value}. Check /ron status for progress.', ephemeral=True)

 @ron.command(name='schedule', description='Set the daily UTC check time and enable/disable a job')
 @app_commands.choices(kind=[app_commands.Choice(name=k.replace('_', ' ').title(), value=k)
                             for k in ('calendar', 'mail', 'task_list', 'chat', 'help', 'notice', 'personal')])
 async def schedule_cmd(self, interaction: discord.Interaction,
                        kind: app_commands.Choice[str], enabled: bool,
                        utc_hour: app_commands.Range[int, 0, 23]=0,
                        utc_minute: app_commands.Range[int, 0, 59]=0):
  if not await self._manager(interaction):
   return
  gid = interaction.guild_id
  async with self._lock:
   b = self._read(gid)
   old = b['schedules'].get(kind.value, {})
   if old.get('cadence') == 'daily':
    old.update(enabled=enabled, utc_hour=utc_hour, utc_minute=utc_minute)
   elif old.get('cadence') == 'hourly':
    old.update(enabled=enabled, utc_minute=utc_minute)
   else:
    old['enabled'] = enabled
   b['schedules'][kind.value] = old
   self._signal(b, gid)
  await interaction.response.send_message(
   f'{kind.value} schedule: {old}. Saved on HotBot; Pi will sync.', ephemeral=True)


 # ---- simple Discord !commands (same permission as the /ron slash commands) ----

 PREFIX_CHECKS = {'calendar': 'calendar', 'mail': 'mail', 'task': 'task_list', 'tasks': 'task_list',
                  'task_list': 'task_list', 'chat': 'chat', 'help': 'help', 'notice': 'notice',
                  'personal': 'personal'}
 PREFIX_HELP = ('**Ron commands** (Manage Server permission, any configured HotBot server)\n'
                '`!ron dashboard` — private link to the Pi dashboard: switches, setup checklist, calibration\n'
                '`!ron status` — Pi health, recent checks, Help All state\n'
                '`!ron say <message>` — post a message in WoS Alliance Chat\n'
                '`!ron chat` — DM you the latest WoS chat readings\n'
                '`!ron check <calendar|mail|task|chat|help|notice>` — queue one scan\n'
                '`!ron diagnose` — queue Chat, Task List, Mail, Calendar and Help checks\n'
                '`!ron monitor on|off|status` — start or stop the Pi monitor\n'
                '`!ron map` — scroll and photograph the whole state map (`status`, `stop`)\n'
                '`!ron remind` — event reminders: daily briefing, "ends in 24 h/1 h", store reminders (`!ron remind help`)\n'
                '`!ron daily` — the daily "Before reset" message (Stamina, Arena, likes, stores/events ending): `on|off`, `time 23:45`, `chat on|off`\n'
                '`!ron likes` — daily "like the Frostdragon Tyrant for gems" reminder after Tyrant (15 min before reset)\n'
                '`!ron helpall on|off|status` — control Alliance Help All on the Pi\n'
                '`!ron rescue on|off|status` — rescue mode: gets the tablet back to the World Map if Ron is stuck (OFF by default)\n'
                'In WoS Alliance Chat, R4/R5 can type `!ron helpall on|off` any time.\n'
                '`!ron helpall lock` / `unlock` — block or allow that chat control\n'
                'Slash versions: `/ron status`, `/ron chat_send`, `/ron check`, `/ron events` …')

 async def _prefix_manager(self, ctx):
  member = ctx.author
  if (ctx.guild is None or ctx.guild.id not in self._guild_ids()
      or not isinstance(member, discord.Member)
      or not (member.guild_permissions.manage_guild or member.guild_permissions.administrator)):
   await ctx.send('Manage Server permission is required in a configured HotBot server.',
                  allowed_mentions=discord.AllowedMentions.none())
   return False
  return True

 @commands.group(name='ron', invoke_without_command=True)
 @commands.guild_only()
 async def ron_prefix(self, ctx: commands.Context):
  if await self._prefix_manager(ctx):
   await ctx.send(self.PREFIX_HELP, allowed_mentions=discord.AllowedMentions.none())

 @ron_prefix.command(name='commands', aliases=['help'])
 async def ron_prefix_commands(self, ctx: commands.Context):
  if await self._prefix_manager(ctx):
   await ctx.send(self.PREFIX_HELP, allowed_mentions=discord.AllowedMentions.none())

 @ron_prefix.command(name='dashboard', aliases=['web', 'setup'])
 async def ron_prefix_dashboard(self, ctx: commands.Context):
  if not await self._prefix_manager(ctx):
   return
  try:
   await ctx.author.send(self._dashboard_message())
   await ctx.send('Sent the Ron dashboard link to your DMs.')
  except (discord.Forbidden, discord.HTTPException):
   await ctx.send('I could not DM you. Enable DMs from this server, or use `/ron dashboard`.')

 @ron_prefix.command(name='status')
 async def ron_prefix_status(self, ctx: commands.Context):
  if await self._prefix_manager(ctx):
   await ctx.send('\n'.join(self._status_lines(ctx.guild.id))[:1900],
                  allowed_mentions=discord.AllowedMentions.none())

 @ron_prefix.command(name='say', aliases=['send'])
 async def ron_prefix_say(self, ctx: commands.Context, *, message: str = ''):
  if not await self._prefix_manager(ctx):
   return
  if not message.strip():
   await ctx.send('Usage: `!ron say <message for WoS Alliance Chat>`')
   return
  await ctx.send((await self._queue_chat_message(ctx.guild.id, message))[:1900],
                 allowed_mentions=discord.AllowedMentions.none())

 @ron_prefix.command(name='chat', aliases=['recent'])
 async def ron_prefix_chat(self, ctx: commands.Context):
  if not await self._prefix_manager(ctx):
   return
  rows = list(self._read(ctx.guild.id)['chat_messages'].values())[-12:]
  text = '\n'.join(discord.utils.escape_mentions(str(x.get('text', ''))[:220]) for x in rows)
  try:
   # Alliance chat is private to the alliance, so it goes to the officer's DMs.
   await ctx.author.send((text or 'No recent recognised WoS chat yet.')[:1900])
   await ctx.send('Sent the latest WoS chat readings to your DMs.')
  except (discord.Forbidden, discord.HTTPException):
   await ctx.send('I could not DM you. Enable DMs from this server, or use `/ron chat_recent`.')

 @ron_prefix.command(name='check', aliases=['scan'])
 async def ron_prefix_check(self, ctx: commands.Context, kind: str = ''):
  if not await self._prefix_manager(ctx):
   return
  job = self.PREFIX_CHECKS.get(kind.strip().casefold())
  if job is None:
   await ctx.send('Usage: `!ron check calendar|mail|task|chat|help|notice`')
   return
  result = await self._queue_check(ctx.guild.id, job)
  await ctx.send(f'{result}: {job}. Use `!ron status` for progress.')

 @ron_prefix.command(name='diagnose')
 async def ron_prefix_diagnose(self, ctx: commands.Context):
  if not await self._prefix_manager(ctx):
   return
  done = [await self._queue_check(ctx.guild.id, k) for k in ('chat', 'task_list', 'mail', 'calendar', 'help')]
  await ctx.send(f"Diagnosis requested ({', '.join(done)}). The Pi runs one tablet action at a time; "
                 'use `!ron status` for results.')

 @ron_prefix.command(name='rescue')
 async def ron_prefix_rescue(self, ctx: commands.Context, state: str = ''):
  """!ron rescue on|off|status — the backup that gets the tablet home. OFF unless turned on."""
  if not await self._prefix_manager(ctx):
   return
  word = state.strip().casefold()
  if word in ('on', 'off'):
   async with self._lock:
    states = {}
    who = getattr(ctx.author, 'display_name', '') or 'an officer'
    changed = self._set_rescue(word == 'on', f'Discord ({who})', states, self._guild_ids())
    for gid in changed:
     self._save(states[gid], gid)
   if not changed:
    await ctx.send(f'Rescue mode is already **{word.upper()}**.')
   await self._deliver_pending()
   return
  await ctx.send('Rescue mode is **' + ('ON' if self._rescue_on() else 'OFF') + '**. '
                 'Use `!ron rescue on` or `!ron rescue off` (also a switch on the Pi dashboard).')

 @ron_prefix.group(name='monitor', invoke_without_command=True)
 async def ron_prefix_monitor(self, ctx: commands.Context):
  if await self._prefix_manager(ctx):
   await ctx.send('Usage: `!ron monitor on|off|status`')

 @ron_prefix_monitor.command(name='on')
 async def ron_monitor_on(self, ctx: commands.Context):
  if await self._prefix_manager(ctx):
   await ctx.send(await self._set_monitor(ctx.guild.id, True, ctx.author.id),
                  allowed_mentions=discord.AllowedMentions.none())

 @ron_prefix_monitor.command(name='off')
 async def ron_monitor_off(self, ctx: commands.Context):
  if await self._prefix_manager(ctx):
   await ctx.send(await self._set_monitor(ctx.guild.id, False, ctx.author.id),
                  allowed_mentions=discord.AllowedMentions.none())

 @ron_prefix_monitor.command(name='status')
 async def ron_monitor_status(self, ctx: commands.Context):
  if not await self._prefix_manager(ctx):
   return
  caps = self._capabilities_for(self._guild_ids())
  state = 'ON' if caps.get('monitor_enabled') else 'OFF' if 'monitor_enabled' in caps else 'unknown (the Pi has not reported yet)'
  await ctx.send(f'Pi monitor is **{state}**.')


 # ---- whole-map scan (!ron map) ---------------------------------------------------------

 def _map_read(self):
  raw = load_global_json(MAP_DATA, {})
  return raw if isinstance(raw, dict) else {}

 def _map_save(self, m):
  m['updated_utc'] = utcnow()
  save_global_json(MAP_DATA, m)

 def _map_monitor(self, m, enabled):
  """Queue a monitor switch. False means another switch is still waiting."""
  if self._active_tablet_job('monitor_control'):
   return False
  b = self._read(m['guild_id'])
  self._append_monitor_job(b, enabled, 'map_scan')
  self._save(b, m['guild_id'])
  return True

 def _map_monitor_on(self):
  # The Pi confirms a switch within seconds but reports its full state only every couple of minutes.
  done = [j for gid in self._guild_ids() for j in self._read(gid)['jobs']
          if isinstance(j, dict) and j.get('kind') == 'monitor_control' and j.get('state') == 'completed']
  last = max(done, key=lambda j: str(j.get('updated_utc') or ''), default=None)
  at = parsed_utc(last.get('updated_utc')) if last else None
  if at and datetime.now(timezone.utc) - at < timedelta(minutes=4):
   return bool(last.get('enabled'))
  return bool(self._capabilities_for(self._guild_ids()).get('monitor_enabled'))

 def _map_finish(self, m, state, detail):
  m.update(state=state, detail=str(detail)[:400], notify=True, stop=False)

 def _expire_everywhere(self):
  for gid in self._guild_ids():
   b = self._read(gid)
   if expire_stale_jobs(b):
    self._save(b, gid)

 async def _map_start(self, guild_id, channel_id, kind='map'):
  async with self._lock:
   m = self._map_read()
   if m.get('state') in MAP_ACTIVE:
    return 'A map scan is already going. `!ron map status` shows progress.'
   if m.get('restore') or m.get('monitor_touched'):
    return 'Ron is still putting his monitor back from the last scan. Try again in a minute.'
   scanner = parsed_utc(m.get('scanner_seen'))
   if scanner is None or datetime.now(timezone.utc) - scanner > timedelta(minutes=5):
    return 'The map scanner is not running on the Pi, so nothing was queued.'
   self._expire_everywhere()
   was_on = self._map_monitor_on()
   m = {'id': 'map_' + secrets.token_hex(12), 'guild_id': int(guild_id), 'channel_id': int(channel_id),
        'state': 'queued', 'detail': 'Waiting for the tablet', 'created_utc': utcnow(),
        'offered_after': utcnow(), 'restore': was_on, 'monitor_touched': False, 'recoveries': 0,
        'posted': [], 'stop': False, 'notify': False, 'scanner_seen': m.get('scanner_seen'), 'kind': kind,
        'banners_auto': m.get('banners_auto'),
        'scanner': m.get('scanner', 'ron-map-scan/1.0.0')}
   if was_on and not self._map_monitor(m, False):
    return 'A Monitor change is already waiting for the Pi. Try again in a minute.'
   self._map_save(m)
  if kind == 'nodes':
   return 'Resource node scan queued. `!ron map status` shows progress.'
  if kind == 'banners':
   return 'Banner sweep queued. Ron reads every banner name on the map and posts banners.json at the end. `!ron map status` shows progress.'
  return ('Map scan queued. ' + ('Ron pauses his other jobs, scrolls' if was_on else 'Ron scrolls')
          + ' the whole map and sends one ZIP here at the end. `!ron map status` shows progress.')

 def _map_latest(self):
  """Version of the scanner that ships with this HotBot build."""
  if self._map_version is None:
   try:
    text = (Path(__file__).resolve().parents[2] / 'tools/ron_map/ron_map_scan.py').read_text('utf-8')
    self._map_version = re.search(r"(?m)^__version__ = '([0-9.]+)'", text).group(1)
   except (OSError, AttributeError):
    self._map_version = ''
  return self._map_version

 async def map_next(self, request):
  """The Pi scanner asks for work. Offered only once Ron's monitor has let go of the tablet."""
  self._auth(request)
  async with self._lock:
   m = self._map_read()
   now = datetime.now(timezone.utc)
   seen = parsed_utc(m.get('scanner_seen'))
   if seen is None or (now - seen).total_seconds() > 60:
    m['scanner_seen'] = utcnow()
    save_global_json(MAP_DATA, m)
   after = parsed_utc(m.get('offered_after'))
   agent = str((request.headers or {}).get('User-Agent') or '')[:60]
   announced = set()
   if agent.startswith('ron-map-scan/') and agent != m.get('scanner', 'ron-map-scan/1.0.0'):
    # A new scanner never starts or retries a scan by itself: scans run only when asked.
    m['scanner'] = agent
    save_global_json(MAP_DATA, m)
   if scanner_version(agent) > (0, 0, 0):
    states = {}
    announced = self._note_version('scanner', agent.split('/', 1)[1],
                                   'Ron map scanner updated to ' + agent.split('/', 1)[1] + ' on the Pi.',
                                   states, self._guild_ids())
    for gid in announced:
     self._save(states[gid], gid)
   ready = (m.get('state') == 'queued' and not m.get('stop') and after is not None and after <= now
            and not self._map_monitor_on() and not self._active_tablet_job('monitor_control'))
   job = {'id': m['id']} if ready else None
   if job and m.get('kind') == 'nodes':
    job['route'] = MAP_NODE_ROUTE
   if job and m.get('kind') == 'banners':
    b = load_global_json(MAP_BANNER_DATA, {})
    done = set(b.get('covered', [])) if isinstance(b, dict) and not b.get('complete') else set()
    job['cells'] = cells_left(self._map_cells(), done) or self._map_cells()
  if announced:
   await self._deliver_pending()
  return web.json_response({'job': job, 'latest': self._map_latest(), 'rescue': self._rescue_on()})

 def _map_cells(self):
  try:
   return json.loads((Path(__file__).resolve().parents[2] / 'tools/ron_map/land_cells.json').read_text('utf-8'))
  except (OSError, ValueError):
   return [[r, 0, 119] for r in range(120)]

 async def _read_big(self, request, limit):
  """Read a picture body past the 96 KB request limit, the way map_image does."""
  data = bytearray()
  async for chunk in request.content.iter_chunked(65536):
   data += chunk
   if len(data) > limit:
    raise web.HTTPBadRequest(text='Picture too large')
  return bytes(data)

 async def map_read(self, request):
  """One close-up view from the banner sweep: read the names on it and add them to the list."""
  self._auth(request)
  q = request.query
  try:
   at = (int(q.get('x')), int(q.get('y')))
   off = json.loads(q.get('off') or '')
   off = [[float(off[0][0]), float(off[0][1])], [float(off[1][0]), float(off[1][1])]]
  except (TypeError, ValueError, IndexError, KeyError):
   raise web.HTTPBadRequest(text='Bad view')
  pre = getattr(request, 'content_type', '') == 'application/json'   # read on the Pi: just the names come
  data = await self._read_big(request, 200_000 if pre else 12_000_000)
  if not data:
   raise web.HTTPBadRequest(text='Bad picture')
  async with self._lock:
   m = self._map_read()
   if not m.get('id') or q.get('id') != m['id'] or m.get('state') not in ('queued', 'running'):
    return web.json_response({'stop': True, 'labels': 0})
  try:
   if pre:
    d = json.loads(data)
    got = ([(str(f[0])[:8], str(f[1]), float(f[2]), float(f[3])) for f in d.get('found', [])][:200],
           (int(d['size'][0]), int(d['size'][1])), [str(t)[:40] for t in d.get('seen', [])][:40],
           (int(d['spot'][0]), int(d['spot'][1])) if d.get('spot') else None)
   else:
    got = await asyncio.get_running_loop().run_in_executor(None, read_view, data)
   found, size, seen = got[0], got[1], (got[2] if len(got) > 2 else [])
   spot = got[3] if len(got) > 3 else None
   if spot and max(abs(spot[0] - at[0]), abs(spot[1] - at[1])) <= 60:
    at = spot                                   # the game's own X:Y beats Ron's reckoning
   else:
    spot = None
  except Exception as exc:
   err('Ron banner sweep: could not read a view: ' + type(exc).__name__)
   return web.json_response({'labels': 0, 'total': 0})
  async with self._lock:
   b = load_global_json(MAP_BANNER_DATA, {})
   if not isinstance(b, dict) or b.get('complete') or 'items' not in b:
    b = {'scan': m['id'], 'items': [], 'covered': []}
   b['scan'] = m['id']
   n = merge_labels(b['items'], found, at, off, size)
   b['covered'] = sorted(set(b.get('covered', [])) | covered_cells(at, off, size))
   b['made'] = utcnow()
   save_global_json(MAP_BANNER_DATA, b)
   total = sum(1 for it in b['items'] if it[1] == 'Banner')
  sample = ' '.join(re.sub(r'[^\w\[\]:]', '', t) for t in seen[:8])[:120]
  reply = {'labels': n, 'total': total, 'words': len(seen), 'sample': sample}
  if spot:
   reply['spot'] = [int(spot[0]), int(spot[1])]   # Ron uses it to correct where he thinks he is
  return web.json_response(reply)

 async def rescue(self, request):
  """The Pi's rescue watchdog says what it did to get the tablet back home."""
  self._auth(request)
  try:
   d = await request.json()
  except (ValueError, TypeError):
   raise web.HTTPBadRequest()
  stage = d.get('stage') if isinstance(d, dict) else None
  if stage not in RESCUE_STAGES:
   raise web.HTTPBadRequest(text='Invalid stage')
  text = ' '.join(str(d.get('detail') or '').split())[:300] or RESCUE_STAGES[stage]
  info(f'Ron rescue: {stage} - {text}')
  if stage == 'look':
   return web.json_response({'ok': True})
  if not self._rescue_on():
   # Rescue mode is off: never post (an older scanner may still report).
   return web.json_response({'ok': True, 'skipped': True})
  async with self._lock:
   for gid in self._guild_ids():
    b = self._read(gid)
    ident = 'rescue_' + secrets.token_hex(8)
    for cid in dict.fromkeys(self.bot.settings.feature_channels(gid, 'ron')):
     b['deliveries'][ident + ':' + str(cid)] = {
      'id': ident, 'channel_id': int(cid), 'title': 'Ron rescue',
      'data': {'notice_type': 'rescue', 'text': text}, 'state': 'queued'}
    self._save(b, gid)
  await self._deliver_pending()
  return web.json_response({'ok': True})

 async def rescue_image(self, request):
  """A picture of the screen the rescue watchdog could not get past."""
  self._auth(request)
  data = await self._read_big(request, MAP_IMAGE_MAX)
  if not data.startswith(b'\xff\xd8'):
   raise web.HTTPBadRequest(text='Invalid picture')
  if not self._rescue_on():
   return web.json_response({'ok': True, 'skipped': True})
  now = datetime.now(timezone.utc)
  if self._rescue_picture_at and now - self._rescue_picture_at < timedelta(minutes=5):
   return web.json_response({'ok': True, 'skipped': True})
  self._rescue_picture_at = now
  for gid in self._guild_ids():
   for cid in dict.fromkeys(self.bot.settings.feature_channels(gid, 'ron')):
    await self._map_send(gid, cid, '**Ron rescue** — what the tablet shows right now', data, 'ron-tablet.jpg')
  return web.json_response({'ok': True})

 async def map_status(self, request):
  self._auth(request)
  try:
   d = await request.json()
  except (ValueError, TypeError):
   raise web.HTTPBadRequest()
  state = d.get('state') if isinstance(d, dict) else None
  if state not in ('running', 'completed', 'failed', 'lost'):
   raise web.HTTPBadRequest(text='Invalid state')
  async with self._lock:
   m = self._map_read()
   if not m.get('id') or d.get('id') != m['id'] or m.get('state') not in ('queued', 'running'):
    return web.json_response({'stop': True})
   running_on = re.fullmatch(r'ron-map-scan/(\d+)\.(\d+)\.(\d+)', str((request.headers or {}).get('User-Agent') or ''))
   if (running_on and state == 'running' and not m.get('stop')
       and tuple(map(int, running_on.groups())) < tuple(map(int, MAP_SCANNER_MIN.split('.')))):
    # Quietly end it here; map_next() starts it again as soon as the newer scanner reports in.
    m.update(state='failed', detail='Restarting on the newer scanner', notify=False, scanner=running_on.group(0))
    self._map_save(m)
    info('Ron map scan: handing over to a newer scanner')
    return web.json_response({'stop': True})
   detail = str(d.get('detail') or '')[:400]
   info(f"Ron map scan: {state} - {' '.join(detail.split())}")
   if m.get('stop'):
    if state != 'running':
     self._map_finish(m, 'stopped', 'Stopped')
   elif state == 'running':
    m.update(state='running', detail=detail)
   elif state == 'lost' and m.get('recoveries', 0) < MAP_MAX_RECOVERIES:
    # Ron's own monitor knows how to get the tablet back to the World Map.
    m.update(state='recovering', detail=detail, recoveries=m.get('recoveries', 0) + 1,
             phase='start', phase_utc=utcnow())
   else:
    self._map_finish(m, 'completed' if state == 'completed' else 'failed', detail)
   stop = bool(m.get('stop')) or m['state'] not in MAP_ACTIVE
   self._map_save(m)
  await self._map_tick()
  return web.json_response({'stop': stop})

 async def map_image(self, request):
  """One finished picture. Posted once, even when the Pi retries it."""
  self._auth(request)
  name = request.query.get('name', '')
  if not re.fullmatch(r'[a-z0-9_-]{1,40}\.jpg', name):
   raise web.HTTPBadRequest(text='Invalid name')
  data = bytearray()
  async for chunk in request.content.iter_chunked(65536):
   data += chunk
   if len(data) > MAP_IMAGE_MAX:
    raise web.HTTPBadRequest(text='Picture too large')
  if not data.startswith(b'\xff\xd8\xff'):
   raise web.HTTPBadRequest(text='Not a JPEG')
  async with self._lock:
   m = self._map_read()
   ident = m.get('id')
   if not ident or request.query.get('id') != ident or m.get('state') != 'running':
    raise web.HTTPBadRequest(text='No such scan')
   live = re.fullmatch(r'live(-\d\d)?\.jpg', name)
   if live:                        # what the tablet shows now: one file, replaced each time, never posted
    view = m.get('view')
    if not view:
     view = m['view'] = 'view-' + secrets.token_hex(20) + '.jpg'
     self._map_save(m)
     info(f"Ron map scan: tablet view https://{str(getattr(request, 'host', '') or '')[:200]}/ron/map/file/{view}")
    (self._map_folder() / view.replace('.jpg', (live.group(1) or '') + '.jpg')).write_bytes(data)
    return web.json_response({'ok': True})
   if name in m['posted']:
    return web.json_response({'ok': True})
   if (ident, name) in self._map_posting:
    raise web.HTTPServiceUnavailable(text='Still posting')
   self._map_posting.add((ident, name))
  try:
   # Pictures are no longer posted one by one; only older scanners still send them.
   async with self._lock:
    m = self._map_read()
    if m.get('id') == ident:
     m['posted'].append(name)
     self._map_save(m)
  finally:
   self._map_posting.discard((ident, name))
  return web.json_response({'ok': True})

 def _map_folder(self):
  folder = global_json_path(MAP_DATA).parent / 'ron_map_zips'
  folder.mkdir(parents=True, exist_ok=True)
  return folder

 def _map_tidy(self, keep=None, now=None):
  now = (now or datetime.now(timezone.utc)).timestamp()
  for f in self._map_folder().iterdir():
   if f.name != keep and ((keep is not None and f.suffix == '.zip') or now - f.stat().st_mtime > MAP_ZIP_KEEP.total_seconds()):
    f.unlink(missing_ok=True)

 async def map_zip(self, request):
  """The finished ZIP, in order, one part at a time. A repeated part is harmless."""
  self._auth(request)
  try:
   part, parts = int(request.query.get('part', '')), int(request.query.get('parts', ''))
  except ValueError:
   raise web.HTTPBadRequest(text='Invalid part')
  data = bytearray()
  async for chunk in request.content.iter_chunked(65536):
   data += chunk
   if len(data) > MAP_IMAGE_MAX:
    raise web.HTTPBadRequest(text='Part too large')
  if not data or not 0 <= part < parts <= 100:
   raise web.HTTPBadRequest(text='Invalid part')
  async with self._lock:
   m = self._map_read()
   if not m.get('id') or request.query.get('id') != m['id'] or m.get('state') != 'running':
    raise web.HTTPBadRequest(text='No such scan')
   if part == 0:
    m['zip'] = {'name': 'map-' + secrets.token_hex(20) + '.zip', 'next': 0, 'ready': False,
                'host': str(getattr(request, 'host', '') or '')[:200]}
    self._map_tidy(keep=m['zip']['name'])
   z = m.get('zip') or {}
   if part < z.get('next', 0):
    return web.json_response({'ok': True})
   if part != z.get('next'):
    raise web.HTTPBadRequest(text='Part out of order')
   path = self._map_folder() / z['name']
   size = path.stat().st_size if path.exists() else 0
   if size + len(data) > MAP_ZIP_MAX:
    raise web.HTTPBadRequest(text='ZIP too large')
   with path.open('ab' if part else 'wb') as f:
    f.write(data)
   z.update(next=part + 1, ready=part + 1 == parts, size=size + len(data))
   m['zip'] = z
   self._map_save(m)
  return web.json_response({'ok': True})

 async def planner_page(self, request):
  """The State 2222 territory planner page, for anyone with the link."""
  page = Path(__file__).resolve().with_name('territory_planner.html')
  if not page.is_file():
   raise web.HTTPNotFound()
  return web.FileResponse(page, headers={'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'public, max-age=300'})

 async def planner_banners(self, request):
  """The latest banners Ron read, in the shape the planner loads. Read only."""
  async with self._lock:
   b = load_global_json(MAP_BANNER_DATA, {})
   if not isinstance(b, dict) or not b.get('items'):
    raise web.HTTPNotFound()
   if not b.get('made'):                       # stamped once, so the planner knows when the scan changes
    b['made'] = utcnow()
    save_global_json(MAP_BANNER_DATA, b)
  return web.Response(body=banners_file(b['items'], b['made']), content_type='application/json',
                      headers={'Cache-Control': 'public, max-age=60', **PLANNER_CORS})

 def _plan_path(self, tag):
  if not re.fullmatch(r'[A-Za-z0-9]{2,5}', tag or ''):
   raise web.HTTPNotFound(headers=PLANNER_CORS)
  folder = global_json_path(MAP_DATA).parent / 'map_plans'
  folder.mkdir(parents=True, exist_ok=True)
  return folder / f'{tag}.json'

 def _plan_saves(self, path):
  try:
   saves = json.loads(path.read_text('utf-8'))
   return saves if isinstance(saves, list) else []
  except (OSError, ValueError):
   return []

 async def planner_plans(self, request):
  """Every alliance's latest shared plan: who saved it and when."""
  folder = global_json_path(MAP_DATA).parent / 'map_plans'
  out = {}
  for path in sorted(folder.glob('*.json')) if folder.is_dir() else []:
   saves = self._plan_saves(path)
   if saves:
    out[path.stem] = {'saved': saves[-1].get('saved'), 'by': saves[-1].get('by', ''), 'n': len(saves)}
  return web.json_response(out, headers={'Cache-Control': 'no-store', **PLANNER_CORS})

 async def planner_plan_get(self, request):
  """One alliance's shared plan: the latest, or an earlier save with ?v=<number>."""
  saves = self._plan_saves(self._plan_path(request.match_info.get('tag')))
  if not saves:
   raise web.HTTPNotFound(headers=PLANNER_CORS)
  try:
   i = int(request.query.get('v', len(saves) - 1))
  except ValueError:
   raise web.HTTPBadRequest(text='Bad version', headers=PLANNER_CORS)
  if not 0 <= i < len(saves):
   raise web.HTTPNotFound(headers=PLANNER_CORS)
  history = [{'v': k, 'saved': x.get('saved'), 'by': x.get('by', '')} for k, x in enumerate(saves)][::-1]
  return web.json_response({'v': i, 'saved': saves[i].get('saved'), 'by': saves[i].get('by', ''),
                            'state': saves[i].get('state'), 'history': history}, headers={'Cache-Control': 'no-store', **PLANNER_CORS})

 async def planner_plan_save(self, request):
  """Save an alliance's plan for everyone. Anyone with the link may; the last 30 saves are kept."""
  tag = request.match_info.get('tag')
  path = self._plan_path(tag)
  now = time.monotonic()
  last = getattr(self, '_plan_last', {})
  if now - last.get(tag, -99) < 3:
   raise web.HTTPTooManyRequests(text='Saved a moment ago', headers=PLANNER_CORS)
  try:
   body = json.loads(await self._read_big(request, 1_500_000))
   state, by = body['state'], str(body.get('by') or '')[:24]
   if not isinstance(state, dict) or state.get('v') != 3 or not isinstance(state.get('al'), dict):
    raise ValueError('not a plan')
  except (ValueError, KeyError, TypeError):
   raise web.HTTPBadRequest(text='Not a planner save', headers=PLANNER_CORS)
  state.pop('scan', None)
  async with self._lock:
   saves = self._plan_saves(path)
   saves.append({'saved': utcnow(), 'by': by, 'state': state})
   saves = saves[-30:]
   tmp = path.with_suffix('.tmp')
   tmp.write_text(json.dumps(saves, separators=(',', ':')), 'utf-8')
   tmp.replace(path)
   last[tag] = now
   self._plan_last = last
  return web.json_response({'v': len(saves) - 1, 'saved': saves[-1]['saved']}, headers={'Cache-Control': 'no-store', **PLANNER_CORS})

 async def map_file(self, request):
  """Download by its unguessable name. No listing, no other files."""
  name = request.match_info.get('name', '')
  path = self._map_folder() / name
  if re.fullmatch(r'view-[0-9a-f]{40}(-\d\d)?\.jpg', name) and path.is_file():
   return web.FileResponse(path, headers={'Content-Type': 'image/jpeg', 'Cache-Control': 'private, no-store'})
  if not re.fullmatch(r'map-[0-9a-f]{40}\.zip', name) or not path.is_file():
   raise web.HTTPNotFound()
  return web.FileResponse(path, headers={'Content-Disposition': 'attachment; filename="ron-map.zip"',
                                         'Content-Type': 'application/zip', 'Cache-Control': 'private, no-store'})

 async def _map_send(self, gid, cid, text, data=None, name=None):
  try:
   channel = self.bot.get_channel(int(cid)) or await self.bot.fetch_channel(int(cid))
   if not getattr(channel, 'guild', None) or channel.guild.id != int(gid):
    return False
   extra = {'file': discord.File(io.BytesIO(data), filename=name)} if data else {}
   await channel.send(text or None, allowed_mentions=discord.AllowedMentions.none(), **extra)
   return True
  except (discord.Forbidden, discord.HTTPException, ValueError, TypeError) as exc:
   err(f'Ron map scan could not post: {type(exc).__name__}')
   return False

 async def _map_tick(self, now=None):
  """Timeouts, recovery steps, the final message and putting the monitor back."""
  now = now or datetime.now(timezone.utc)
  message = None
  async with self._lock:
   m = self._map_read()
   if not m.get('id'):
    return
   before = json.dumps(m, sort_keys=True)
   self._expire_everywhere()
   state = m.get('state')
   updated = parsed_utc(m.get('updated_utc')) or now
   if state in ('queued', 'recovering') and m.get('stop'):
    self._map_finish(m, 'stopped', 'Stopped')
   elif state == 'queued':
    waited = now - (parsed_utc(m.get('offered_after')) or updated)
    if waited > MAP_PAUSE_LIMIT and self._map_monitor_on():
     self._map_finish(m, 'failed', "Ron's monitor did not switch off, so the scan did not start.")
    elif waited > MAP_QUEUE_LIMIT:
     self._map_finish(m, 'failed', 'The map scanner on the Pi did not pick the job up.')
   elif state == 'running' and now - updated > MAP_SILENT_LIMIT:
    self._map_finish(m, 'failed', 'The map scanner on the Pi stopped answering.')
   elif state == 'recovering' and m.get('phase') == 'start':
    if self._map_monitor(m, True):
     m.update(phase='navigating', phase_utc=now.isoformat(), monitor_touched=True)
   elif state == 'recovering' and now - (parsed_utc(m.get('phase_utc')) or updated) >= MAP_RECOVER_TIME:
    if self._map_monitor(m, False):
     m.update(state='queued', phase='', offered_after=utcnow())
   if m.get('state') not in MAP_ACTIVE:
    # Leave the monitor exactly how it was before the scan.
    if m.get('restore'):
     if self._map_monitor(m, True):
      m.update(restore=False, monitor_touched=False)
    elif m.get('monitor_touched') and self._map_monitor(m, False):
     m['monitor_touched'] = False
   if m.get('notify'):
    head = {'completed': '**Map scan finished.** ', 'stopped': '**Map scan stopped.**'}
    message = (m['guild_id'], m['channel_id'],
               head.get(m['state'], '**Map scan failed.** ') + ('' if m['state'] == 'stopped' else m['detail']))
    z = m.get('zip') or {}
    if m.get('kind') == 'banners' and m['state'] in ('completed', 'failed', 'stopped', 'lost'):
     b = load_global_json(MAP_BANNER_DATA, {})
     if isinstance(b, dict) and b.get('scan') == m['id'] and b.get('items'):
      left = cells_left(self._map_cells(), set(b.get('covered', [])))
      cells = sum(r[2] - r[1] + 1 for r in self._map_cells()) or 1
      if not left or (m['state'] == 'completed' and sum(r[2] - r[1] + 1 for r in left) < .03 * cells):
       b['complete'] = True
       save_global_json(MAP_BANNER_DATA, b)
      else:
       message = (message[0], message[1], message[2] + f"\nPart done: {sum(r[2] - r[1] + 1 for r in left)} cells left. "
                  "Send `!ron map banners` again to carry on from here.")
      message += ({'banners': banners_file(b.get('items', []), utcnow())},)
    elif z.get('ready') and m['state'] != 'stopped':
     message += (z,)
    m['notify'] = False  # saved first, so a restart never posts it twice
   if json.dumps(m, sort_keys=True) != before:
    self._map_save(m)
  if message:
   await self._map_report(*message)
  self._map_tidy(now=now)

 async def _map_report(self, gid, cid, text, z=None):
  """The one message at the end, with the ZIP or a private link to it."""
  if z and 'banners' in z:
   return await self._map_send(gid, cid, text + '\nLoad banners.json in the territory planner with Load Ron\'s scan.', z['banners'], 'banners.json')
  path = self._map_folder() / z['name'] if z else None
  if not path or not path.is_file():
   return await self._map_send(gid, cid, text)
  if path.stat().st_size <= MAP_ATTACH_MAX and await self._map_send(gid, cid, text, path.read_bytes(), 'ron-map.zip'):
   return True
  size = path.stat().st_size / 1024 / 1024
  return await self._map_send(gid, cid, f"{text}\nZIP, {size:.0f} MB, works for 3 days: "
                                        f"https://{z.get('host')}/ron/map/file/{z['name']}")

 async def _map_loop(self):
  wait_ready = getattr(self.bot, 'wait_until_ready', None)
  if wait_ready:
   await wait_ready()
  while True:
   try:
    await self._map_tick()
   except asyncio.CancelledError:
    raise
   except Exception as exc:
    err('Ron map scan check failed: ' + type(exc).__name__)
   await asyncio.sleep(15)

 @ron_prefix.group(name='map', invoke_without_command=True)
 async def ron_prefix_map(self, ctx: commands.Context, extra: str = ''):
  if not await self._prefix_manager(ctx):
   return
  if extra:
   await ctx.send('Usage: `!ron map`, `!ron map nodes`, `!ron map banners`, `!ron map status`, `!ron map stop`')
   return
  await ctx.send(await self._map_start(ctx.guild.id, ctx.channel.id))

 @ron_prefix_map.command(name='nodes')
 async def ron_map_nodes(self, ctx: commands.Context):
  if not await self._prefix_manager(ctx):
   return
  await ctx.send(await self._map_start(ctx.guild.id, ctx.channel.id, 'nodes'))

 @ron_prefix_map.command(name='banners')
 async def ron_map_banners(self, ctx: commands.Context):
  if not await self._prefix_manager(ctx):
   return
  await ctx.send(await self._map_start(ctx.guild.id, ctx.channel.id, 'banners'))

 @ron_prefix_map.command(name='status')
 async def ron_map_status(self, ctx: commands.Context):
  if not await self._prefix_manager(ctx):
   return
  m = self._map_read()
  state, detail = m.get('state'), m.get('detail', '')
  tries = f" Last try: {detail}" if m.get('recoveries') and detail else ''
  text = ('No map scan has been run yet.' if not m.get('id') else
          f'Map scan: **about to start**, waiting for the tablet.{tries}' if state == 'queued' else
          f'Map scan: **getting the tablet back to the map**, then trying again by itself.{tries}' if state == 'recovering' else
          f'Map scan: **{state}**. {detail}')
  await ctx.send(text, allowed_mentions=discord.AllowedMentions.none())

 @ron_prefix_map.command(name='stop')
 async def ron_map_stop(self, ctx: commands.Context):
  if not await self._prefix_manager(ctx):
   return
  async with self._lock:
   m = self._map_read()
   active = m.get('state') in MAP_ACTIVE
   if active:
    m['stop'] = True
    save_global_json(MAP_DATA, m)
  await ctx.send('Stopping the map scan.' if active else 'No map scan is running.')


 # ---- adjustable event reminders (!ron remind ...) -------------------------------------
 REMIND_KEY = '__reminders__'
 REMIND_DEFAULTS = {'end_hours': [24, 1],
                    'all': {'on': False, 'hours': [1]},
                    'digest': {'on': True, 'hour': 0, 'minute': 30, 'ahead_days': 3, 'ending_hours': 36},
                    'store': {'on': True, 'hours': [1], 'with_daily': True}}
 REMIND_HELP = ('**Event reminders** (all times UTC; Manage Server)\n'
                '`!ron remind` — show the current settings\n'
                '`!ron remind hours 24 1` — warn this many hours before a selected event ends (up to 6 values; 0.5 = 30 min)\n'
                '`!ron remind eventhours "Mercenary Prestige" 24 12 1` — different hours for one event (`default` clears it)\n'
                '`!ron remind add "Event"` / `remove "Event"` — turn end warnings on/off for one event (`default` puts it back: `!ron remind default "Event"`)\n'
                '`!ron remind all on|off` — end warnings for EVERY event (`all hours 1` sets the hours for the non-major ones)\n'
                'Default: the major events and every store event. The full list is on the Pi dashboard under Settings → Event reminders.\n'
                '`!ron remind briefing on|off` — the daily "Event briefing" (what ends soon, open stores, what is coming)\n'
                '`!ron remind briefing time 00:30` · `briefing days 3` (look-ahead) · `briefing ending 36` (hours)\n'
                '`!ron remind store on|off` · `store hours 1` · `store daily on|off` (add the store line to the Stamina/Arena reminders)\n'
                '`!ron remind storewindow "Frostdragon Tyrant" 55` — hours the store stays open at the end of that event\n'
                '`!ron remind reset` — back to the defaults\n'
                '`!ron likes` — the post-Tyrant "like for gems" reminder (see `!ron likes`)\n'
                'Mute one event completely with `/ron alert`; mute only its end warnings with `/ron alert "<Event> — ending reminder"`.')

 def _remind_cfg(self, b):
  saved = b['rules'].get(self.REMIND_KEY)
  saved = saved if isinstance(saved, dict) else {}
  cfg = json.loads(json.dumps(self.REMIND_DEFAULTS))
  if isinstance(saved.get('end_hours'), list):
   cfg['end_hours'] = saved['end_hours']
  for k in ('digest', 'store', 'all'):
   if isinstance(saved.get(k), dict):
    cfg[k].update(saved[k])
  return cfg

 @staticmethod
 def _parse_hours(values):
  out = []
  for v in values:
   try:
    n = float(v)
   except (TypeError, ValueError):
    return None
   if not (1 / 60 <= n <= 336):
    return None
   n = int(n) if float(n).is_integer() else round(n, 2)
   if n not in out:
    out.append(n)
  out = sorted(out, reverse=True)
  return out if 1 <= len(out) <= 6 else None

 async def _remind_edit(self, ctx, mutate):
  """Apply `mutate(saved_dict)`; it returns a reply string or None for 'invalid'."""
  async with self._lock:
   b = self._read(ctx.guild.id)
   saved = b['rules'].get(self.REMIND_KEY)
   saved = dict(saved) if isinstance(saved, dict) else {}
   reply = mutate(saved, b)
   if reply is None:
    return False
   b['rules'][self.REMIND_KEY] = saved
   self._signal(b, ctx.guild.id)
  await ctx.send(reply + '\nThe Pi picks this up on its next connection (about a minute).',
                 allowed_mentions=discord.AllowedMentions.none())
  return True

 def _remind_summary(self, b):
  c = self._remind_cfg(b)
  d, st = c['digest'], c['store']
  fmt = lambda hs: ' + '.join((f'{h:g} h' if float(h) >= 1 else f'{round(float(h) * 60)} min') for h in hs)
  lines = ['**Event reminders** (times are UTC)',
           f"Daily briefing: **{'ON' if d['on'] else 'OFF'}** at {int(d['hour']):02d}:{int(d['minute']):02d} — "
           f"ending within {d['ending_hours']} h, open stores, events starting in {d['ahead_days']} days",
           f"End warnings: {fmt(c['end_hours'])} before the end for the major events (Mercenary Prestige, Alliance Mobilization, "
           f"State of Power, King of Icefield, Flame and Fangs …). All-events mode: **{'ON' if c['all']['on'] else 'OFF'}**"
           f" ({fmt(c['all']['hours'])} for the rest)",
           f"Store events: **{'ON' if st['on'] else 'OFF'}** — {fmt(st['hours'])} before the store closes; "
           f"also added to the daily Stamina/Arena reminders: {'yes' if st['with_daily'] else 'no'}"]
  over = [f"{k}: " + ', '.join(f'{a}={v}' for a, v in r.items() if a in ('end_hours', 'end_on', 'shop_window_hours'))
          for k, r in b['rules'].items() if k != self.REMIND_KEY and isinstance(r, dict)
          and any(a in r for a in ('end_hours', 'end_on', 'shop_window_hours'))]
  if over:
   lines.append('Per-event settings: ' + '; '.join(over))
  lines.append('Change with `!ron remind help`. The Pi only posts when the game has confirmed the end time '
               '(or a recognised calendar day plus a fixed length).')
  return discord.utils.escape_mentions('\n'.join(lines))[:1900]

 @ron_prefix.group(name='remind', invoke_without_command=True)
 async def ron_prefix_remind(self, ctx: commands.Context):
  if await self._prefix_manager(ctx):
   await ctx.send(self._remind_summary(self._read(ctx.guild.id)),
                  allowed_mentions=discord.AllowedMentions.none())

 @ron_prefix_remind.command(name='help')
 async def ron_remind_help(self, ctx: commands.Context):
  if await self._prefix_manager(ctx):
   await ctx.send(self.REMIND_HELP, allowed_mentions=discord.AllowedMentions.none())

 @ron_prefix_remind.command(name='hours')
 async def ron_remind_hours(self, ctx: commands.Context, *values: str):
  if not await self._prefix_manager(ctx):
   return
  hours = self._parse_hours(values)
  if hours is None:
   await ctx.send('Give 1-6 numbers of hours, e.g. `!ron remind hours 24 1` (0.5 = 30 minutes).')
   return
  def mutate(saved, b):
   saved['end_hours'] = hours
   return 'End warnings set to ' + ' + '.join(f'{h:g} h' for h in hours) + ' before the end.'
  await self._remind_edit(ctx, mutate)

 @ron_prefix_remind.command(name='eventhours')
 async def ron_remind_eventhours(self, ctx: commands.Context, event: str, *values: str):
  if not await self._prefix_manager(ctx):
   return
  if not safe_title(event) or event.startswith('__'):
   await ctx.send('Give the event name in quotes, e.g. `!ron remind eventhours "Mercenary Prestige" 24 12 1`.')
   return
  clear = len(values) == 1 and values[0].lower() in ('default', 'clear', 'reset')
  hours = None if clear else self._parse_hours(values)
  if hours is None and not clear:
   await ctx.send('Give 1-6 hour values, or `default` to use the shared hours.')
   return
  def mutate(saved, b):
   rule = dict(b['rules'].get(event.strip()) or {})
   if clear:
    rule.pop('end_hours', None)
    msg = f'**{event}** uses the shared end-warning hours again.'
   else:
    rule['end_hours'] = hours
    msg = f'**{event}** end warnings: ' + ' + '.join(f'{h:g} h' for h in hours) + ' before the end.'
   b['rules'][event.strip()] = rule
   return discord.utils.escape_mentions(msg)
  await self._remind_edit(ctx, mutate)

 async def _remind_event_flag(self, ctx, event, value):
  event = event.strip().strip('"')
  if not safe_title(event) or event.startswith('__'):
   await ctx.send('Give the event name, e.g. `!ron remind add "Lucky Wheel"`.')
   return
  def mutate(saved, b):
   rule = dict(b['rules'].get(event) or {})
   if value is None:
    rule.pop('end_on', None)
    msg = f'**{event}** is back to its default (major and store events warn; others only in all-events mode).'
   else:
    rule['end_on'] = value
    msg = f"**{event}** end warnings: **{'ON' if value else 'OFF'}**."
   if rule:
    b['rules'][event] = rule
   else:
    b['rules'].pop(event, None)
   return discord.utils.escape_mentions(msg)
  await self._remind_edit(ctx, mutate)

 @ron_prefix_remind.command(name='add')
 async def ron_remind_add(self, ctx: commands.Context, *, event: str):
  if await self._prefix_manager(ctx):
   await self._remind_event_flag(ctx, event, True)

 @ron_prefix_remind.command(name='remove')
 async def ron_remind_remove(self, ctx: commands.Context, *, event: str):
  if await self._prefix_manager(ctx):
   await self._remind_event_flag(ctx, event, False)

 @ron_prefix_remind.command(name='default')
 async def ron_remind_default(self, ctx: commands.Context, *, event: str):
  if await self._prefix_manager(ctx):
   await self._remind_event_flag(ctx, event, None)

 @ron_prefix_remind.group(name='all', invoke_without_command=True)
 async def ron_remind_all(self, ctx: commands.Context, state: str = ''):
  if not await self._prefix_manager(ctx):
   return
  if state.lower() not in ('on', 'off'):
   await ctx.send('Usage: `!ron remind all on|off` or `!ron remind all hours 1`.')
   return
  def mutate(saved, b):
   a = dict(saved.get('all') or {})
   a['on'] = state.lower() == 'on'
   saved['all'] = a
   return f"All-events mode **{'ON' if a['on'] else 'OFF'}**: " + (
    'every event with a confirmed end time now gets an end warning.' if a['on'] else 'only major and store events warn.')
  await self._remind_edit(ctx, mutate)

 @ron_remind_all.command(name='hours')
 async def ron_remind_all_hours(self, ctx: commands.Context, *values: str):
  if not await self._prefix_manager(ctx):
   return
  hours = self._parse_hours(values)
  if hours is None:
   await ctx.send('Give 1-6 numbers of hours, e.g. `!ron remind all hours 1`.')
   return
  def mutate(saved, b):
   a = dict(saved.get('all') or {})
   a['hours'] = hours
   saved['all'] = a
   return 'Non-major events (all-events mode): ' + ' + '.join(f'{h:g} h' for h in hours) + ' before the end.'
  await self._remind_edit(ctx, mutate)

 @ron_prefix_remind.group(name='briefing', invoke_without_command=True)
 async def ron_remind_briefing(self, ctx: commands.Context, state: str = ''):
  if not await self._prefix_manager(ctx):
   return
  if state.lower() not in ('on', 'off'):
   await ctx.send('Usage: `!ron remind briefing on|off`, `briefing time 00:30`, `briefing days 3`, `briefing ending 36`.')
   return
  def mutate(saved, b):
   d = dict(saved.get('digest') or {})
   d['on'] = state.lower() == 'on'
   saved['digest'] = d
   return f"Daily event briefing **{'ON' if d['on'] else 'OFF'}**."
  await self._remind_edit(ctx, mutate)

 @ron_remind_briefing.command(name='time')
 async def ron_remind_briefing_time(self, ctx: commands.Context, hhmm: str):
  if not await self._prefix_manager(ctx):
   return
  m = re.fullmatch(r'([01]?\d|2[0-3]):([0-5]\d)', hhmm.strip())
  if not m:
   await ctx.send('Give the time as HH:MM in UTC, e.g. `!ron remind briefing time 00:30`.')
   return
  def mutate(saved, b):
   d = dict(saved.get('digest') or {})
   d['hour'], d['minute'] = int(m.group(1)), int(m.group(2))
   saved['digest'] = d
   return f'Daily briefing time: **{d["hour"]:02d}:{d["minute"]:02d} UTC**.'
  await self._remind_edit(ctx, mutate)

 @ron_remind_briefing.command(name='days')
 async def ron_remind_briefing_days(self, ctx: commands.Context, days: int):
  if not await self._prefix_manager(ctx):
   return
  if not 0 <= days <= 14:
   await ctx.send('Days must be 0-14.')
   return
  def mutate(saved, b):
   d = dict(saved.get('digest') or {})
   d['ahead_days'] = days
   saved['digest'] = d
   return f'The briefing lists events starting in the next **{days}** days.'
  await self._remind_edit(ctx, mutate)

 @ron_remind_briefing.command(name='ending')
 async def ron_remind_briefing_ending(self, ctx: commands.Context, hours: int):
  if not await self._prefix_manager(ctx):
   return
  if not 1 <= hours <= 168:
   await ctx.send('Hours must be 1-168.')
   return
  def mutate(saved, b):
   d = dict(saved.get('digest') or {})
   d['ending_hours'] = hours
   saved['digest'] = d
   return f'The briefing lists events ending within the next **{hours} h**.'
  await self._remind_edit(ctx, mutate)

 @ron_prefix_remind.group(name='store', invoke_without_command=True)
 async def ron_remind_store(self, ctx: commands.Context, state: str = ''):
  if not await self._prefix_manager(ctx):
   return
  if state.lower() not in ('on', 'off'):
   await ctx.send('Usage: `!ron remind store on|off`, `store hours 1`, `store daily on|off`.')
   return
  def mutate(saved, b):
   st = dict(saved.get('store') or {})
   st['on'] = state.lower() == 'on'
   saved['store'] = st
   return f"Store reminders **{'ON' if st['on'] else 'OFF'}**."
  await self._remind_edit(ctx, mutate)

 @ron_remind_store.command(name='hours')
 async def ron_remind_store_hours(self, ctx: commands.Context, *values: str):
  if not await self._prefix_manager(ctx):
   return
  hours = self._parse_hours(values)
  if hours is None:
   await ctx.send('Give 1-6 numbers of hours, e.g. `!ron remind store hours 1`.')
   return
  def mutate(saved, b):
   st = dict(saved.get('store') or {})
   st['hours'] = hours
   saved['store'] = st
   return 'Store reminders: ' + ' + '.join(f'{h:g} h' for h in hours) + ' before the store closes.'
  await self._remind_edit(ctx, mutate)

 @ron_remind_store.command(name='daily')
 async def ron_remind_store_daily(self, ctx: commands.Context, state: str):
  if not await self._prefix_manager(ctx):
   return
  if state.lower() not in ('on', 'off'):
   await ctx.send('Usage: `!ron remind store daily on|off`.')
   return
  def mutate(saved, b):
   st = dict(saved.get('store') or {})
   st['with_daily'] = state.lower() == 'on'
   saved['store'] = st
   return f"Store line in the daily Stamina/Arena reminders: **{'ON' if st['with_daily'] else 'OFF'}**."
  await self._remind_edit(ctx, mutate)

 @ron_prefix_remind.command(name='storewindow')
 async def ron_remind_storewindow(self, ctx: commands.Context, event: str, hours: float):
  if not await self._prefix_manager(ctx):
   return
  if not safe_title(event) or event.startswith('__') or not 1 <= hours <= 336:
   await ctx.send('Usage: `!ron remind storewindow "Frostdragon Tyrant" 55` (hours the store is open at the end of the event).')
   return
  def mutate(saved, b):
   rule = dict(b['rules'].get(event.strip()) or {})
   rule['shop_window_hours'] = int(hours) if float(hours).is_integer() else hours
   b['rules'][event.strip()] = rule
   return discord.utils.escape_mentions(f'**{event}** store counts as open for its last **{hours:g} h**.')
  await self._remind_edit(ctx, mutate)

 @ron_prefix_remind.command(name='reset')
 async def ron_remind_reset(self, ctx: commands.Context):
  if not await self._prefix_manager(ctx):
   return
  def mutate(saved, b):
   saved.clear()
   for k, r in list(b['rules'].items()):
    if k != self.REMIND_KEY and isinstance(r, dict):
     for a in ('end_hours', 'end_on', 'shop_window_hours'):
      r.pop(a, None)
   return 'Event reminders are back to the defaults.'
  await self._remind_edit(ctx, mutate)

 def _daily_summary(self, b, now=None):
  now = now or datetime.now(timezone.utc)
  cfg = daily_reset_cfg(b)
  day = now.date().isoformat()
  reset = datetime.combine(now.date() + timedelta(days=1), time_cls(0), timezone.utc)
  lines, titles, extras, _ = self._daily_reset_lines(b, day, reset)
  out = [f"**Daily \"Before reset\" message: {'ON' if cfg['on'] else 'OFF'}** at "
         f"{cfg['hour']:02d}:{cfg['minute']:02d} UTC (<t:{int(datetime.combine(now.date(), time_cls(cfg['hour'], cfg['minute']), timezone.utc).timestamp())}:t> your time). "
         f"WoS chat: {'ON' if cfg['chat'] else 'OFF'}",
         'Today it would say:', alert_text('Before reset', {'notice_type': 'daily_reset', 'lines': lines})
         or '(nothing — Stamina and Arena are muted)',
         'Change: `!ron daily on|off` · `!ron daily time 23:45` · `!ron daily chat on|off`']
  return '\n'.join(out)[:1900]

 async def _daily_edit(self, ctx, mutate):
  async with self._lock:
   b = self._read(ctx.guild.id)
   cfg = daily_reset_cfg(b)
   reply = mutate(cfg)
   b['daily_reset_cfg'] = cfg
   self._save(b, ctx.guild.id)
  await ctx.send(reply, allowed_mentions=discord.AllowedMentions.none())

 @ron_prefix.group(name='daily', invoke_without_command=True)
 async def ron_prefix_daily(self, ctx: commands.Context, state: str = ''):
  if not await self._prefix_manager(ctx):
   return
  value = state.strip().lower()
  if not value:
   await ctx.send(self._daily_summary(self._read(ctx.guild.id)), allowed_mentions=discord.AllowedMentions.none())
   return
  if value not in ('on', 'off'):
   await ctx.send('Usage: `!ron daily`, `!ron daily on|off`, `!ron daily time 23:45`, `!ron daily chat on|off`.')
   return
  def mutate(cfg):
   cfg['on'] = value == 'on'
   return f"Daily \"Before reset\" message **{'ON' if cfg['on'] else 'OFF'}**."
  await self._daily_edit(ctx, mutate)

 @ron_prefix_daily.command(name='time')
 async def ron_daily_time(self, ctx: commands.Context, hhmm: str = ''):
  if not await self._prefix_manager(ctx):
   return
  m = re.fullmatch(r'([01]?\d|2[0-3]):([0-5]\d)', hhmm.strip())
  if not m:
   await ctx.send('Give the time as HH:MM in UTC, e.g. `!ron daily time 23:45` (15 min before reset, 9:45am Brisbane).')
   return
  def mutate(cfg):
   cfg['hour'], cfg['minute'] = int(m.group(1)), int(m.group(2))
   return f"Daily \"Before reset\" message time: **{cfg['hour']:02d}:{cfg['minute']:02d} UTC**."
  await self._daily_edit(ctx, mutate)

 @ron_prefix_daily.command(name='chat')
 async def ron_daily_chat(self, ctx: commands.Context, state: str = ''):
  if not await self._prefix_manager(ctx):
   return
  if state.lower() not in ('on', 'off'):
   await ctx.send('Usage: `!ron daily chat on|off` (the @all line and extra lines in WoS Alliance Chat).')
   return
  def mutate(cfg):
   cfg['chat'] = state.lower() == 'on'
   return f"Daily reminder in WoS Alliance Chat: **{'ON' if cfg['chat'] else 'OFF'}**."
  await self._daily_edit(ctx, mutate)

 @ron_prefix.group(name='likes', aliases=['like', 'tyrantlikes'], invoke_without_command=True)
 async def ron_prefix_likes(self, ctx: commands.Context, state: str = ''):
  if not await self._prefix_manager(ctx):
   return
  value = state.strip().lower()
  if not value:
   await ctx.send(self._tyrant_likes_summary(self._read(ctx.guild.id)),
                  allowed_mentions=discord.AllowedMentions.none())
   return
  if value not in ('on', 'off'):
   await ctx.send('Usage: `!ron likes`, `!ron likes on|off`, `start [YYYY-MM-DD]`, `stop`, `days 3`, '
                  '`time 23:45`, `chat on|off`.')
   return
  def mutate(cfg):
   cfg['on'] = value == 'on'
   return f"Tyrant likes reminders **{'ON' if cfg['on'] else 'OFF'}**."
  await self._likes_edit(ctx, mutate)

 @ron_prefix_likes.command(name='start')
 async def ron_likes_start(self, ctx: commands.Context, day: str = ''):
  if not await self._prefix_manager(ctx):
   return
  today = datetime.now(timezone.utc).date()
  try:
   start = date_cls.fromisoformat(day.strip()) if day.strip() else today
  except ValueError:
   start = None
  if start is None or not (today - timedelta(days=14) <= start <= today + timedelta(days=14)):
   await ctx.send('Give the UTC day the Tyrant battle finished as YYYY-MM-DD (within 14 days), '
                  'or nothing for today (UTC).')
   return
  def mutate(cfg):
   cfg.update(on=True, start_date=start.isoformat(), stopped_date=None,
              source='Discord officer')
   last = start + timedelta(days=cfg['days'] - 1)
   return (f"Tyrant likes window set: {start.isoformat()} to {last.isoformat()} UTC. "
           f"Reminder daily at {cfg['hour']:02d}:{cfg['minute']:02d} UTC (15 min before reset by default).")
  await self._likes_edit(ctx, mutate)

 @ron_prefix_likes.command(name='stop', aliases=['end'])
 async def ron_likes_stop(self, ctx: commands.Context):
  if not await self._prefix_manager(ctx):
   return
  def mutate(cfg):
   if not cfg['start_date']:
    return 'No Tyrant likes window is open.'
   cfg['stopped_date'], cfg['start_date'] = cfg['start_date'], None
   return 'Tyrant likes window stopped. The next Tyrant battle starts a new one.'
  await self._likes_edit(ctx, mutate)

 @ron_prefix_likes.command(name='days')
 async def ron_likes_days(self, ctx: commands.Context, days: str = ''):
  if not await self._prefix_manager(ctx):
   return
  if not days.isdigit() or not 1 <= int(days) <= 14:
   await ctx.send('Give the number of days liking stays open (1-14), e.g. `!ron likes days 3`.')
   return
  def mutate(cfg):
   cfg['days'] = int(days)
   return f'Tyrant likes reminders run for **{cfg["days"]}** day(s), starting the day of the battle.'
  await self._likes_edit(ctx, mutate)

 @ron_prefix_likes.command(name='time')
 async def ron_likes_time(self, ctx: commands.Context, hhmm: str = ''):
  if not await self._prefix_manager(ctx):
   return
  m = re.fullmatch(r'([01]?\d|2[0-3]):([0-5]\d)', hhmm.strip())
  if not m:
   await ctx.send('Give the time as HH:MM in UTC, e.g. `!ron likes time 23:45` (15 minutes before reset).')
   return
  def mutate(cfg):
   cfg['hour'], cfg['minute'] = int(m.group(1)), int(m.group(2))
   return f"Tyrant likes reminder time: **{cfg['hour']:02d}:{cfg['minute']:02d} UTC**."
  await self._likes_edit(ctx, mutate)

 @ron_prefix_likes.command(name='chat')
 async def ron_likes_chat(self, ctx: commands.Context, state: str = ''):
  if not await self._prefix_manager(ctx):
   return
  if state.lower() not in ('on', 'off'):
   await ctx.send('Usage: `!ron likes chat on|off` (also type the reminder in WoS Alliance Chat).')
   return
  def mutate(cfg):
   cfg['chat'] = state.lower() == 'on'
   return f"Tyrant likes reminder in WoS Alliance Chat: **{'ON' if cfg['chat'] else 'OFF'}**."
  await self._likes_edit(ctx, mutate)

 @ron_prefix.group(name='helpall', invoke_without_command=True)
 async def ron_prefix_helpall(self, ctx: commands.Context):
  if await self._prefix_manager(ctx):
   await ctx.send('Usage: `!ron helpall on|off|status|lock|unlock`')

 @ron_prefix_helpall.command(name='on')
 async def ron_helpall_on(self, ctx: commands.Context):
  if await self._prefix_manager(ctx):
   await ctx.send(await self._set_helpall(ctx.guild.id, True, ctx.author.id),
                  allowed_mentions=discord.AllowedMentions.none())

 @ron_prefix_helpall.command(name='off')
 async def ron_helpall_off(self, ctx: commands.Context):
  if await self._prefix_manager(ctx):
   await ctx.send(await self._set_helpall(ctx.guild.id, False, ctx.author.id),
                  allowed_mentions=discord.AllowedMentions.none())

 @ron_prefix_helpall.command(name='status')
 async def ron_helpall_status(self, ctx: commands.Context):
  if not await self._prefix_manager(ctx):
   return
  b = self._read(ctx.guild.id)
  caps = self._capabilities_for(self._guild_ids())
  armed = 'open (R4/R5 can type !ron helpall on/off)' if helpall_chat_allowed(b) else 'LOCKED (!ron helpall unlock)'
  await ctx.send(f"Help All is **{'ON' if caps.get('healer_enabled') else 'OFF'}** on the Pi "
                 f"({'calibrated' if caps.get('healer_calibrated') else 'no Help icon calibration'}). "
                 f"WoS chat control: {armed}. Last tap: {caps.get('healer_last_pressed_utc') or 'never'}.")

 @ron_prefix_helpall.command(name='arm')
 async def ron_helpall_arm(self, ctx: commands.Context, minutes: int = HELPALL_ARM_DEFAULT_MINUTES):
  if not await self._prefix_manager(ctx):
   return
  minutes = max(1, min(HELPALL_ARM_MAX_MINUTES, int(minutes)))
  async with self._lock:
   b = self._read(ctx.guild.id)
   row = b.setdefault('helpall', baseline()['helpall'])
   row['armed_until'] = (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()
   row['armed_by'] = str(ctx.author.id)
   self._signal(b, ctx.guild.id)
  await ctx.send(f'WoS chat Help All control is **open for {minutes} minute(s)**. Alliance members can type '
                 '`!ron helpall on` or `!ron helpall off` in Alliance Chat until then. '
                 'Disarm early with `!ron helpall disarm`.')

 @ron_prefix_helpall.command(name='disarm')
 async def ron_helpall_disarm(self, ctx: commands.Context):
  if not await self._prefix_manager(ctx):
   return
  await self._helpall_lock(ctx, True)

 async def _helpall_lock(self, ctx, locked):
  async with self._lock:
   b = self._read(ctx.guild.id)
   row = b.setdefault('helpall', baseline()['helpall'])
   row['chat_locked'] = bool(locked)
   row['armed_until'] = None
   self._signal(b, ctx.guild.id)
  await ctx.send('WoS chat Help All control is **locked**: only Discord commands can change it. `!ron helpall unlock` reopens it.'
                 if locked else 'WoS chat Help All control is **open**: R4/R5 can type `!ron helpall on` or `off` in Alliance Chat any time.')

 @ron_prefix_helpall.command(name='lock')
 async def ron_helpall_lock(self, ctx: commands.Context):
  if await self._prefix_manager(ctx):
   await self._helpall_lock(ctx, True)

 @ron_prefix_helpall.command(name='unlock')
 async def ron_helpall_unlock(self, ctx: commands.Context):
  if await self._prefix_manager(ctx):
   await self._helpall_lock(ctx, False)


async def setup(bot: commands.Bot):
 await bot.add_cog(RonBurgundyCog(bot))
