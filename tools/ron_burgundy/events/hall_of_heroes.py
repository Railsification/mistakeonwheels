# tools/ron_burgundy/events/hall_of_heroes.py
from __future__ import annotations
__version__ = '1.0.0'
"""WoS event rule and practical member action; loaded automatically by event_rules."""
EVENT = {'name': 'Hall of Heroes',
 'aliases': [],
 'category': 'shop',
 'kind': 'shop',
 'action': 'Check older-generation hero shard and widget shop offers before the window closes.',
 'summary': 'Whiteout Survival Hall of Heroes event.',
 'source': 'https://wiki.wosforge.org/wiki/Events',
 'advance_notice': True,
 'default_alert': True,
 'lead_days': 14,
 'final_reset_warning': False,
 'reset_at_utc': True,
 'carryover': '',
 'days': None,
 'battle_minutes': None}
