# tools/ron_burgundy/event_rules.py
from __future__ import annotations
__version__ = '2.0.0'
"""Event-rule registry. Drop an events/<slug>.py file in to register an event.

This module deliberately keeps the old RULES/match/canonical/alerts_catalog API.
Each trusted event module has one EVENT dictionary, and may be updated without
editing the calendar scanner, bridge, or Discord cog. New files are discovered
on the next read; corrupt modules are isolated rather than disabling all scans.
"""
import importlib.util
import logging
import re
from pathlib import Path

LOG = logging.getLogger('ron.event_rules')
DIRECTORY = Path(__file__).resolve().parent / 'events'
# Custom event modules survive Pi software upgrades; installer owns this folder.
EXTRA_DIRECTORY = Path('/etc/ron-burgundy/events')
RULES: dict[str, dict] = {}
_BY_KEY: dict[str, str] = {}
_MODULES = {}
_stamp = None


def canonical(title: str) -> str:
    return re.sub(r'[^a-z0-9]+', '', str(title).casefold().replace('’', "'"))


def _inventory():
    files = (x for folder in (DIRECTORY, EXTRA_DIRECTORY)
             for x in folder.glob('*.py') if x.name != '__init__.py')
    return tuple(sorted((str(x), x.stat().st_mtime_ns, x.stat().st_size) for x in files))


def _refresh():
    global _stamp
    stamp = _inventory()
    if stamp == _stamp:
        return
    new_rules = {}
    aliases = {}
    modules = {}
    for filename, _, _ in stamp:
        path = Path(filename)
        try:
            spec = importlib.util.spec_from_file_location('ron_event_' + path.stem, path)
            if spec is None or spec.loader is None:
                raise ValueError('Missing module loader')
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            row = getattr(module, 'EVENT', None)
            if not isinstance(row, dict) or not isinstance(row.get('name'), str):
                raise ValueError('Expected EVENT dictionary with name')
            name = row['name'].strip()
            if not name or len(name) > 110 or canonical(name) in aliases:
                raise ValueError('Duplicate or invalid event name')
            if not isinstance(row.get('aliases', []), list):
                raise ValueError('aliases must be a list')
            pending_aliases = {}
            for alias in [name] + row.get('aliases', []):
                code = canonical(alias)
                if len(code) < 3 or (code in aliases and aliases[code] != name):
                    raise ValueError('Duplicate/invalid event alias: ' + str(alias))
                pending_aliases[code] = name
            new_rules[name] = dict(row)
            modules[name] = module
            aliases.update(pending_aliases)
        except (OSError, ImportError, ValueError, TypeError, SyntaxError) as exc:
            LOG.warning('Skipping invalid Ron event module %s: %s', path.name, exc)
            continue
    # Preserve the original RULES object for callers holding its reference.
    RULES.clear(); RULES.update(new_rules)
    _BY_KEY.clear(); _BY_KEY.update(aliases)
    _MODULES.clear(); _MODULES.update(modules)
    _stamp = stamp


def match(title: str) -> tuple[str, dict]:
    _refresh()
    name = _BY_KEY.get(canonical(title), str(title).strip())
    return name, dict(RULES.get(name, {'kind': 'unknown', 'default_alert': False}))


def event_names(include_aliases=False):
    _refresh()
    if not include_aliases:
        return tuple(sorted(RULES))
    return tuple(sorted(set(RULES).union(alias for row in RULES.values()
                                    for alias in row.get('aliases', []))))


def extension(title: str):
    """Return an optional callable build_notices(record, now) from the event plugin."""
    _refresh()
    name = _BY_KEY.get(canonical(title))
    fn = getattr(_MODULES.get(name), 'build_notices', None)
    return fn if callable(fn) else None


def alerts_catalog() -> list[dict]:
    _refresh()
    rows = []
    for name, rule in sorted(RULES.items()):
        rows.append({'name': name, **rule})
        if rule.get('spend_currency'):
            rows.append({'name': name + ' — spend reminder', 'kind': 'reminder',
                         'default_alert': rule.get('default_reminder', False)})
    return rows


_refresh()
