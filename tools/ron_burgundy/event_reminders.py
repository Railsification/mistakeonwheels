# tools/ron_burgundy/event_reminders.py
from __future__ import annotations
__version__ = '1.0.0'
"""Adjustable event reminders: daily briefing, end warnings and store reminders.

Everything here is a pure function of (calendar rows, rules, time). The control
store queues what these return through its existing durable de-duplication.

Settings live in the HotBot-synced `rules` under the reserved key
'__reminders__' (edited from Discord with `!ron remind ...`) and per event under
rules[<event>]: 'end_hours' (list) and 'end_on' (true/false). Every value has a
default here, so nothing needs configuring for it to work.

Honesty rules (same as event_planner): an END time is used only when the game
popup confirmed it, or when a recognised calendar start day plus a published
fixed length gives it. An unknown end produces no end warning, never a guess.
"""
import hashlib
from datetime import datetime, timedelta, timezone

from event_planner import UTC, _notice, lead_due, start_anchor, utc
from event_rules import match

KEY = '__reminders__'
DEFAULTS = {
    'end_hours': [24, 1],
    'selected': ['Mercenary Prestige', 'Frostdragon Tyrant', "Dragonborn's Truck"],
    'digest': {'on': True, 'hour': 0, 'minute': 30, 'ahead_days': 3, 'ending_hours': 36},
    'store': {'on': True, 'hours': [1], 'with_daily': True},
}
DIGEST_TITLE = 'Event briefing'


def _hours(value, fallback):
    """A clean list of 1-6 distinct hour values between 1 minute and 14 days, largest first."""
    out = []
    if isinstance(value, (list, tuple)):
        for item in value:
            try:
                number = float(item)
            except (TypeError, ValueError):
                continue
            if 1 / 60 <= number <= 336 and number not in out:
                out.append(number)
    out = sorted(out, reverse=True)[:6]
    return out or list(fallback)


def _int(value, low, high, fallback):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return fallback
    return number if low <= number <= high else fallback


def config(rules) -> dict:
    """Effective settings: defaults overlaid by the (validated) saved ones."""
    saved = rules.get(KEY) if isinstance(rules, dict) else None
    saved = saved if isinstance(saved, dict) else {}
    cfg = {'end_hours': _hours(saved.get('end_hours'), DEFAULTS['end_hours']),
           'selected': list(DEFAULTS['selected']),
           'digest': dict(DEFAULTS['digest']), 'store': dict(DEFAULTS['store'])}
    if isinstance(saved.get('selected'), list):
        cfg['selected'] = [match(x)[0] for x in saved['selected']
                           if isinstance(x, str) and 0 < len(x.strip()) <= 110]
    d = saved.get('digest') if isinstance(saved.get('digest'), dict) else {}
    cfg['digest'].update(
        on=bool(d.get('on', True)), hour=_int(d.get('hour'), 0, 23, 0),
        minute=_int(d.get('minute'), 0, 59, 30), ahead_days=_int(d.get('ahead_days'), 0, 14, 3),
        ending_hours=_int(d.get('ending_hours'), 1, 168, 36))
    s = saved.get('store') if isinstance(saved.get('store'), dict) else {}
    cfg['store'].update(on=bool(s.get('on', True)), hours=_hours(s.get('hours'), DEFAULTS['store']['hours']),
                        with_daily=bool(s.get('with_daily', True)))
    return cfg


def rule_for(name, rules):
    """Event rule from the registry overlaid by HotBot's per-event settings."""
    title, rule = match(name)
    extra = rules.get(title) if isinstance(rules, dict) else None
    if isinstance(extra, dict):
        rule.update(extra)
    return title, rule


def is_store(rule) -> bool:
    return bool(rule.get('shop_window_hours') or rule.get('spend_currency') or rule.get('kind') == 'shop')


def selected(title, rule, cfg) -> bool:
    if rule.get('end_on') is False:
        return False
    if rule.get('end_on') is True:
        return True
    return title in cfg['selected']


def hours_for(rule, cfg):
    """Per-event hours win; store events use the store hours; the rest the global list."""
    if isinstance(rule.get('end_hours'), (list, tuple)):
        return _hours(rule['end_hours'], cfg['end_hours'])
    return cfg['store']['hours'] if is_store(rule) else cfg['end_hours']


def closing_time(row, rule):
    """(end datetime, 'game'|'calendar') or (None, None)."""
    if row.get('time_evidence') == 'detail_popup' and row.get('duration_source') != 'rule':
        end = utc(row.get('end_utc'))
        if end:
            return end, 'game'
    anchor, _ = start_anchor(row)
    days = rule.get('days')
    if anchor and type(days) is int and 1 <= days <= 30:
        return datetime.combine(anchor, datetime.min.time(), UTC) + timedelta(days=days), 'calendar'
    return None, None


def store_window(row, rule):
    """(open, close, evidence) for an event whose store is open for the last part, or None."""
    end, evidence = closing_time(row, rule)
    if end is None or not is_store(rule):
        return None
    window = rule.get('shop_window_hours')
    if type(window) in (int, float) and window > 0:
        return end - timedelta(hours=window), end, evidence
    start = utc(row.get('start_utc'))
    if start is None:
        anchor, _ = start_anchor(row)
        start = datetime.combine(anchor, datetime.min.time(), UTC) if anchor else None
    return (start, end, evidence) if start else None


def _fresh(row, now):
    seen = utc(row.get('observed_utc'))
    return seen is not None and seen <= now + timedelta(minutes=5) and now - seen <= timedelta(days=18)


def _left(delta) -> str:
    minutes = max(0, int(delta.total_seconds() // 60))
    days, rest = divmod(minutes, 1440)
    hours, mins = divmod(rest, 60)
    if days:
        return f'{days} d {hours} h' if hours else f'{days} d'
    if hours:
        return f'{hours} h {mins:02d} min' if mins else f'{hours} h'
    return f'{mins} min'


def _hlabel(h) -> str:
    return (f'{int(h)} h' if float(h).is_integer() else f'{int(round(h * 60))} min')


def end_notices(row, rules, cfg, now):
    """'Ends in 24 h' / 'Store closes in 1 h' warnings for ONE calendar row."""
    title, rule = rule_for(row.get('title', ''), rules)
    if rule.get('kind') == 'unknown' or not _fresh(row, now) or not selected(title, rule, cfg):
        return []
    end, evidence = closing_time(row, rule)
    if end is None or end <= now:
        return []
    store = is_store(rule)
    if store and not cfg['store']['on']:
        return []
    out = []
    for h in hours_for(rule, cfg):
        due = lead_due(end, title, end.date().isoformat(), f'end_{h:g}h', minutes=int(round(h * 60)))
        label = _hlabel(h)
        when = end.strftime('%a %H:%M UTC')
        if store:
            currency = rule.get('spend_currency')
            text = (f'**{title}** store closes in about {label} ({when}). '
                    f'Finalise your purchases' + (f' and spend your {currency}.' if currency else '.'))
        else:
            text = f'**{title}** ends in about {label} ({when}). {rule.get("action", "Claim your rewards.")}'
        if evidence == 'calendar':
            text += ' (End time from the calendar day; the in-game timer is the final word.)'
        note = _notice(f'{title} — ending reminder', end.date(), f'end_{h:g}h', text,
                       now=now, due=due, expire=end, deadline=end, source='event reminders')
        if note:
            note['id'] += '_' + hashlib.sha256(end.isoformat().encode()).hexdigest()[:10]
            note['data']['event'] = title
            out.append(note)
    return out


def store_lines(rows, rules, cfg, now):
    """'Store open: X closes in ...' lines for stores that are open right now."""
    if not (cfg['store']['on'] and cfg['store']['with_daily']):
        return []
    seen, lines = set(), []
    for row in rows:
        title, rule = rule_for(row.get('title', ''), rules)
        if title in seen or not _fresh(row, now) or not selected(title, rule, cfg):
            continue
        window = store_window(row, rule)
        if window and window[0] <= now < window[1]:
            seen.add(title)
            lines.append(f'Store open: **{title}** closes in {_left(window[1] - now)} '
                         f'({window[1].strftime("%a %H:%M UTC")}). Finalise your purchases.')
    return lines


def with_store_lines(notices, lines):
    """Add the store lines to the daily Stamina/Arena reminders."""
    if not lines:
        return notices
    for note in notices:
        data = note.get('data', {})
        if data.get('summary'):
            data['summary'] = data['summary'] + ' ' + ' '.join(lines)
    return notices


def digest_notice(rows, rules, cfg, now):
    """One daily briefing: what ends soon, which stores are open, what is coming."""
    d = cfg['digest']
    if not d['on']:
        return None
    due = datetime.combine(now.date(), datetime.min.time(), UTC) + timedelta(hours=d['hour'], minutes=d['minute'])
    if not due <= now < due + timedelta(hours=14):
        return None
    ending, stores, coming, seen = [], [], [], set()
    horizon = now + timedelta(hours=d['ending_hours'])
    ahead = now.date() + timedelta(days=d['ahead_days'])
    for row in sorted(rows, key=lambda r: str(r.get('observed_utc', '')), reverse=True):
        title, rule = rule_for(row.get('title', ''), rules)
        if title in seen or rule.get('kind') == 'unknown' or not _fresh(row, now):
            continue
        seen.add(title)
        end, evidence = closing_time(row, rule)
        mark = '' if evidence == 'game' else ' (calendar estimate)'
        if selected(title, rule, cfg) and end and now < end <= horizon:
            store = is_store(rule)
            ending.append((end, f'• **{title}** {"store closes" if store else "ends"} in {_left(end - now)} '
                                f'({end.strftime("%a %H:%M UTC")}){mark}'))
        window = store_window(row, rule) if selected(title, rule, cfg) else None
        if window and window[0] <= now < window[1] and not (end and end <= horizon):
            stores.append(f'• **{title}** store open, closes in {_left(window[1] - now)} '
                          f'({window[1].strftime("%a %H:%M UTC")}){mark}')
        anchor, _ = start_anchor(row)
        important = selected(title, rule, cfg) or rule.get('phase_model') or rule.get('battle_minutes')
        if anchor and important and now.date() < anchor <= ahead:
            coming.append((anchor, f'• **{title}** starts {anchor.strftime("%a %d %b")} UTC '
                                   f'(in {(anchor - now.date()).days} d)'))
    if not (ending or stores or coming):
        return None
    lines = []
    if ending:
        lines += ['**Ending soon**'] + [x for _, x in sorted(ending)]
    if stores:
        lines += ['**Stores open**'] + stores
    if coming:
        lines += ['**Coming up**'] + [x for _, x in sorted(coming)]
    note = _notice(DIGEST_TITLE, now.date(), 'daily_briefing', '\n'.join(lines), now=now, source='event reminders')
    if note is None:
        return None
    note['data']['briefing'] = True
    note['data']['action_required'] = True
    return note


def all_notices(rows, rules, now):
    """Everything this module wants to say right now: (end/store warnings, briefing or None, store lines)."""
    cfg = config(rules)
    ends = [n for row in rows for n in end_notices(row, rules, cfg, now)]
    return ends, digest_notice(rows, rules, cfg, now), store_lines(rows, rules, cfg, now)


def preview(rows, rules, now, days=8):
    """Plain schedule of the reminders coming up, for the dashboard and `!ron remind status`."""
    cfg = config(rules)
    out, seen = [], set()
    for row in rows:
        title, rule = rule_for(row.get('title', ''), rules)
        if title in seen or rule.get('kind') == 'unknown' or not _fresh(row, now) or not selected(title, rule, cfg):
            continue
        end, evidence = closing_time(row, rule)
        if end is None or end <= now:
            continue
        seen.add(title)
        for h in hours_for(rule, cfg):
            when = end - timedelta(hours=h)
            if now - timedelta(minutes=58) <= when <= now + timedelta(days=days):
                out.append({'event': title, 'when_utc': when.isoformat(), 'end_utc': end.isoformat(),
                            'what': (_hlabel(h) + (' before store closes' if is_store(rule) else ' before it ends')),
                            'evidence': evidence})
    out.sort(key=lambda x: x['when_utc'])
    return out
