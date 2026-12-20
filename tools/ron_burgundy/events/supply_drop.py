# tools/ron_burgundy/events/supply_drop.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Supply Drop',
 'aliases': [],
 'category': 'event',
 'kind': 'event',
 'action': 'Collect available supply-drop rewards; verify event end in-game.',
 'summary': 'Whiteout Survival Supply Drop event.',
 'source': 'https://wiki.wosforge.org/wiki/Events',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': True,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': None}
